from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ModelRecord, ProviderConfig
from .providers import get_adapter
from .screenshots import screenshots_dir

MAX_IMAGE_BYTES = 8 * 1024 * 1024


class VisionError(RuntimeError):
    pass


def build_vision_message(question: str, image_bytes: bytes) -> dict[str, Any]:
    return {
        "role": "user",
        "content": question,
        "images": [base64.b64encode(image_bytes).decode("ascii")],
    }


def find_vision_model(db: Session, preferred_id: str | None = None) -> ModelRecord:
    records = list(
        db.scalars(
            select(ModelRecord).where(ModelRecord.available.is_(True))
        )
    )
    if preferred_id:
        record = next((item for item in records if item.id == preferred_id), None)
        if not record:
            raise VisionError(f"Model not found or unavailable: {preferred_id}")
        if not (record.capabilities or {}).get("vision"):
            raise VisionError(f"Model {record.id} does not support vision input")
        return record

    vision = [item for item in records if (item.capabilities or {}).get("vision")]
    if not vision:
        raise VisionError(
            "No vision-capable model is available. Install a vision model such as "
            "llava in Ollama, discover models, then retry."
        )

    def sort_key(record: ModelRecord) -> tuple[int, float]:
        provider = db.get(ProviderConfig, record.provider_id)
        timestamp = record.last_seen_at.timestamp() if record.last_seen_at else 0.0
        return (0 if provider and provider.is_local else 1, -timestamp)

    vision.sort(key=sort_key)
    return vision[0]


def resolve_screenshot_path(raw_path: str) -> Path:
    if not raw_path:
        raise VisionError("A screenshot path is required")
    try:
        path = Path(raw_path).expanduser().resolve()
        path.relative_to(screenshots_dir().resolve())
    except (OSError, ValueError) as exc:
        raise VisionError(
            "Screenshot analysis only accepts files inside the NEXUS screenshots directory"
        ) from exc
    if not path.is_file():
        raise VisionError(f"Screenshot not found: {raw_path}")
    return path


async def analyze_image(
    db: Session,
    raw_path: str,
    question: str,
    *,
    model_id: str | None = None,
) -> dict[str, Any]:
    prompt = question.strip()
    if not prompt:
        raise VisionError("A question about the screenshot is required")
    path = resolve_screenshot_path(raw_path)
    size = path.stat().st_size
    if size > MAX_IMAGE_BYTES:
        raise VisionError(
            f"Screenshot is too large for vision analysis ({size} bytes, "
            f"limit {MAX_IMAGE_BYTES})"
        )
    record = find_vision_model(db, model_id)
    provider = db.get(ProviderConfig, record.provider_id)
    if not provider:
        raise VisionError(f"Provider not found for model {record.id}")
    adapter = get_adapter(provider)
    result = await adapter.chat(
        [build_vision_message(prompt, path.read_bytes())],
        record.name,
        temperature=0.1,
        max_tokens=1024,
    )
    analysis = (result.content or "").strip()
    return {
        "analysis": analysis or "The vision model returned no text.",
        "model": record.id,
        "path": str(path),
        "bytes": size,
        "usage": result.usage,
    }
