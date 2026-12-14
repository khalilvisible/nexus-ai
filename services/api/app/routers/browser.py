"""Browser Automation routes (Milestone 0.3.0, pillar B)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..services.audit import record_audit
from ..services.browser import (
    BrowserError,
    BrowserUnavailable,
    browser_runner_path,
    detect_browser_runtime,
    fetch_page,
    run_browser_steps,
)
from ..services.node_runtime import resolve_node

router = APIRouter(prefix="/api/browser", tags=["browser"])


class FetchRequest(BaseModel):
    url: str
    allow_local: bool = False


class RunRequest(BaseModel):
    steps: list[dict[str, Any]]
    allow_local: bool = False
    timeout_seconds: float = 180.0
    stop_on_error: bool = True


def _playwright_core_present() -> bool:
    # Dev layout: apps/desktop/node_modules/playwright-core. Frozen layouts
    # simply report False; NEXUS_PLAYWRIGHT_CORE overrides.
    import os

    override = os.environ.get("NEXUS_PLAYWRIGHT_CORE")
    if override and Path(override).exists():
        return True
    repo_root = Path(__file__).resolve().parents[4]
    return (
        repo_root / "apps" / "desktop" / "node_modules" / "playwright-core"
    ).exists() or (repo_root / "node_modules" / "playwright-core").exists()


@router.get("/capabilities")
async def capabilities():
    runtime = detect_browser_runtime()
    return {
        "fetch": True,
        "playwright_runner": browser_runner_path().is_file(),
        "playwright_core": _playwright_core_present() or runtime["playwright_core"]["available"],
        "node": resolve_node() is not None,
        "chromium_env": "NEXUS_CHROMIUM_PATH",
        "runtime": runtime,
    }


@router.post("/fetch")
async def fetch(payload: FetchRequest):
    try:
        return await fetch_page(payload.url, allow_local=payload.allow_local)
    except BrowserError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/run")
async def run(payload: RunRequest, db: Session = Depends(get_db)):
    try:
        result = await run_browser_steps(
            payload.steps,
            allow_local=payload.allow_local,
            timeout_seconds=payload.timeout_seconds,
            stop_on_error=payload.stop_on_error,
        )
    except BrowserUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except BrowserError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(db, "browser.run", actor="user", details={
        "steps": len(payload.steps),
        "ok": bool(result.get("ok")),
        "run_id": result.get("run_id"),
    })
    return result
