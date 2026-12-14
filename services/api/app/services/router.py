"""Smart Model Router (§8): profile-based ranking from *measured* data.

Ranking inputs are evidential, never invented:
- hard capability/privacy filters (tools, vision, context, locality);
- pricing classification from ``pricing.py`` (unknown != free);
- measured latency from the usage ledger and measured success from
  benchmark results -- when a model has no measurements yet it gets a
  neutral score with an explicit "no measured data" reason, never a
  fabricated quality claim.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import AppSetting, BenchmarkResult, ModelRecord, ProviderConfig, UsageLedgerEntry
from .pricing import estimate_cost, pricing_for_record

PROFILES = (
    "auto",
    "best_quality",
    "lowest_cost",
    "fastest",
    "balanced",
    "free_only",
    "local_only",
    "privacy_first",
)

PRIVACY_POLICIES = ("local_only", "cloud_allowed", "local_first", "selected_providers", "no_external")

# Profile weights over component scores (each component is 0..100).
_PROFILE_WEIGHTS: dict[str, dict[str, float]] = {
    "auto": {"quality": 0.45, "cost": 0.25, "latency": 0.20, "context": 0.10},
    "best_quality": {"quality": 0.70, "cost": 0.05, "latency": 0.10, "context": 0.15},
    "lowest_cost": {"quality": 0.15, "cost": 0.70, "latency": 0.10, "context": 0.05},
    "fastest": {"quality": 0.20, "cost": 0.10, "latency": 0.65, "context": 0.05},
    "balanced": {"quality": 0.35, "cost": 0.30, "latency": 0.25, "context": 0.10},
    "free_only": {"quality": 0.40, "cost": 0.50, "latency": 0.10, "context": 0.00},
    "local_only": {"quality": 0.50, "cost": 0.30, "latency": 0.15, "context": 0.05},
    "privacy_first": {"quality": 0.45, "cost": 0.25, "latency": 0.20, "context": 0.10},
}


@dataclass
class TaskSpec:
    need_tools: bool = False
    need_vision: bool = False
    min_context: int | None = None
    # local_only | cloud_allowed | local_first | selected_providers | no_external
    privacy: str = "cloud_allowed"
    allowed_providers: list[str] = field(default_factory=list)
    prompt_hint: str = ""
    task_kind: str = "general"
    redact_secrets: bool = False


def load_router_prefs(db: Session) -> dict[str, Any]:
    stored = db.get(AppSetting, "hub_router_prefs")
    value = dict(stored.value) if stored else {}
    return {
        "provider_priority": list(value.get("provider_priority") or []),
        "daily_budget_usd": value.get("daily_budget_usd"),
        "monthly_budget_usd": value.get("monthly_budget_usd"),
    }


def save_router_prefs(db: Session, prefs: dict[str, Any]) -> dict[str, Any]:
    cleaned = {
        "provider_priority": [str(item) for item in prefs.get("provider_priority") or []],
        "daily_budget_usd": _positive_float(prefs.get("daily_budget_usd")),
        "monthly_budget_usd": _positive_float(prefs.get("monthly_budget_usd")),
    }
    stored = db.get(AppSetting, "hub_router_prefs")
    if stored:
        stored.value = cleaned
    else:
        db.add(AppSetting(key="hub_router_prefs", value=cleaned))
    db.commit()
    return cleaned


def _positive_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _measured_latency_ms(db: Session, model_id: str) -> float | None:
    value = db.scalar(
        select(func.avg(UsageLedgerEntry.latency_ms)).where(
            UsageLedgerEntry.model_id == model_id,
            UsageLedgerEntry.status == "succeeded",
            UsageLedgerEntry.latency_ms.is_not(None),
        )
    )
    return float(value) if value is not None else None


def _benchmark_success(db: Session, model_id: str) -> tuple[float | None, int]:
    rows = db.scalars(
        select(BenchmarkResult.passed).where(BenchmarkResult.model_id == model_id)
    ).all()
    if not rows:
        return None, 0
    return sum(1 for passed in rows if passed) / len(rows), len(rows)


def spent_since(db: Session, since: datetime) -> float:
    """Confirmed-estimate spend since a moment (unknown-priced calls excluded
    honestly: they contribute 0 to the sum but are counted separately by
    callers that need them via ledger queries)."""
    value = db.scalar(
        select(func.coalesce(func.sum(UsageLedgerEntry.estimated_cost_usd), 0.0)).where(
            UsageLedgerEntry.created_at >= since,
            UsageLedgerEntry.estimated_cost_usd.is_not(None),
        )
    )
    return float(value or 0.0)


class BudgetExceededError(RuntimeError):
    """Raised before transmission when a configured budget would be exceeded."""


def check_budgets(db: Session, estimated_cost: float | None, *, now: datetime | None = None) -> None:
    """Enforce daily/monthly budgets from router prefs.

    Unknown pricing (estimated_cost is None) never silently passes a
    *finite* budget once spend is already known-positive: the request is
    rejected so the user can raise the budget or pick a known-price
    model. With no budgets configured this is a no-op.
    """
    prefs = load_router_prefs(db)
    daily = prefs.get("daily_budget_usd")
    monthly = prefs.get("monthly_budget_usd")
    if daily is None and monthly is None:
        return
    now = now or datetime.now(UTC)
    day_start = datetime.combine(now.date(), time.min, tzinfo=UTC)
    month_start = day_start.replace(day=1)
    if daily is not None:
        spent = spent_since(db, day_start)
        if estimated_cost is None or spent + estimated_cost > daily:
            raise BudgetExceededError(
                f"Daily budget ${daily:.2f} would be exceeded (spent ${spent:.4f}); "
                "request not transmitted"
            )
    if monthly is not None:
        spent = spent_since(db, month_start)
        if estimated_cost is None or spent + estimated_cost > monthly:
            raise BudgetExceededError(
                f"Monthly budget ${monthly:.2f} would be exceeded (spent ${spent:.4f}); "
                "request not transmitted"
            )


def _privacy_filter(task: TaskSpec, provider: ProviderConfig) -> tuple[bool, str]:
    if task.privacy in ("local_only", "no_external", "privacy_first"):
        if not provider.is_local:
            return False, f"privacy policy {task.privacy} excludes cloud provider {provider.id}"
        return True, "local provider satisfies privacy policy"
    if task.privacy == "selected_providers":
        if provider.id not in task.allowed_providers:
            return False, f"provider {provider.id} not in the selected-providers allowlist"
        return True, "provider is in the selected-providers allowlist"
    return True, ""


def rank_models(
    db: Session,
    profile: str = "auto",
    task: TaskSpec | None = None,
) -> list[dict[str, Any]]:
    """Rank available models for a profile/task. Returns newest evidence
    first; each entry carries its reasons and pricing classification."""
    task = task or TaskSpec()
    if profile not in PROFILES:
        raise ValueError(f"Unknown routing profile: {profile}")
    weights = _PROFILE_WEIGHTS[profile]
    prefs = load_router_prefs(db)
    priority_index = {pid: index for index, pid in enumerate(prefs["provider_priority"])}

    records = list(
        db.scalars(
            select(ModelRecord)
            .join(ProviderConfig)
            .where(ModelRecord.available.is_(True), ProviderConfig.enabled.is_(True))
        )
    )
    ranked: list[dict[str, Any]] = []
    for record in records:
        provider = record.provider
        capabilities = record.capabilities or {}
        pricing = pricing_for_record(record)
        reasons: list[str] = []
        excluded = False

        if task.need_tools and not capabilities.get("tools"):
            excluded = True
            reasons.append("excluded: tool calling required but unsupported")
        if task.need_vision and not capabilities.get("vision"):
            excluded = True
            reasons.append("excluded: vision required but unsupported")
        if (
            task.min_context
            and record.context_length is not None
            and record.context_length < task.min_context
        ):
            excluded = True
            reasons.append(
                f"excluded: context {record.context_length} < required {task.min_context}"
            )
        privacy_ok, privacy_reason = _privacy_filter(task, provider)
        if not privacy_ok:
            excluded = True
            reasons.append(privacy_reason)
        if profile in ("local_only", "privacy_first") and not provider.is_local:
            excluded = True
            reasons.append(f"profile {profile} requires a local model")
        if profile == "free_only" and pricing["category"] not in (
            "local_free",
            "free_hosted",
            "free_api_tier",
        ):
            excluded = True
            reasons.append(f"excluded: pricing category {pricing['category']} is not free")

        # --- component scores (0..100) -----------------------------------
        quality = 40.0
        if capabilities.get("tools"):
            quality += 15
            reasons.append("tool calling supported")
        if capabilities.get("vision"):
            quality += 10
            reasons.append("vision supported")
        if capabilities.get("reasoning"):
            quality += 15
            reasons.append("reasoning capability reported")
        bench_rate, bench_count = _benchmark_success(db, record.id)
        if bench_rate is not None:
            quality = quality * 0.5 + bench_rate * 100 * 0.5
            reasons.append(
                f"measured benchmark success {bench_rate:.0%} over {bench_count} task(s)"
            )
        else:
            reasons.append("no benchmark measurements yet (quality is capability-based only)")

        context_score = 50.0
        if record.context_length:
            context_score = min(100.0, 30 + 12 * math.log2(max(1, record.context_length / 1024)))
            if task.min_context and record.context_length >= task.min_context:
                reasons.append(f"context {record.context_length} meets requirement")
        elif task.min_context:
            context_score = 25.0
            reasons.append("context length unknown (provider did not report it)")

        category = pricing["category"]
        if category == "local_free":
            cost_score = 100.0
        elif category in ("free_hosted", "free_api_tier"):
            cost_score = 90.0
        elif category == "paid":
            per_1k = estimate_cost(pricing, 1000, 1000) or 0.0
            cost_score = max(0.0, 80.0 - per_1k * 4000.0)
            reasons.append(f"paid pricing ~${per_1k:.4f} per 1k in+out tokens")
        elif category == "unknown":
            cost_score = 35.0
            reasons.append("pricing unknown (not assumed free)")
        else:
            cost_score = 0.0

        latency_ms = _measured_latency_ms(db, record.id)
        if latency_ms is None:
            latency_score = 50.0
        else:
            latency_score = max(0.0, min(100.0, 100.0 - latency_ms / 100.0))
            reasons.append(f"measured avg latency {latency_ms:.0f} ms")

        if task.privacy == "local_first" and provider.is_local:
            reasons.append("local-first policy: preferred over cloud models")

        score = (
            weights["quality"] * quality
            + weights["cost"] * cost_score
            + weights["latency"] * latency_score
            + weights["context"] * context_score
        )
        # User-defined provider priority: gentle ordering nudge, recorded.
        if provider.id in priority_index:
            score += max(0.0, 5.0 - priority_index[provider.id])
            reasons.append("user provider priority applied")
        if task.privacy == "local_first" and provider.is_local:
            score += 5.0

        ranked.append(
            {
                "model": record,
                "provider": provider,
                "score": round(score, 2),
                "excluded": excluded,
                "reasons": reasons,
                "pricing": pricing,
                "measured_latency_ms": latency_ms,
                "benchmark_success_rate": bench_rate,
            }
        )

    eligible = [entry for entry in ranked if not entry["excluded"]]
    eligible.sort(key=lambda entry: entry["score"], reverse=True)
    return eligible


def resolve_with_router(
    db: Session,
    profile: str = "auto",
    task: TaskSpec | None = None,
) -> tuple[ProviderConfig, ModelRecord, dict[str, Any]]:
    ranked = rank_models(db, profile, task)
    if not ranked:
        raise LookupError(
            f"No available model satisfies profile '{profile}' and the task requirements. "
            "Connect a provider and run discovery, or relax the routing profile/privacy policy."
        )
    top = ranked[0]
    return top["provider"], top["model"], top
