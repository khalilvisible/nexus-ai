"""Multi-model collaboration (§10/§11): Model Council + sequential pipeline.

Council: several models answer independently (parallel, bounded), then a
judge model synthesizes. Majority agreement is *evidence*, not truth:
the synthesis must separate consensus from disagreements and the judge
is told to weigh correctness/completeness over popularity. If the judge
fails or returns unparseable output, the result honestly says synthesis
is unavailable instead of fabricating agreement.

Budgets: when a ``budget_usd`` cap is given and pricing is known for the
participating models, an over-budget council is refused *before* any
call is transmitted.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from sqlalchemy.orm import Session

from ..models import ModelRecord
from .gateway import chat_via_gateway
from .pricing import estimate_cost, pricing_for_record
from .router import TaskSpec

MAX_COUNCIL_MODELS = 8


class CouncilBudgetError(RuntimeError):
    pass


def _estimate_council_cost(db: Session, model_ids: list[str], question: str) -> tuple[float, bool]:
    """(estimated total, all-pricing-known). Unknown pricing makes the
    estimate a floor, flagged by the boolean, never a promise."""
    tokens = max(1, len(question) // 4)
    total = 0.0
    all_known = True
    for model_id in model_ids:
        record = db.get(ModelRecord, model_id)
        if not record:
            all_known = False
            continue
        cost = estimate_cost(pricing_for_record(record), tokens, 1024)
        if cost is None:
            all_known = False
        else:
            total += cost
    return round(total, 8), all_known


async def _ask_one(db_factory, model_id: str, question: str, timeout: float) -> dict[str, Any]:
    started = time.perf_counter()
    db = db_factory()
    try:
        outcome = await asyncio.wait_for(
            chat_via_gateway(
                db,
                messages=[{"role": "user", "content": question}],
                model_id=model_id,
                task=TaskSpec(),
                temperature=0.3,
                max_tokens=2048,
                agent_id="council",
            ),
            timeout=timeout,
        )
        content = outcome.result.content or ""
        return {
            "model_id": model_id,
            "ok": True,
            "content": content,
            "error": None,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "attempts": outcome.attempts,
            "request_id": outcome.request_id,
        }
    except Exception as exc:  # noqa: BLE001 - per-model isolation is the point
        return {
            "model_id": model_id,
            "ok": False,
            "content": "",
            "error": str(exc)[:500],
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "attempts": 0,
            "request_id": None,
        }
    finally:
        db.close()


def _parse_judge_json(text: str) -> dict[str, Any] | None:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def run_council(
    db: Session,
    *,
    question: str,
    model_ids: list[str],
    judge_model_id: str | None = None,
    max_models: int = 5,
    budget_usd: float | None = None,
    per_model_timeout: float = 120.0,
    project_id: str | None = None,
) -> dict[str, Any]:
    from ..database import SessionLocal

    unique_ids = list(dict.fromkeys(model_ids))
    cap = max(1, min(int(max_models or 5), MAX_COUNCIL_MODELS))
    if len(unique_ids) > cap:
        raise ValueError(f"Council is limited to {cap} model(s) (got {len(unique_ids)})")
    if not unique_ids:
        raise ValueError("At least one model is required")
    for model_id in unique_ids:
        if not db.get(ModelRecord, model_id):
            raise LookupError(f"Model is not available: {model_id}")

    estimated_cost, all_known = _estimate_council_cost(db, unique_ids, question)
    if budget_usd is not None and all_known and estimated_cost > budget_usd:
        raise CouncilBudgetError(
            f"Estimated council cost ${estimated_cost:.4f} exceeds budget ${budget_usd:.4f}; "
            "no model was called"
        )

    answers = await asyncio.gather(
        *(_ask_one(SessionLocal, model_id, question, per_model_timeout) for model_id in unique_ids)
    )
    successful = [answer for answer in answers if answer["ok"] and answer["content"]]

    synthesis: dict[str, Any] = {
        "final": None,
        "consensus": [],
        "disagreements": [],
        "limitations": [],
        "judge_model_id": None,
        "unavailable_reason": None,
    }
    judge_id = judge_model_id or (successful[0]["model_id"] if successful else None)
    if successful and judge_id:
        transcript = "\n\n".join(
            f"--- Answer from {answer['model_id']} ---\n{answer['content']}" for answer in successful
        )
        judge_prompt = (
            "You are an evaluator. Multiple models answered the same question. "
            "Judge by factual consistency, technical correctness, completeness and "
            "evidence -- NOT by majority vote. Return ONLY a JSON object with keys: "
            '"final" (the synthesized best answer), "consensus" (points all/most agree on), '
            '"disagreements" (conflicting points, stating which side is better supported), '
            '"limitations" (gaps or uncertainties in the answers).\n\n'
            f"Question: {question}\n\n{transcript}"
        )
        try:
            judged = await asyncio.wait_for(
                chat_via_gateway(
                    db,
                    messages=[{"role": "user", "content": judge_prompt}],
                    model_id=judge_id,
                    task=TaskSpec(),
                    temperature=0.1,
                    max_tokens=2048,
                    project_id=project_id,
                    agent_id="council-judge",
                ),
                timeout=per_model_timeout,
            )
            parsed = _parse_judge_json(judged.result.content or "")
            if parsed and parsed.get("final"):
                synthesis = {
                    "final": str(parsed.get("final")),
                    "consensus": [str(item) for item in parsed.get("consensus") or []],
                    "disagreements": [str(item) for item in parsed.get("disagreements") or []],
                    "limitations": [str(item) for item in parsed.get("limitations") or []],
                    "judge_model_id": judge_id,
                    "unavailable_reason": None,
                }
            else:
                synthesis["unavailable_reason"] = "judge returned no parseable synthesis"
        except Exception as exc:  # noqa: BLE001 - degrade honestly, keep answers
            synthesis["unavailable_reason"] = f"judge synthesis failed: {str(exc)[:300]}"
    elif not successful:
        synthesis["unavailable_reason"] = "no model produced an answer"

    return {
        "question": question,
        "answers": answers,
        "synthesis": synthesis,
        "models_used": [answer["model_id"] for answer in successful],
        "models_failed": [answer["model_id"] for answer in answers if not answer["ok"]],
        "estimated_cost_usd": estimated_cost,
        "pricing_all_known": all_known,
        "budget_usd": budget_usd,
    }


async def run_pipeline(
    db: Session,
    *,
    steps: list[dict[str, Any]],
    input_text: str,
    project_id: str | None = None,
    per_step_timeout: float = 180.0,
) -> dict[str, Any]:
    """Sequential pipeline (§10): each step's output feeds the next step.

    Steps: ``[{role, instruction, model_id? | profile?}]``. Sequential
    steps never edit files themselves (plain chat), so there is no risk
    of concurrent modification; file-changing work stays with agents.
    """
    if not steps:
        raise ValueError("At least one pipeline step is required")
    current = input_text
    artifacts: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        role = str(step.get("role") or f"step-{index + 1}")
        instruction = str(step.get("instruction") or "Continue the task.")
        prompt = f"{instruction}\n\n--- Input ---\n{current}"
        started = time.perf_counter()
        outcome = await asyncio.wait_for(
            chat_via_gateway(
                db,
                messages=[{"role": "user", "content": prompt}],
                model_id=step.get("model_id"),
                profile=str(step.get("profile") or "auto"),
                task=TaskSpec(need_tools=False),
                temperature=0.2,
                max_tokens=4096,
                project_id=project_id,
                agent_id=f"pipeline:{role}",
            ),
            timeout=per_step_timeout,
        )
        current = outcome.result.content or ""
        artifacts.append(
            {
                "role": role,
                "model_id": outcome.model.id,
                "content": current,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "request_id": outcome.request_id,
            }
        )
    return {"artifacts": artifacts, "final": current}
