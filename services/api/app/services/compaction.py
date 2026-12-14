from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Message
from ..models import Session as ChatSession
from .providers.base import ProviderAdapter

SUMMARY_SYSTEM_PROMPT = (
    "Summarize this development conversation. Preserve decisions, file names, "
    "errors, test results, and next steps. Be concise."
)
MAX_TRANSCRIPT_CHARS = 60_000
TRIM_MARKER = "[Older context was removed to stay within the model's context budget.]"


def _transcript_line(message: Message) -> str:
    text = f"{message.role}: {message.content}".rstrip()
    calls = [call for call in message.tool_calls or [] if isinstance(call, dict)]
    if calls:
        names = ", ".join(str(call.get("name", "tool")) for call in calls)
        text += f"\n[tool calls: {names}]"
    return text


def estimate_message_tokens(message: Message) -> int:
    characters = len(message.content or "")
    for call in message.tool_calls or []:
        arguments = call.get("arguments") if isinstance(call, dict) else None
        characters += len(str(arguments or ""))
    return max(1, characters // 4)


def estimate_history_tokens(messages: list[Message]) -> int:
    return sum(estimate_message_tokens(message) for message in messages)


def estimate_payload_tokens(messages: list[dict[str, Any]]) -> int:
    characters = 0
    for message in messages:
        characters += len(str(message.get("content", "") or ""))
        for call in message.get("tool_calls") or []:
            arguments = call.get("arguments") if isinstance(call, dict) else None
            characters += len(str(arguments or ""))
    return max(1, characters // 4)


def history_token_budget(model_record: Any = None) -> int:
    budget = settings.context_token_budget
    context_length = getattr(model_record, "context_length", None)
    if context_length:
        budget = min(budget, int(context_length * 0.8))
    reserve = min(settings.compaction_reserve_tokens, budget // 4)
    return max(512, budget - reserve)


def compaction_cut(messages: list[Message], keep: int) -> int | None:
    if len(messages) <= keep:
        return None
    cut = len(messages) - keep
    while cut < len(messages) and messages[cut].role == "tool":
        cut += 1
    while cut < len(messages) and messages[cut].tool_calls:
        group_end = cut + 1
        while group_end < len(messages) and messages[group_end].role == "tool":
            group_end += 1
        cut = group_end
    return cut if 0 < cut < len(messages) else None


def _is_trim_marker(message: dict[str, Any]) -> bool:
    return message.get("role") == "user" and str(message.get("content", "")) == TRIM_MARKER


def _history_groups(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    index = len(messages) - 1
    while index >= 0:
        if messages[index].get("role") == "tool":
            start = index
            while start > 0 and messages[start - 1].get("role") == "tool":
                start -= 1
            if start > 0 and messages[start - 1].get("tool_calls"):
                start -= 1
            groups.append(messages[start : index + 1])
            index = start - 1
        else:
            groups.append([messages[index]])
            index -= 1
    return groups


def trim_history(
    messages: list[dict[str, Any]], max_tokens: int
) -> list[dict[str, Any]]:
    if not messages:
        return []
    if estimate_payload_tokens(messages) <= max_tokens:
        return list(messages)

    kept_groups: list[list[dict[str, Any]]] = []
    tokens = 0
    for group in _history_groups(messages):
        cost = estimate_payload_tokens(group)
        if kept_groups and tokens + cost > max_tokens:
            break
        kept_groups.append(group)
        tokens += cost
        if tokens >= max_tokens:
            break

    kept = [message for group in reversed(kept_groups) for message in group]
    while kept and _is_trim_marker(kept[0]):
        kept.pop(0)
    return [{"role": "user", "content": TRIM_MARKER}, *kept]


def session_messages(db: Session, session_id: str) -> list[Message]:
    return list(
        db.scalars(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        )
    )


async def compact_session(
    db: Session,
    session: ChatSession,
    adapter: ProviderAdapter,
    model_name: str,
    *,
    keep: int | None = None,
) -> dict[str, Any] | None:
    keep = settings.compaction_keep_messages if keep is None else keep
    messages = session_messages(db, session.id)
    cut = compaction_cut(messages, keep)
    if cut is None:
        return None

    older = messages[:cut]
    transcript = "\n".join(
        _transcript_line(message)
        for message in older
        if message.content or message.tool_calls
    )
    if not transcript.strip():
        return None
    if session.summary:
        transcript = f"Existing summary:\n{session.summary}\n\nNew messages:\n{transcript}"

    response = await adapter.chat(
        [
            {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
            {"role": "user", "content": transcript[:MAX_TRANSCRIPT_CHARS]},
        ],
        model_name,
        temperature=0.1,
        max_tokens=1200,
    )
    summary = (response.content or "").strip()
    if not summary:
        return None

    session.summary = summary
    for message in older:
        db.delete(message)
    db.commit()
    return {
        "summary": summary,
        "removed_messages": len(older),
        "removed_tokens": estimate_history_tokens(older),
    }


async def maybe_compact_session(
    db: Session,
    session: ChatSession | None,
    adapter: ProviderAdapter,
    model_record: Any = None,
) -> dict[str, Any] | None:
    if session is None:
        return None
    messages = session_messages(db, session.id)
    estimated = estimate_history_tokens(messages)
    budget = history_token_budget(model_record)
    if estimated <= budget:
        return None
    result = await compact_session(db, session, adapter, model_record.name)
    if result:
        result["estimated_tokens"] = estimated
        result["budget_tokens"] = budget
    return result
