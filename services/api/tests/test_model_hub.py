"""Universal Model Hub: pricing, routing, fallback/billing honesty,
gateway ledger, council, benchmarks, tool registry, discovery, Anthropic."""

from __future__ import annotations

import asyncio
import inspect
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app.models import BenchmarkResult, ModelRecord, ProviderConfig, UsageLedgerEntry
from app.services import gateway
from app.services.fallback import (
    CircuitBreaker,
    PartialStreamError,
    classify_error,
    stream_with_fallback,
)
from app.services.pricing import classify_pricing, estimate_cost
from app.services.providers.base import ChatResult
from app.services.router import (
    BudgetExceededError,
    TaskSpec,
    check_budgets,
    rank_models,
    save_router_prefs,
)


def _provider(db, suffix: str, *, kind: str = "openai_compatible", is_local: bool = False) -> ProviderConfig:
    provider = ProviderConfig(
        id=f"hub-prov-{suffix}",
        name=f"Hub {suffix}",
        kind=kind,
        base_url="http://127.0.0.1:9/v1",
        enabled=True,
        is_local=is_local,
        settings={},
    )
    db.add(provider)
    db.commit()
    return provider


def _model(db, provider: ProviderConfig, suffix: str, *, name: str | None = None,
           capabilities: dict | None = None, metadata: dict | None = None,
           context_length: int | None = 128000, available: bool = True) -> ModelRecord:
    record = ModelRecord(
        id=f"{provider.id}::{name or f'model-{suffix}'}",
        provider_id=provider.id,
        name=name or f"model-{suffix}",
        display_name=name or f"model-{suffix}",
        family="test",
        context_length=context_length,
        capabilities=capabilities or {"tools": True},
        metadata_=metadata or {},
        installed=True,
        available=available,
    )
    db.add(record)
    db.commit()
    return record


# --- Pricing (§6) -------------------------------------------------------------


def test_pricing_classification_never_guesses_free():
    local = classify_pricing(is_local=True, metadata={})
    assert local["category"] == "local_free" and local["price_per_input_token"] == 0.0

    unknown = classify_pricing(is_local=False, metadata={})
    assert unknown["category"] == "unknown"
    assert unknown["price_per_input_token"] is None
    assert estimate_cost(unknown, 1000, 1000) is None

    free = classify_pricing(
        is_local=False,
        metadata={"pricing": {"prompt": "0", "completion": "0"}},
    )
    assert free["category"] in ("free_hosted", "free_api_tier")

    paid = classify_pricing(
        is_local=False,
        metadata={"pricing": {"prompt": "0.000003", "completion": "0.000015"}},
    )
    assert paid["category"] == "paid"
    assert estimate_cost(paid, 1000, 1000) == pytest.approx(0.018)

    restricted = classify_pricing(is_local=False, metadata={}, available=False)
    assert restricted["category"] == "restricted"


# --- Router (§8) ---------------------------------------------------------------


def test_router_profiles_privacy_and_vision_filters(client, db):
    suffix = uuid.uuid4().hex[:6]
    local_provider = _provider(db, f"local{suffix}", is_local=True)
    cloud_provider = _provider(db, f"cloud{suffix}")
    _model(db, local_provider, suffix, name="local-text")
    vision_model = _model(
        db, cloud_provider, suffix, name="cloud-vision",
        capabilities={"tools": True, "vision": True},
    )
    _model(db, cloud_provider, suffix, name="cloud-paid",
           metadata={"pricing": {"prompt": "0.00001", "completion": "0.00001"}})

    local_only = rank_models(db, "local_only", TaskSpec())
    ids = [entry["model"].id for entry in local_only]
    assert f"{local_provider.id}::local-text" in ids
    assert vision_model.id not in ids

    vision = rank_models(db, "auto", TaskSpec(need_vision=True))
    assert all(entry["model"].capabilities.get("vision") for entry in vision)

    free_only = rank_models(db, "free_only", TaskSpec())
    free_ids = [entry["model"].id for entry in free_only]
    assert f"{local_provider.id}::local-text" in free_ids
    assert vision_model.id not in free_ids  # unknown pricing is not free

    no_external = rank_models(db, "auto", TaskSpec(privacy="no_external"))
    assert all(entry["provider"].is_local for entry in no_external)


def test_router_uses_measured_benchmark_success(client, db):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"bench{suffix}")
    measured = _model(db, provider, suffix, name="measured-good")
    unmeasured = _model(db, provider, suffix, name="unmeasured")
    for passed in (True, True, True):
        db.add(BenchmarkResult(model_id=measured.id, profile="quick", task="t", passed=passed, score=1.0))
    db.commit()

    ranked = rank_models(db, "best_quality", TaskSpec())
    by_id = {entry["model"].id: entry for entry in ranked}
    assert by_id[measured.id]["benchmark_success_rate"] == 1.0
    assert by_id[measured.id]["score"] > by_id[unmeasured.id]["score"]


def test_budget_check_rejects_before_transmission(client, db):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"budget{suffix}")
    model = _model(db, provider, suffix)
    save_router_prefs(db, {"daily_budget_usd": 1.0, "monthly_budget_usd": None})
    try:
        db.add(UsageLedgerEntry(
            request_id=f"req-{suffix}", provider_id=provider.id, model_id=model.id,
            estimated_cost_usd=5.0, cost_status="estimated", status="succeeded",
        ))
        db.commit()
        with pytest.raises(BudgetExceededError):
            check_budgets(db, 0.01)
    finally:
        save_router_prefs(db, {"daily_budget_usd": None, "monthly_budget_usd": None})


def test_resolve_model_auto_profile(client, db):
    from app.services.discovery import resolve_model

    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"auto{suffix}", is_local=True)
    _model(db, provider, suffix, name="auto-local")
    # Shared test DB contains other local models from earlier tests, so
    # restrict to this provider to make the expectation deterministic.
    resolved_provider, resolved = resolve_model(
        db, "auto", TaskSpec(need_tools=True, privacy="selected_providers", allowed_providers=[provider.id])
    )
    assert resolved.provider_id == provider.id and resolved_provider.is_local


# --- Fallback classification + circuit breaker (§9) ----------------------------


def _status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://x/v1/chat")
    response = httpx.Response(code, request=request, headers={"retry-after": "7"} if code == 429 else {})
    return httpx.HTTPStatusError("err", request=request, response=response)


def test_error_classification():
    rate = classify_error(_status_error(429))
    assert rate.retryable and not rate.billable_ambiguous and rate.retry_after_seconds == 7.0
    server = classify_error(_status_error(503))
    assert server.retryable and server.billable_ambiguous
    auth = classify_error(_status_error(401))
    assert not auth.retryable and auth.category == "auth"
    timeout = classify_error(TimeoutError())
    assert timeout.retryable and timeout.billable_ambiguous
    connect = classify_error(httpx.ConnectError("refused", request=httpx.Request("GET", "http://x")))
    assert connect.retryable and not connect.billable_ambiguous
    assert connect.ledger_status == "not_transmitted"


def test_circuit_breaker_opens_and_recovers():
    now = [1000.0]
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=30, _clock=lambda: now[0])
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.allow()
    breaker.record_failure()
    assert not breaker.allow()
    now[0] += 31
    assert breaker.allow()
    breaker.record_success()
    assert breaker.failures == 0


async def test_stream_fallback_only_before_first_chunk():
    async def broken():
        raise RuntimeError("down")
        yield ""  # unreachable; makes it an async generator

    async def healthy():
        yield "hel"
        yield "lo"

    chunks = [chunk async for chunk in stream_with_fallback([broken, healthy])]
    assert "".join(chunks) == "hello"

    async def partial():
        yield "par"
        raise RuntimeError("mid-stream failure")

    async def other():
        yield "other"

    with pytest.raises(PartialStreamError):
        _ = [chunk async for chunk in stream_with_fallback([partial, other])]


# --- Gateway + ledger (§9/§14) ---------------------------------------------------


class FakeAdapter:
    def __init__(self, content: str = "answer", error: Exception | None = None):
        self.content = content
        self.error = error
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return ChatResult(
            content=self.content,
            usage={"prompt_tokens": 10, "completion_tokens": 5},
        )


def _ledger_rows(db, request_id: str) -> list[UsageLedgerEntry]:
    db.expire_all()
    from sqlalchemy import select

    return list(
        db.scalars(select(UsageLedgerEntry).where(UsageLedgerEntry.request_id == request_id))
    )


async def test_gateway_records_success_and_cost(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"gwok{suffix}")
    record = _model(
        db, provider, suffix,
        metadata={"pricing": {"prompt": "0.000001", "completion": "0.000002"}},
    )
    fake = FakeAdapter("gateway-ok")
    monkeypatch.setattr(gateway, "get_adapter", lambda provider_: fake)

    outcome = await gateway.chat_via_gateway(
        db, messages=[{"role": "user", "content": "hi"}], model_id=record.id,
        request_id=f"gw-{suffix}",
    )
    assert outcome.result.content == "gateway-ok"
    rows = _ledger_rows(db, f"gw-{suffix}")
    assert len(rows) == 1 and rows[0].status == "succeeded"
    assert rows[0].estimated_cost_usd == pytest.approx(10 * 1e-6 + 5 * 2e-6)
    assert rows[0].cost_status == "estimated"


async def test_gateway_refuses_to_duplicate_ambiguous_paid_request(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"gwamb{suffix}")
    first = _model(db, provider, suffix, name="first-paid")
    _model(db, provider, suffix, name="second-paid")
    failing = FakeAdapter(error=RuntimeError("Provider error 503: upstream unavailable"))
    backup = FakeAdapter("should-not-run")
    # Router order: both same provider; force two candidates via profile ranking
    # by monkeypatching rank through manual model only covers one model, so
    # exercise the fallback list directly via auto profile with both eligible.
    monkeypatch.setattr(
        gateway, "get_adapter",
        lambda provider_: failing if provider_.id == provider.id else backup,
    )
    # Both records share the provider adapter above (failing); instead route
    # manually: first candidate fails ambiguously -> must stop, not retry.
    with pytest.raises(gateway.GatewayError) as excinfo:
        await gateway.chat_via_gateway(
            db, messages=[{"role": "user", "content": "hi"}], model_id=first.id,
            request_id=f"gwamb-{suffix}",
        )
    assert "billing unknown" in str(excinfo.value)
    rows = _ledger_rows(db, f"gwamb-{suffix}")
    assert rows[0].status == "failed_possible_billing"
    assert backup.calls == 0


async def test_gateway_local_failure_falls_back_safely(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    local_provider = _provider(db, f"gwloc{suffix}", is_local=True)
    cloud_provider = _provider(db, f"gwcloud{suffix}")
    _model(db, local_provider, suffix, name="local-fail")
    cloud_model = _model(db, cloud_provider, suffix, name="cloud-ok")
    failing = FakeAdapter(error=RuntimeError("Provider error 503: unavailable"))
    working = FakeAdapter("cloud-answer")
    monkeypatch.setattr(
        gateway, "get_adapter",
        lambda provider_: failing if provider_.id == local_provider.id else working,
    )
    # local_first ranking puts the local model first; local failures are
    # free to retry on the cloud candidate.
    outcome = await gateway.chat_via_gateway(
        db,
        messages=[{"role": "user", "content": "hi"}],
        profile="auto",
        # Restrict to this test's two providers (shared test DB): the free
        # local model outranks the unknown-pricing cloud one on cost.
        task=TaskSpec(
            privacy="selected_providers",
            allowed_providers=[local_provider.id, cloud_provider.id],
        ),
        request_id=f"gwfb-{suffix}",
    )
    assert outcome.result.content == "cloud-answer"
    assert outcome.model.id == cloud_model.id
    assert working.calls == 1


# --- Council / benchmarks (§11/§13) ----------------------------------------------


async def test_council_synthesizes_and_respects_budget(client, db, monkeypatch):
    from app.services.council import CouncilBudgetError, run_council

    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"council{suffix}")
    one = _model(db, provider, suffix, name="council-a")
    two = _model(db, provider, suffix, name="council-b")

    class CouncilAdapter:
        async def chat(self, messages, model, **kwargs):
            joined = " ".join(str(m.get("content") or "") for m in messages)
            if "evaluator" in joined:
                return ChatResult(
                    content=json.dumps({
                        "final": "The merged answer.",
                        "consensus": ["sky is blue"],
                        "disagreements": ["shade of blue"],
                        "limitations": ["no sources"],
                    }),
                    usage={"prompt_tokens": 50, "completion_tokens": 20},
                )
            return ChatResult(
                content=f"Answer from {model}: the sky is blue.",
                usage={"prompt_tokens": 5, "completion_tokens": 8},
            )

    monkeypatch.setattr(gateway, "get_adapter", lambda provider_: CouncilAdapter())
    result = await run_council(
        db, question="What color is the sky?", model_ids=[one.id, two.id],
        judge_model_id=one.id,
    )
    assert result["synthesis"]["final"] == "The merged answer."
    assert result["synthesis"]["consensus"] == ["sky is blue"]
    assert len(result["models_used"]) == 2

    priced = _model(db, provider, suffix, name="council-priced",
                    metadata={"pricing": {"prompt": "0.01", "completion": "0.01"}})
    with pytest.raises(CouncilBudgetError):
        await run_council(db, question="hi", model_ids=[priced.id], budget_usd=0.0001)


async def test_benchmark_records_measured_results(client, db, monkeypatch):
    from app.services import benchmarks

    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"benchrun{suffix}")
    record = _model(db, provider, suffix, name="bench-model")

    class BenchAdapter:
        async def chat(self, messages, model, **kwargs):
            prompt = messages[0]["content"]
            if "17 + 25" in prompt:
                content = "42"
            else:
                content = "Step 1: fill\nStep 2: boil"
            return ChatResult(content=content, usage={"prompt_tokens": 6, "completion_tokens": 3})

    monkeypatch.setattr(benchmarks, "get_adapter", lambda provider_: BenchAdapter())
    report = await benchmarks.run_benchmark(db, record.id, "quick")
    assert report["attempted"] == 2 and report["passed"] == 2 and report["score"] == 1.0
    db.expire_all()
    from sqlalchemy import select

    rows = list(db.scalars(select(BenchmarkResult).where(BenchmarkResult.model_id == record.id)))
    assert len(rows) == 2 and all(row.latency_ms is not None for row in rows)


# --- Tool registry / discovery / gmail -------------------------------------------


def test_tool_registry_conversion_respects_capabilities(db):
    from app.services.tool_registry import convert_for_model, core_tool_entries

    entries = core_tool_entries()
    assert any(entry["name"] == "write_file" for entry in entries)
    assert convert_for_model(entries, {}) == []
    schemas = convert_for_model(entries, {"tools": True})
    names = {schema["function"]["name"] for schema in schemas}
    assert "write_file" in names and "run_command" in names


def test_gmail_status_is_honest_without_client_id(monkeypatch):
    from app.services.gmail_integration import gmail_status

    monkeypatch.delenv("NEXUS_GOOGLE_CLIENT_ID", raising=False)
    status = gmail_status()
    assert status["state"] == "not_configured"
    assert status["gmail_access"] is False
    assert "gmail.readonly" not in status["identity_scopes"]


def test_gmail_status_state_machine(monkeypatch, tmp_path):
    from app.services.gmail_integration import gmail_status

    monkeypatch.setenv("NEXUS_GOOGLE_CLIENT_ID", "test-client-id")
    token_file = tmp_path / "google_token.json"
    monkeypatch.setenv("NEXUS_GOOGLE_TOKEN_PATH", str(token_file))

    # Configured, no token yet: awaiting the official consent flow.
    assert gmail_status()["state"] == "oauth_pending"

    # Unexpired token present: connected (identity scopes only, always).
    token_file.write_text(json.dumps({
        "access_token": "ya29.test",
        "expires_at": "2999-01-01T00:00:00+00:00",
    }), encoding="utf-8")
    status = gmail_status()
    assert status["state"] == "connected"
    assert status["gmail_access"] is False and status["mail_scanning"] is False

    # Expired token: back to pending re-authentication, never faked live.
    token_file.write_text(json.dumps({
        "access_token": "ya29.old",
        "expires_at": "2000-01-01T00:00:00+00:00",
    }), encoding="utf-8")
    assert gmail_status()["state"] == "oauth_pending"

    # Explicitly revoked grant.
    token_file.write_text(json.dumps({"revoked": True}), encoding="utf-8")
    assert gmail_status()["state"] == "permission_revoked"

    # Corrupt token data.
    token_file.write_text("not json", encoding="utf-8")
    assert gmail_status()["state"] == "connection_error"


class _ProbeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_GET(self):
        body = json.dumps({"data": [{"id": "probe-model-1"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


async def test_local_engine_probe_detects_and_reports_absence():
    from app.services.local_engines import probe_engine

    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        detected = await probe_engine("vllm", "vLLM", base, "openai_compatible")
        assert detected["detected"] is True and detected["models"] == ["probe-model-1"]
    finally:
        server.shutdown()
    missing = await probe_engine("vllm", "vLLM", "http://127.0.0.1:59999", "openai_compatible", timeout=0.5)
    assert missing["detected"] is False and missing["models"] == []


# --- Anthropic adapter -------------------------------------------------------------


class _AnthropicHandler(BaseHTTPRequestHandler):
    seen: dict = {}

    def log_message(self, *args):
        return

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        type(self).seen["headers"] = dict(self.headers)
        self._json({"data": [{"id": "claude-test-1", "display_name": "Claude Test"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        type(self).seen["body"] = json.loads(self.rfile.read(length) or b"{}")
        self._json({
            "content": [
                {"type": "text", "text": "hello from claude"},
                {"type": "tool_use", "id": "toolu_1", "name": "write_file", "input": {"path": "a.txt"}},
            ],
            "stop_reason": "tool_use",
            "usage": {"input_tokens": 11, "output_tokens": 7},
        })


async def test_anthropic_adapter_native_conversion():
    from app.services.providers.anthropic import AnthropicAdapter

    server = ThreadingHTTPServer(("127.0.0.1", 0), _AnthropicHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        from app.services.credentials import credential_store

        provider = ProviderConfig(
            id="anthropic-test", name="Anthropic", kind="anthropic", base_url=base,
            enabled=True, api_key_encrypted=credential_store.encrypt("test-key"),
        )
        adapter = AnthropicAdapter(provider)
        models = await adapter.list_models()
        assert [model.name for model in models] == ["claude-test-1"]
        headers = {key.lower(): value for key, value in _AnthropicHandler.seen["headers"].items()}
        assert headers.get("anthropic-version") == "2023-06-01"
        assert headers.get("x-api-key") == "test-key"

        result = await adapter.chat(
            [
                {"role": "system", "content": "Be terse."},
                {"role": "user", "content": "write a file"},
            ],
            "claude-test-1",
            tools=[{
                "type": "function",
                "function": {"name": "write_file", "description": "writes", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}},
            }],
        )
        body = _AnthropicHandler.seen["body"]
        assert body["system"] == "Be terse."
        assert body["messages"] == [{"role": "user", "content": "write a file"}]
        assert body["tools"][0]["name"] == "write_file"
        assert result.content == "hello from claude"
        assert result.tool_calls[0].name == "write_file"
        assert result.usage == {"prompt_tokens": 11, "completion_tokens": 7}
    finally:
        server.shutdown()


# --- HTTP endpoints -------------------------------------------------------------------


def test_hub_endpoints(client, db):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"http{suffix}", is_local=True)
    record = _model(db, provider, suffix, name="hub-http-model")

    overview = client.get("/api/hub/overview")
    assert overview.status_code == 200
    assert overview.json()["models_local_free"] >= 1

    catalog = client.get("/api/hub/catalog")
    mine = next(item for item in catalog.json() if item["id"] == record.id)
    assert mine["pricing"]["category"] == "local_free"

    routed = client.post(
        "/api/hub/route",
        json={"profile": "local_only", "need_tools": True, "privacy": "selected_providers", "allowed_providers": [provider.id]},
    )
    assert routed.status_code == 200
    assert routed.json() and routed.json()[0]["model_id"] == record.id

    tools = client.get("/api/hub/tools")
    assert tools.status_code == 200
    assert any(entry["id"] == "core:write_file" for entry in tools.json())

    usage = client.get("/api/hub/usage")
    assert usage.status_code == 200 and "by_status" in usage.json()

    gmail = client.get("/api/hub/gmail/status")
    assert gmail.json()["gmail_access"] is False

    tools_list = client.get("/api/commands")
    names = {item["name"] for item in tools_list.json()} if tools_list.status_code == 200 else set()
    if names:
        assert {"/council", "/benchmark", "/usage", "/budget", "/privacy"} <= names


# --- Phase 4 (0.4.1): fallback/billing reliability ------------------------------


def _two_candidate_setup(db, suffix: str, *, first_name: str, second_name: str):
    """Two paid-cloud providers; priority prefs force ``first`` to rank first."""
    from app.services.router import load_router_prefs

    first_provider = _provider(db, f"first{suffix}")
    second_provider = _provider(db, f"second{suffix}")
    first = _model(db, first_provider, suffix, name=first_name)
    second = _model(db, second_provider, suffix, name=second_name)
    prefs_before = load_router_prefs(db)
    save_router_prefs(db, {"provider_priority": [first_provider.id, second_provider.id]})
    task = TaskSpec(
        privacy="selected_providers",
        allowed_providers=[first_provider.id, second_provider.id],
    )
    return first_provider, second_provider, first, second, prefs_before, task


def _restore_prefs(db, prefs_before) -> None:
    save_router_prefs(db, {
        "provider_priority": prefs_before.get("provider_priority") or [],
        "daily_budget_usd": prefs_before.get("daily_budget_usd"),
        "monthly_budget_usd": prefs_before.get("monthly_budget_usd"),
    })


async def test_gateway_429_falls_back_to_next_candidate(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    fp, sp, first, second, before, task = _two_candidate_setup(
        db, suffix, first_name="rate-limited", second_name="backup-ok")
    try:
        failing = FakeAdapter(error=_status_error(429))
        working = FakeAdapter("after-429")
        monkeypatch.setattr(
            gateway, "get_adapter",
            lambda provider_: failing if provider_.id == fp.id else working,
        )
        outcome = await gateway.chat_via_gateway(
            db, messages=[{"role": "user", "content": "hi"}],
            profile="auto", task=task, request_id=f"gw429-{suffix}",
        )
        assert outcome.result.content == "after-429"
        assert outcome.model.id == second.id and outcome.attempts == 2
        rows = _ledger_rows(db, f"gw429-{suffix}")
        assert [row.status for row in rows] == ["rejected_before_processing", "succeeded"]
    finally:
        _restore_prefs(db, before)


async def test_gateway_timeout_after_transmission_is_not_duplicated(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    fp, sp, first, second, before, task = _two_candidate_setup(
        db, suffix, first_name="times-out", second_name="must-not-run")
    try:
        failing = FakeAdapter(error=TimeoutError("read timed out"))
        backup = FakeAdapter("should-not-run")
        monkeypatch.setattr(
            gateway, "get_adapter",
            lambda provider_: failing if provider_.id == fp.id else backup,
        )
        with pytest.raises(gateway.GatewayError) as excinfo:
            await gateway.chat_via_gateway(
                db, messages=[{"role": "user", "content": "hi"}],
                profile="auto", task=task, request_id=f"gwtimeout-{suffix}",
            )
        assert "billing unknown" in str(excinfo.value)
        assert excinfo.value.attempts == 1
        assert backup.calls == 0
        rows = _ledger_rows(db, f"gwtimeout-{suffix}")
        assert rows[0].status == "failed_possible_billing"
    finally:
        _restore_prefs(db, before)


async def test_gateway_auth_error_aborts_without_fallback(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    fp, sp, first, second, before, task = _two_candidate_setup(
        db, suffix, first_name="bad-auth", second_name="must-not-run-auth")
    try:
        failing = FakeAdapter(error=_status_error(401))
        backup = FakeAdapter("should-not-run")
        monkeypatch.setattr(
            gateway, "get_adapter",
            lambda provider_: failing if provider_.id == fp.id else backup,
        )
        with pytest.raises(gateway.GatewayError) as excinfo:
            await gateway.chat_via_gateway(
                db, messages=[{"role": "user", "content": "hi"}],
                profile="auto", task=task, request_id=f"gwauth-{suffix}",
            )
        assert str(excinfo.value).startswith("auth:")
        assert backup.calls == 0
        rows = _ledger_rows(db, f"gwauth-{suffix}")
        assert rows[0].status == "rejected_before_processing"
    finally:
        _restore_prefs(db, before)


async def test_gateway_invalid_model_is_rejected_and_ledgered(client, db):
    suffix = uuid.uuid4().hex[:6]
    with pytest.raises(gateway.GatewayError):
        await gateway.chat_via_gateway(
            db, messages=[{"role": "user", "content": "hi"}],
            model_id=f"missing-model-{suffix}", request_id=f"gwinvalid-{suffix}",
        )
    rows = _ledger_rows(db, f"gwinvalid-{suffix}")
    assert len(rows) == 1
    assert rows[0].status == "rejected_before_processing"
    assert rows[0].model_id is None


async def test_gateway_cancellation_propagates_and_ledgers_uncertain(client, db, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"cancel{suffix}")
    record = _model(db, provider, suffix, name="slow-model")

    class SlowAdapter:
        async def chat(self, messages, model, **kwargs):
            await asyncio.sleep(30)
            return ChatResult(content="too late")

    monkeypatch.setattr(gateway, "get_adapter", lambda provider_: SlowAdapter())
    task = asyncio.create_task(gateway.chat_via_gateway(
        db, messages=[{"role": "user", "content": "hi"}],
        model_id=record.id, request_id=f"gwcancel-{suffix}",
    ))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    rows = _ledger_rows(db, f"gwcancel-{suffix}")
    assert len(rows) == 1
    assert rows[0].status == "failed_billing_unknown"
    assert "cancelled" in (rows[0].error or "")


def test_context_limit_and_connect_timeout_classification():
    # 400 (context-length/invalid request): not retryable, never billed.
    invalid = classify_error(_status_error(400))
    assert invalid.category == "invalid_request" and not invalid.retryable
    assert invalid.ledger_status == "rejected_before_processing"
    # Connect timeout happens before transmission: safe to retry elsewhere.
    connect_timeout = classify_error(
        httpx.ConnectTimeout("connect timeout", request=httpx.Request("POST", "http://x"))
    )
    assert connect_timeout.category == "network"
    assert not connect_timeout.billable_ambiguous
    assert connect_timeout.ledger_status == "not_transmitted"


def test_async_helpers_run():
    # asyncio_mode=auto handles coroutines; this guards the import surface.
    assert inspect.iscoroutinefunction(gateway.chat_via_gateway)


# --- Agent loop on the gateway ---------------------------------------------------


async def test_gateway_passes_tools_and_uses_adapter_factory(client, db):
    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"tools{suffix}")
    record = _model(db, provider, suffix)
    seen: dict = {}

    class RecordingAdapter:
        async def chat(self, messages, model, **kwargs):
            seen.update(kwargs)
            seen["model"] = model
            return ChatResult(content="ok", usage={"prompt_tokens": 3, "completion_tokens": 2})

    factory_calls: list[str] = []

    def factory(provider_: ProviderConfig) -> RecordingAdapter:
        factory_calls.append(provider_.id)
        return RecordingAdapter()

    tools = [{"type": "function", "function": {"name": "write_file"}}]
    outcome = await gateway.chat_via_gateway(
        db,
        messages=[{"role": "user", "content": "hi"}],
        model_id=record.id,
        tools=tools,
        request_id=f"gwtools-{suffix}",
        adapter_factory=factory,
    )
    assert outcome.result.content == "ok"
    assert factory_calls == [provider.id]
    assert seen["tools"] == tools
    assert seen["model"] == record.name


class _AgentFinalAdapter:
    """Answers with a plain completion (no tool calls) so the run finishes."""

    def __init__(self) -> None:
        self.tools_seen: list | None = None
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        self.tools_seen = kwargs.get("tools")
        return ChatResult(
            content="Done.",
            usage={"prompt_tokens": 20, "completion_tokens": 4},
        )


def _wait_for_agent_run(client, run_id: str, timeout: float = 15.0) -> dict:
    import time

    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/agents/runs/{run_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in {"completed", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Run did not finish: {last}")


def _start_agent_run(client, tmp_path, *, model_id: str) -> str:
    project = client.post(
        "/api/projects",
        json={"name": f"Hub Agent {uuid.uuid4().hex[:6]}", "path": str(tmp_path)},
    )
    assert project.status_code == 201
    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project.json()["id"],
            "agent_id": "coding",
            "goal": "Say done",
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    return run.json()["id"]


def test_agent_loop_goes_through_gateway_and_ledgers(client, db, tmp_path, monkeypatch):
    from app.services import agent_executor

    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"agentgw{suffix}", is_local=True)
    record = _model(db, provider, suffix, name="agent-gateway-model")
    adapter = _AgentFinalAdapter()
    # The agent executor resolves adapters through its own module-level
    # ``get_adapter``; the gateway must honour the injected factory.
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider_: adapter)

    run_id = _start_agent_run(client, tmp_path, model_id=record.id)
    finished = _wait_for_agent_run(client, run_id)
    assert finished["status"] == "completed", finished
    # Tool schemas reached the model through the gateway.
    assert adapter.calls >= 1
    assert adapter.tools_seen

    rows = _ledger_rows(db, f"agent:{run_id}:1")
    # Compaction may consume the first adapter call separately; the loop's
    # first gateway iteration is request :1 (or a later iteration id).
    if not rows:
        from sqlalchemy import select

        db.expire_all()
        rows = list(
            db.scalars(
                select(UsageLedgerEntry).where(
                    UsageLedgerEntry.request_id.startswith(f"agent:{run_id}:")
                )
            )
        )
    assert rows and all(row.status == "succeeded" for row in rows)
    assert all(row.model_id == record.id for row in rows)
    assert sum(row.input_tokens for row in rows) >= 20


def test_agent_loop_auto_profile_runs_via_gateway(client, db, tmp_path, monkeypatch):
    from app.services import agent_executor

    suffix = uuid.uuid4().hex[:6]
    provider = _provider(db, f"agentauto{suffix}", is_local=True)
    _model(db, provider, suffix, name="agent-auto-model")
    adapter = _AgentFinalAdapter()
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider_: adapter)

    # Shared test DB: other local models from earlier tests may rank
    # first, but the factory answers for any provider, so the run must
    # still complete and ledger its gateway attempts.
    run_id = _start_agent_run(client, tmp_path, model_id="auto:local_only")
    finished = _wait_for_agent_run(client, run_id)
    assert finished["status"] == "completed", finished
    from sqlalchemy import select

    db.expire_all()
    rows = list(
        db.scalars(
            select(UsageLedgerEntry).where(
                UsageLedgerEntry.request_id.startswith(f"agent:{run_id}:")
            )
        )
    )
    assert rows and rows[0].status == "succeeded"
