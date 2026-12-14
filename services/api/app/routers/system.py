from __future__ import annotations

import asyncio
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil
from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..models import (
    AgentRun,
    AppSetting,
    AuditEvent,
    MemoryEntry,
    ModelRecord,
    Project,
    ProviderConfig,
    RunEvent,
    Workflow,
)
from ..models import Session as ChatSession
from ..schemas import SettingsOut
from ..services.node_runtime import resolve_node
from ..services.permissions import load_permissions, save_permissions

router = APIRouter(prefix="/api", tags=["system"])

DEFAULT_APPEARANCE = {
    "theme": "dark",
    "accent": "emerald",
    "density": "comfortable",
    "reduce_motion": False,
}
DEFAULT_ROUTER = {
    "prefer_local": True,
    "allow_cloud_fallback": True,
    "max_cost_usd": None,
    "auto_route": True,
}


def _setting(db: Session, key: str, default: dict[str, Any]) -> dict[str, Any]:
    stored = db.get(AppSetting, key)
    return {**default, **(stored.value if stored else {})}


_TOOL_VERSIONS: dict[str, str | None] = {}
_TOOL_VERSIONS_AT = 0.0
_TOOL_VERSIONS_TTL = 300.0


def _python_version() -> str | None:
    """Probe Python interpreters in platform order.

    ``python3`` does not exist on a stock Windows install, and bare
    ``python`` is often the Microsoft Store stub (exits non-zero), so a
    single hard-coded name reports a false "not installed" (or a bogus
    "installed") there. Try each candidate and keep the first that
    actually answers ``--version`` with exit code 0.
    """
    if sys.platform == "win32":
        candidates = [["python"], ["py", "-3"], ["python3"]]
    else:
        candidates = [["python3"], ["python"]]
    for prefix in candidates:
        if not shutil.which(prefix[0]):
            continue
        try:
            output = subprocess.check_output(
                [*prefix, "--version"],
                stderr=subprocess.STDOUT,
                text=True,
                timeout=5,
                shell=False,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if output:
            return output.splitlines()[0][:200]
    return None


def _npm_command(node_binary: str | None) -> list[str]:
    """Build an invocable npm version command.

    On Windows `npm` is a .cmd shim, which CreateProcess cannot run
    directly (subprocess raises WinError 2/193 and detection used to
    degrade to a bare "installed"). Prefer running npm's CLI entry
    point through Node itself; fall back to ``cmd /c <shim>``.
    """
    if node_binary:
        cli = Path(node_binary).resolve().parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if cli.is_file():
            return [node_binary, str(cli), "--version"]
    if sys.platform == "win32":
        shim = shutil.which("npm.cmd") or shutil.which("npm")
        if shim:
            return ["cmd", "/c", shim, "--version"]
    return ["npm", "--version"]


def _tool_versions() -> dict[str, str | None]:
    global _TOOL_VERSIONS, _TOOL_VERSIONS_AT
    if _TOOL_VERSIONS and time.monotonic() - _TOOL_VERSIONS_AT < _TOOL_VERSIONS_TTL:
        return dict(_TOOL_VERSIONS)
    node_binary = resolve_node()
    tools = {
        "git": ["git", "--version"],
        "node": [node_binary, "--version"] if node_binary else ["node", "--version"],
        "npm": _npm_command(node_binary),
        "ollama": ["ollama", "--version"],
        "docker": ["docker", "--version"],
        "godot": ["godot", "--version"],
        "dotnet": ["dotnet", "--version"],
    }
    result = {}
    for name, command in tools.items():
        if not shutil.which(command[0]):
            result[name] = None
            continue
        try:
            output = subprocess.check_output(
                command,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=5,
                shell=False,
            ).strip()
            result[name] = output.splitlines()[0][:200]
        except (OSError, subprocess.SubprocessError):
            result[name] = "installed"
    result["python"] = _python_version()
    _TOOL_VERSIONS = dict(result)
    _TOOL_VERSIONS_AT = time.monotonic()
    return result


def _gpu_info() -> dict[str, Any]:
    pynvml = None
    try:
        import pynvml  # type: ignore

        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
        return {
            "available": True,
            "name": pynvml.nvmlDeviceGetName(handle),
            "vram_total_mb": round(memory.total / 1024 / 1024),
            "vram_used_mb": round(memory.used / 1024 / 1024),
            "utilization_percent": pynvml.nvmlDeviceGetUtilizationRates(handle).gpu,
        }
    except Exception:
        return {"available": False, "name": None, "vram_total_mb": None, "vram_used_mb": None}
    finally:
        if pynvml is not None:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass


@router.get("/system")
async def system_info():
    memory = psutil.virtual_memory()
    disk = shutil.disk_usage("/")
    return {
        "os": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu": {"cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count()},
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "memory": {
            "total_gb": round(memory.total / 1024**3, 1),
            "available_gb": round(memory.available / 1024**3, 1),
            "percent": memory.percent,
        },
        "disk": {
            "total_gb": round(disk.total / 1024**3, 1),
            "free_gb": round(disk.free / 1024**3, 1),
            "percent": round((disk.total - disk.free) / disk.total * 100, 1),
        },
        "gpu": _gpu_info(),
        # _tool_versions shells out to up to 8 binaries (5s timeout each,
        # cold cache): run it off the event loop so a slow/missing tool
        # can never stall every other request.
        "tools": await asyncio.to_thread(_tool_versions),
    }


@router.get("/dashboard")
async def dashboard():
    with SessionLocal() as db:
        projects = list(db.scalars(select(Project).order_by(Project.updated_at.desc()).limit(5)))
        sessions = list(
            db.scalars(select(ChatSession).order_by(ChatSession.updated_at.desc()).limit(8))
        )
        active_runs = list(
            db.scalars(
                select(AgentRun)
                .where(AgentRun.status.in_(["queued", "running", "waiting_approval"]))
                .order_by(AgentRun.created_at.desc())
                .limit(50)
            )
        )
        recent_events = list(
            db.scalars(select(RunEvent).order_by(RunEvent.created_at.desc()).limit(20))
        )
        models = list(
            db.scalars(
                select(ModelRecord)
                .where(ModelRecord.available.is_(True))
                .order_by(ModelRecord.last_seen_at.desc())
                .limit(12)
            )
        )
        provider_count = db.scalar(select(func.count(ProviderConfig.id))) or 0
        workflow_count = db.scalar(select(func.count(Workflow.id))) or 0
        memory_count = db.scalar(select(func.count(MemoryEntry.id))) or 0
        return {
            "projects": [
                {
                    "id": project.id,
                    "name": project.name,
                    "path": project.path,
                    "updated_at": project.updated_at.isoformat(),
                }
                for project in projects
            ],
            "sessions": [
                {
                    "id": session.id,
                    "title": session.title,
                    "status": session.status,
                    "mode": session.mode,
                    "updated_at": session.updated_at.isoformat(),
                }
                for session in sessions
            ],
            "active_runs": [
                {
                    "id": run.id,
                    "goal": run.goal,
                    "status": run.status,
                    "agent_id": run.agent_id,
                    "model_id": run.model_id,
                    "progress": run.progress,
                    "current_task": run.current_task,
                    "created_at": run.created_at.isoformat(),
                }
                for run in active_runs
            ],
            "recent_activity": [
                {
                    "id": event.id,
                    "run_id": event.run_id,
                    "type": event.type,
                    "payload": event.payload,
                    "created_at": event.created_at.isoformat(),
                }
                for event in recent_events
            ],
            "models": [
                {
                    "id": model.id,
                    "display_name": model.display_name,
                    "provider_id": model.provider_id,
                    "capabilities": model.capabilities,
                }
                for model in models
            ],
            "counts": {
                "projects": db.scalar(select(func.count(Project.id))) or 0,
                "sessions": db.scalar(select(func.count(ChatSession.id))) or 0,
                "models": db.scalar(
                    select(func.count(ModelRecord.id)).where(ModelRecord.available.is_(True))
                )
                or 0,
                "providers": provider_count,
                "workflows": workflow_count,
                "memories": memory_count,
                "agents": len(active_runs),
            },
            "resources": {
                "cpu_percent": psutil.cpu_percent(interval=None),
                "memory_percent": psutil.virtual_memory().percent,
                "gpu": _gpu_info(),
            },
        }


@router.get("/settings", response_model=SettingsOut)
async def get_settings():
    with SessionLocal() as db:
        return SettingsOut(
            permissions=load_permissions(db),
            appearance=_setting(db, "appearance", DEFAULT_APPEARANCE),
            router=_setting(db, "router", DEFAULT_ROUTER),
            data_dir=str(settings.data_dir),
            version=settings.version,
        )


@router.put("/settings", response_model=SettingsOut)
async def update_settings(payload: dict[str, Any]):
    with SessionLocal() as db:
        if "permissions" in payload:
            save_permissions(db, payload["permissions"])
        for key in ("appearance", "router"):
            if key in payload:
                stored = db.get(AppSetting, key)
                value = {
                    **_setting(
                        db, key, DEFAULT_APPEARANCE if key == "appearance" else DEFAULT_ROUTER
                    ),
                    **payload[key],
                }
                if stored:
                    stored.value = value
                else:
                    db.add(AppSetting(key=key, value=value))
        db.commit()
        return SettingsOut(
            permissions=load_permissions(db),
            appearance=_setting(db, "appearance", DEFAULT_APPEARANCE),
            router=_setting(db, "router", DEFAULT_ROUTER),
            data_dir=str(settings.data_dir),
            version=settings.version,
        )


@router.get("/audit")
async def audit_logs(limit: int = Query(default=100, ge=1, le=500)):
    with SessionLocal() as db:
        events = list(
            db.scalars(
                select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)
            )
        )
        return [
            {
                "id": event.id,
                "action": event.action,
                "actor": event.actor,
                "resource": event.resource,
                "details": event.details,
                "created_at": event.created_at.isoformat(),
            }
            for event in events
        ]


@router.get("/activity")
async def activity(limit: int = Query(default=50, ge=1, le=200)):
    with SessionLocal() as db:
        events = list(
            db.scalars(select(RunEvent).order_by(RunEvent.created_at.desc()).limit(limit))
        )
        return [
            {
                "id": event.id,
                "run_id": event.run_id,
                "type": event.type,
                "payload": event.payload,
                "created_at": event.created_at.isoformat(),
            }
            for event in events
        ]
