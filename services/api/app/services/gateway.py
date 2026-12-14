"""Universal AI Gateway (§4/§9/§14): the single path for calling a model
-- Hub features (council, benchmarks, slash commands) and the agent
loop -- with routing, fallback, circuit breaking, budget checks and
per-attempt usage-ledger recording all happening here, exactly once.

Billing discipline:
- Every attempt gets its own ledger row sharing one ``request_id``
  (idempotency key for the logical request).
- ``estimated_cost_usd``/``cost_status`` come from pricing classification;
  unknown pricing stays ``unknown`` cost, never zero.
- A failed attempt that may have been processed by the provider
  (``billable_ambiguous``) is NOT retried on another *paid cloud* model
  unless the caller explicitly allows ambiguous retries. Local/free
  attempts are safe to retry because nothing can be billed.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ModelRecord, ProviderConfig, UsageLedgerEntry
from .fallback import (
    STATUS_FAILED_BILLING_UNKNOWN,
    STATUS_FAILED_FREE,
    STATUS_REJECTED,
    circuit_breakers,
    classify_error,
)
from .pricing import classify_pricing, estimate_cost
from .providers import ChatResult, get_adapter
from .router import BudgetExceededError, TaskSpec, check_budgets, rank_models

_SECRET_PATTERNS = [
    re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r"(?i)(api[_-]?key|secret|password|passwd|token)\s*[:=]\s*\S+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
]


def redact_secrets(text: str) -> str:
    """Best-effort secret redaction for privacy-sensitive cloud calls."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


def redact_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for message in messages:
        item = dict(message)
        if isinstance(item.get("content"), str):
            item["content"] = redact_secrets(item["content"])
        output.append(item)
    return output


@dataclass
class GatewayResult:
    result: ChatResult
    provider: ProviderConfig
    model: ModelRecord
    request_id: str
    attempts: int
    pricing: dict[str, Any]


class GatewayError(RuntimeError):
    def __init__(self, message: str, *, request_id: str, attempts: int = 0) -> None:
        super().__init__(message)
        self.request_id = request_id
        self.attempts = attempts


def record_usage(
    db: Session,
    *,
    request_id: str,
    provider: ProviderConfig | None,
    model: ModelRecord | None,
    status: str,
    project_id: str | None = None,
    agent_id: str | None = None,
    session_id: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cached_tokens: int = 0,
    latency_ms: int | None = None,
    attempt: int = 1,
    fallback_from: str | None = None,
    error: str | None = None,
    commit: bool = True,
) -> UsageLedgerEntry:
    pricing = classify_pricing(
        is_local=bool(provider and provider.is_local),
        metadata=(model.metadata_ if model else {}) or {},
        available=True,
    )
    cost_status = "unknown"
    estimated: float | None = None
    if pricing["category"] == "local_free":
        cost_status, estimated = "free_local", 0.0
    elif pricing.get("price_per_input_token") is not None or pricing.get("price_per_output_token") is not None:
        estimated = estimate_cost(pricing, input_tokens, output_tokens)
        cost_status = "estimated" if estimated is not None else "unknown"
    entry = UsageLedgerEntry(
        request_id=request_id,
        provider_id=provider.id if provider else None,
        model_id=model.id if model else None,
        project_id=project_id,
        agent_id=agent_id,
        session_id=session_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        estimated_cost_usd=estimated,
        cost_status=cost_status,
        latency_ms=latency_ms,
        attempt=attempt,
        fallback_from=fallback_from,
        status=status,
        error=(error or "")[:1000] or None,
    )
    db.add(entry)
    if commit:
        db.commit()
    return entry


def summarize_usage(db: Session) -> dict[str, Any]:
    """Aggregate ledger summary for /usage, /cost, /quota and the Hub UI."""

    def _sum(column: Any) -> float:
        value = db.scalar(select(func.coalesce(func.sum(column), 0)))
        return float(value or 0)

    return {
        "entries": db.scalar(select(func.count(UsageLedgerEntry.id))) or 0,
        "input_tokens": int(_sum(UsageLedgerEntry.input_tokens)),
        "output_tokens": int(_sum(UsageLedgerEntry.output_tokens)),
        "estimated_spend_usd": round(_sum(UsageLedgerEntry.estimated_cost_usd), 6),
        "unknown_cost_calls": db.scalar(
            select(func.count(UsageLedgerEntry.id)).where(
                UsageLedgerEntry.cost_status == "unknown",
                UsageLedgerEntry.status == "succeeded",
            )
        )
        or 0,
    }


def _usage_tokens(result: ChatResult, messages: list[dict[str, Any]]) -> tuple[int, int, int]:
    usage = result.usage or {}
    input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    cached = int(usage.get("cached_tokens") or 0)
    if input_tokens == 0:
        input_tokens = sum(len(str(m.get("content") or "")) // 4 for m in messages)
    if output_tokens == 0 and result.content:
        output_tokens = len(result.content) // 4
    return input_tokens, output_tokens, cached


async def chat_via_gateway(
    db: Session,
    *,
    messages: list[dict[str, Any]],
    model_id: str | None = None,
    profile: str = "auto",
    task: TaskSpec | None = None,
    temperature: float = 0.2,
    max_tokens: int = 2048,
    project_id: str | None = None,
    agent_id: str | None = None,
    session_id: str | None = None,
    request_id: str | None = None,
    allow_ambiguous_retry: bool = False,
    max_candidates: int = 3,
    timeout_seconds: float | None = None,
    tools: list[dict[str, Any]] | None = None,
    adapter_factory: Callable[[ProviderConfig], Any] | None = None,
) -> GatewayResult:
    """Chat through routing + fallback with ledger recording per attempt."""
    task = task or TaskSpec()
    request_id = request_id or uuid.uuid4().hex
    payload_messages = redact_messages(messages) if task.redact_secrets else messages

    if model_id:
        record = db.get(ModelRecord, model_id)
        if not record or not record.available:
            record_usage(
                db, request_id=request_id, provider=None, model=None,
                status=STATUS_REJECTED, project_id=project_id, agent_id=agent_id,
                session_id=session_id, error=f"model not available: {model_id}",
            )
            raise GatewayError(f"Model is not available: {model_id}", request_id=request_id)
        candidates: list[tuple[ProviderConfig, ModelRecord]] = [(record.provider, record)]
    else:
        ranked = rank_models(db, profile, task)
        if not ranked:
            raise GatewayError(
                f"No model satisfies profile '{profile}' and the task requirements",
                request_id=request_id,
            )
        candidates = [
            (entry["provider"], entry["model"]) for entry in ranked[:max_candidates]
        ]

    # Pre-transmission budget check using the top candidate's pricing.
    top_provider, top_model = candidates[0]
    pricing = classify_pricing(
        is_local=bool(top_provider.is_local), metadata=top_model.metadata_ or {}
    )
    est_in = sum(len(str(m.get("content") or "")) // 4 for m in payload_messages) or 1
    est_cost = estimate_cost(pricing, est_in, max_tokens)
    try:
        check_budgets(db, est_cost)
    except BudgetExceededError as exc:
        record_usage(
            db, request_id=request_id, provider=top_provider, model=top_model,
            status=STATUS_REJECTED, project_id=project_id, agent_id=agent_id,
            session_id=session_id, input_tokens=est_in, error=str(exc),
        )
        raise GatewayError(str(exc), request_id=request_id) from exc

    attempts = 0
    fallback_from: str | None = None
    last_error: BaseException | None = None
    for provider, model in candidates:
        if not circuit_breakers.allow(provider.id):
            record_usage(
                db, request_id=request_id, provider=provider, model=model,
                status=STATUS_REJECTED, project_id=project_id, agent_id=agent_id,
                session_id=session_id, attempt=attempts + 1, fallback_from=fallback_from,
                error=f"circuit breaker open for provider {provider.id}",
            )
            fallback_from = model.id
            continue
        attempts += 1
        # ``adapter_factory`` lets callers (the agent executor) inject their
        # own adapter resolution without monkeypatching this module.
        adapter = (adapter_factory or get_adapter)(provider)
        started = time.perf_counter()
        try:
            if timeout_seconds:
                call = adapter.chat(
                    payload_messages, model.name,
                    tools=tools, temperature=temperature, max_tokens=max_tokens,
                )
                result = await asyncio.wait_for(call, timeout=timeout_seconds)
            else:
                result = await adapter.chat(
                    payload_messages, model.name,
                    tools=tools, temperature=temperature, max_tokens=max_tokens,
                )
        except asyncio.CancelledError:
            # Caller cancellation must propagate as cancellation (some
            # runtimes make CancelledError an Exception subclass). The
            # provider may still have processed the request, so the
            # attempt is ledgered with honestly-uncertain billing.
            latency_ms = round((time.perf_counter() - started) * 1000)
            record_usage(
                db, request_id=request_id, provider=provider, model=model,
                status=STATUS_FAILED_BILLING_UNKNOWN, project_id=project_id,
                agent_id=agent_id, session_id=session_id, latency_ms=latency_ms,
                attempt=attempts, fallback_from=fallback_from,
                error="request cancelled by caller",
            )
            raise
        except Exception as exc:  # noqa: BLE001 - classified below
            latency_ms = round((time.perf_counter() - started) * 1000)
            classification = classify_error(exc)
            ledger_status = classification.ledger_status
            if classification.billable_ambiguous and not provider.is_local:
                # Report the possible-billing failure honestly; the status
                # already encodes it (possible/unknown billing).
                pass
            elif not classification.billable_ambiguous and classification.retryable:
                ledger_status = STATUS_FAILED_FREE if provider.is_local else ledger_status
            record_usage(
                db, request_id=request_id, provider=provider, model=model,
                status=ledger_status, project_id=project_id, agent_id=agent_id,
                session_id=session_id, latency_ms=latency_ms, attempt=attempts,
                fallback_from=fallback_from, error=str(exc)[:1000],
            )
            last_error = exc
            if classification.retryable and classification.category in (
                "network", "timeout", "rate_limited", "provider_5xx",
            ):
                circuit_breakers.record_failure(provider.id)
            fallback_from = model.id
            if not classification.retryable:
                raise GatewayError(
                    f"{classification.category}: {exc}", request_id=request_id, attempts=attempts
                ) from exc
            if classification.billable_ambiguous and not provider.is_local and not allow_ambiguous_retry:
                # Possibly already billed by this provider: do not silently
                # duplicate the billable request on another paid model.
                raise GatewayError(
                    f"{classification.category}: request may already have been processed "
                    f"by {provider.id} (billing unknown); not duplicating a paid call "
                    "without an idempotency key or explicit policy. "
                    f"Original error: {exc}",
                    request_id=request_id, attempts=attempts,
                ) from exc
            continue
        latency_ms = round((time.perf_counter() - started) * 1000)
        in_tok, out_tok, cached_tok = _usage_tokens(result, payload_messages)
        record_usage(
            db, request_id=request_id, provider=provider, model=model,
            status="succeeded", project_id=project_id, agent_id=agent_id,
            session_id=session_id, input_tokens=in_tok, output_tokens=out_tok,
            cached_tokens=cached_tok, latency_ms=latency_ms, attempt=attempts,
            fallback_from=fallback_from,
        )
        circuit_breakers.record_success(provider.id)
        return GatewayResult(
            result=result, provider=provider, model=model,
            request_id=request_id, attempts=attempts, pricing=pricing,
        )

    raise GatewayError(
        f"All {attempts} routed candidate(s) failed. Last error: {last_error}",
        request_id=request_id, attempts=attempts,
    ) from last_error
