"""Model benchmarking (§13) -- measured results only.

Profiles run deterministic, checkable mini-tasks through the model's own
adapter and record latency/tokens/pass-fail in ``benchmark_results``.
No subjective scores are invented: ``score`` is the fraction of passed
tasks in the run, and tasks the model cannot attempt (e.g. vision on a
text-only model) are recorded as skipped-by-capability, not as passes.
Benchmarks only run when explicitly requested (paid calls cost money).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from ..models import BenchmarkResult, ModelRecord
from .gateway import record_usage
from .pricing import estimate_cost, pricing_for_record
from .providers import get_adapter


@dataclass(frozen=True)
class BenchTask:
    name: str
    prompt: str
    check: Callable[[str], bool]
    needs_vision: bool = False


def _arithmetic(text: str) -> bool:
    return re.search(r"\b42\b", text) is not None


def _coding(text: str) -> bool:
    return "def add" in text and "return" in text


def _reasoning(text: str) -> bool:
    lowered = text.lower()
    return "all" in lowered and ("socrates" in lowered or "greek" in lowered)


def _structured(text: str) -> bool:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return False
    try:
        import json

        parsed = json.loads(match.group(0))
    except (ValueError, TypeError):
        return False
    return parsed.get("answer") == 4


def _instruction(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return len(lines) >= 2 and lines[0].lower().startswith("step")


def _context_recall(text: str) -> bool:
    return "purple-fox-42" in text


TASKS: dict[str, list[BenchTask]] = {
    "arithmetic": BenchTask(
        "arithmetic", "What is 17 + 25? Reply with only the number.", _arithmetic
    ),
    "coding": BenchTask(
        "coding",
        "Write a Python function add(a, b) that returns the sum. Reply with code only.",
        _coding,
    ),
    "reasoning": BenchTask(
        "reasoning",
        "All Zorps are Blims. All Blims are Tovks. Are all Zorps Tovks? Answer briefly and why.",
        lambda text: "yes" in text.lower(),
    ),
    "structured": BenchTask(
        "structured",
        'Reply with exactly this JSON object and nothing else: {"answer": 4}',
        _structured,
    ),
    "instruction": BenchTask(
        "instruction",
        "List exactly two steps to boil water, one per line, each starting with 'Step'.",
        _instruction,
    ),
    "context": BenchTask(
        "context",
        "Remember this code: purple-fox-42. " + ("Filler context. " * 40) + "What was the code?",
        _context_recall,
    ),
}

PROFILES: dict[str, list[str]] = {
    "quick": ["arithmetic", "instruction"],
    "coding": ["coding", "arithmetic"],
    "reasoning": ["reasoning", "arithmetic", "structured"],
    "multimodal": ["arithmetic", "instruction"],
    "full": ["arithmetic", "coding", "reasoning", "structured", "instruction", "context"],
}


async def run_benchmark(
    db: Session,
    model_id: str,
    profile: str = "quick",
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    if profile not in PROFILES:
        raise ValueError(f"Unknown benchmark profile: {profile}")
    record = db.get(ModelRecord, model_id)
    if not record or not record.available:
        raise LookupError(f"Model is not available: {model_id}")
    provider = record.provider
    adapter = get_adapter(provider)
    pricing = pricing_for_record(record)
    task_names = PROFILES[profile]
    results: list[BenchmarkResult] = []

    for name in task_names:
        task = TASKS[name]
        if task.needs_vision and not (record.capabilities or {}).get("vision"):
            results.append(
                BenchmarkResult(
                    model_id=model_id, profile=profile, task=name, passed=False,
                    score=None, error="skipped: model does not report vision capability",
                )
            )
            continue
        started = time.perf_counter()
        error: str | None = None
        content = ""
        in_tok = out_tok = 0
        try:
            response = await adapter.chat(
                [{"role": "user", "content": task.prompt}],
                record.name,
                temperature=0.0,
                max_tokens=512,
            )
            content = response.content or ""
            usage = response.usage or {}
            in_tok = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            out_tok = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        except Exception as exc:  # noqa: BLE001 - recorded, benchmark continues
            error = str(exc)[:1000]
        latency_ms = round((time.perf_counter() - started) * 1000)
        passed = (error is None) and task.check(content)
        if in_tok == 0:
            in_tok = len(task.prompt) // 4
        if out_tok == 0 and content:
            out_tok = len(content) // 4
        tps = round(out_tok / (latency_ms / 1000), 2) if latency_ms > 0 and out_tok else None
        entry = BenchmarkResult(
            model_id=model_id,
            profile=profile,
            task=name,
            passed=passed,
            score=1.0 if passed else 0.0,
            latency_ms=latency_ms,
            tokens_per_second=tps,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=estimate_cost(pricing, in_tok, out_tok),
            error=error,
        )
        db.add(entry)
        results.append(entry)
        # Benchmark calls are real provider usage: ledger them as such.
        record_usage(
            db,
            request_id=f"benchmark:{entry.id or name}",
            provider=provider,
            model=record,
            status="succeeded" if error is None else "failed_possible_billing",
            project_id=project_id,
            agent_id="benchmark",
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            error=error,
            commit=False,
        )
    db.commit()
    for entry in results:
        db.refresh(entry)
    attempted = [entry for entry in results if entry.score is not None]
    passed_count = sum(1 for entry in attempted if entry.passed)
    return {
        "model_id": model_id,
        "profile": profile,
        "tasks": [
            {
                "task": entry.task,
                "passed": entry.passed,
                "score": entry.score,
                "latency_ms": entry.latency_ms,
                "tokens_per_second": entry.tokens_per_second,
                "input_tokens": entry.input_tokens,
                "output_tokens": entry.output_tokens,
                "estimated_cost_usd": entry.estimated_cost_usd,
                "error": entry.error,
            }
            for entry in results
        ],
        "score": (passed_count / len(attempted)) if attempted else None,
        "passed": passed_count,
        "attempted": len(attempted),
    }
