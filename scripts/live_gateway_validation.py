"""Live gateway validation (Milestone 0.4.1 Phase 3): real Ollama
through the NEXUS gateway and agent executor.

Prerequisites: a local Ollama server with a tool-capable model pulled
(``ollama pull qwen2.5:1.5b``), then run with any venv that has the API
dependencies installed. Uses a throwaway NEXUS_DATA_DIR unless already
set. Prints one JSON evidence block. This is a manual validation
script, not a pytest test (the gated pytest equivalent for the
adapter layer is services/api/tests/test_live_provider.py).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("NEXUS_DATA_DIR", tempfile.mkdtemp(prefix="nexus-live-"))
os.environ.pop("NEXUS_API_TOKEN", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services" / "api"))

from app.database import SessionLocal, init_db
from app.main import app
from app.models import ModelRecord, ProviderConfig, UsageLedgerEntry
from app.services import gateway
from app.services.discovery import discover_models
from app.services.router import TaskSpec
from fastapi.testclient import TestClient

OLLAMA_URL = "http://127.0.0.1:11434"
evidence: dict = {}


async def gateway_checks(db) -> str:
    provider = ProviderConfig(
        id="live-ollama-gw", name="Live Ollama", kind="ollama",
        base_url=OLLAMA_URL, enabled=True, is_local=True, settings={},
    )
    db.add(provider)
    db.commit()

    # 1. Discovery
    discovery_result = await discover_models(db, provider_ids={provider.id})
    evidence["discovery"] = discovery_result
    record = db.query(ModelRecord).filter_by(provider_id=provider.id).first()
    evidence["discovery"]["registered"] = record.id if record else None
    evidence["discovery"]["capabilities"] = record.capabilities if record else None
    assert record, "no model discovered from live Ollama"

    # 2+3. Direct gateway chat (non-streaming call path)
    outcome = await gateway.chat_via_gateway(
        db,
        messages=[{"role": "user", "content": "Reply with exactly the word: pong"}],
        model_id=record.id,
        max_tokens=32,
        request_id="live-chat-1",
    )
    evidence["gateway_chat"] = {
        "content": outcome.result.content[:120],
        "model": outcome.model.id,
        "attempts": outcome.attempts,
        "usage": outcome.result.usage,
    }

    # 4. Tool-schema passthrough + real tool calling attempt
    tools = [{
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write text content to a file at a relative path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    }]
    tool_outcome = await gateway.chat_via_gateway(
        db,
        messages=[{"role": "user", "content": "Create a file named hello.txt containing the text bonjour by calling write_file."}],
        model_id=record.id,
        tools=tools,
        max_tokens=256,
        request_id="live-tool-1",
    )
    evidence["tool_call_attempt"] = {
        "tool_calls": [
            {"name": tc.name, "arguments": tc.arguments}
            for tc in (tool_outcome.result.tool_calls or [])
        ],
        "content": (tool_outcome.result.content or "")[:160],
    }

    # 5. Cancellation mid-generation
    slow = asyncio.create_task(gateway.chat_via_gateway(
        db,
        messages=[{"role": "user", "content": "Count slowly from 1 to 2000, one number per line."}],
        model_id=record.id,
        max_tokens=4096,
        request_id="live-cancel-1",
    ))
    await asyncio.sleep(0.6)
    slow.cancel()
    cancelled = False
    try:
        await slow
    except asyncio.CancelledError:
        cancelled = True
    evidence["cancellation"] = {"propagated_as_cancelled": cancelled}

    # 6. Provider disconnection fallback: dead provider ranks first via
    #    selected_providers + priority is not set; use explicit ordering by
    #    making the dead provider local (free) too -- connection refused is
    #    not_transmitted so fallback must reach Ollama regardless of order
    #    as long as Ollama stays within max_candidates.
    dead = ProviderConfig(
        id="live-dead", name="Dead Local", kind="openai_compatible",
        base_url="http://127.0.0.1:59997/v1", enabled=True, is_local=True, settings={},
    )
    db.add(dead)
    db.commit()
    await discover_models(db, provider_ids={dead.id})  # expected failure entry; must not crash
    dead_record = ModelRecord(
        id="live-dead::fake", provider_id=dead.id, name="fake",
        display_name="fake", family="test", context_length=128000,
        capabilities={"tools": True}, installed=True, available=True,
    )
    db.add(dead_record)
    db.commit()
    # Direct call to the disconnected provider: must fail honestly with a
    # not_transmitted ledger row (never claimed billed or free).
    dead_error = None
    try:
        await gateway.chat_via_gateway(
            db,
            messages=[{"role": "user", "content": "hi"}],
            model_id=dead_record.id,
            max_tokens=16,
            request_id="live-dead-1",
        )
    except gateway.GatewayError as exc:
        dead_error = str(exc)
    evidence["disconnect_direct"] = {"gateway_error": dead_error}
    fb = await gateway.chat_via_gateway(
        db,
        messages=[{"role": "user", "content": "Reply with exactly: fallback-ok"}],
        profile="auto",
        task=TaskSpec(privacy="selected_providers", allowed_providers=[dead.id, provider.id]),
        max_tokens=32,
        request_id="live-fallback-1",
    )
    evidence["disconnect_fallback"] = {
        "content": fb.result.content[:80],
        "model": fb.model.id,
        "attempts": fb.attempts,
    }
    return record.id


async def main() -> None:
    init_db()
    with SessionLocal() as db:
        model_id = await gateway_checks(db)
        with TestClient(app) as client:
            # 7. Agent executor with real tool calling, real file on disk
            workdir = Path(tempfile.mkdtemp(prefix="nexus-live-proj-"))
            evidence["agent_workdir"] = str(workdir)
            project = client.post("/api/projects", json={"name": "Live GW", "path": str(workdir)})
            assert project.status_code == 201, project.text
            run = client.post("/api/agents/runs", json={
                "project_id": project.json()["id"],
                "agent_id": "coding",
                "goal": "Create a file hello.txt in the project containing exactly the text: bonjour. Then confirm completion.",
                "model_id": model_id,
            })
            assert run.status_code == 202, run.text
            run_id = run.json()["id"]
            deadline = time.monotonic() + 420
            last = {}
            while time.monotonic() < deadline:
                await asyncio.sleep(0)  # no-op, keep loop simple
                last = client.get(f"/api/agents/runs/{run_id}").json()
                if last.get("status") in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(2)  # noqa: ASYNC251 - manual polling script
            # 8. Auto-routing agent run (per-iteration Smart Router)
            auto_run = client.post("/api/agents/runs", json={
                "project_id": project.json()["id"],
                "agent_id": "coding",
                "goal": "Create a file auto.txt containing exactly the text: routed. Then confirm completion.",
                "model_id": "auto:local_only",
            })
            assert auto_run.status_code == 202, auto_run.text
            auto_id = auto_run.json()["id"]
            deadline = time.monotonic() + 420
            auto_last = {}
            while time.monotonic() < deadline:
                auto_last = client.get(f"/api/agents/runs/{auto_id}").json()
                if auto_last.get("status") in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(2)  # noqa: ASYNC251 - manual polling script
            auto_file = workdir / "auto.txt"
            evidence["agent_run_auto"] = {
                "run_id": auto_id,
                "status": auto_last.get("status"),
                "model_id": auto_last.get("model_id"),
                "error": auto_last.get("error"),
                "auto_exists": auto_file.exists(),
                "auto_content": auto_file.read_text(encoding="utf-8")[:100] if auto_file.exists() else None,
            }
            hello = workdir / "hello.txt"
            evidence["agent_run"] = {
                "run_id": run_id,
                "status": last.get("status"),
                "error": last.get("error"),
                "metrics": last.get("metrics"),
                "hello_exists": hello.exists(),
                "hello_content": hello.read_text(encoding="utf-8")[:100] if hello.exists() else None,
            }
        db.expire_all()
        from sqlalchemy import select

        rows = db.scalars(
            select(UsageLedgerEntry).where(UsageLedgerEntry.request_id.startswith("agent:"))
        ).all()
        evidence["agent_ledger"] = [
            {"request_id": r.request_id, "status": r.status, "model_id": r.model_id,
             "in": r.input_tokens, "out": r.output_tokens}
            for r in rows
        ]
        live_rows = db.scalars(
            select(UsageLedgerEntry).where(UsageLedgerEntry.request_id.startswith("live-"))
        ).all()
        evidence["live_ledger"] = [
            {"request_id": r.request_id, "status": r.status, "cost_status": r.cost_status,
             "latency_ms": r.latency_ms}
            for r in live_rows
        ]


if __name__ == "__main__":
    asyncio.run(main())
    print(json.dumps(evidence, indent=2, default=str))
