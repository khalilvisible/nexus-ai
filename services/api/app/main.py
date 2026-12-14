from __future__ import annotations

import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .database import SessionLocal, init_db
from .routers import (
    agents,
    browser,
    capabilities,
    chat,
    commands,
    computer_use,
    events,
    games,
    github,
    hub,
    mcp,
    memory,
    monitor,
    multi_agent,
    projects,
    providers,
    sessions,
    skills,
    system,
    terminal,
    workflows,
)
from .services.agent_definitions import seed_agents
from .services.discovery import ensure_provider_presets
from .services.mcp_manager import mcp_manager

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_dirs()
    if not settings.api_token:
        logger.warning(
            "NEXUS_API_TOKEN is not set: the API is unauthenticated "
            "(development mode). It must stay bound to loopback; never expose "
            "it on a network or bind 0.0.0.0 without a token."
        )
    init_db()
    with SessionLocal() as db:
        seed_agents(db)
        ensure_provider_presets(db)
    # 0.4.0: reconcile runs orphaned by a previous shutdown. They become
    # resumable `interrupted` runs; nothing is auto-repeated.
    from .services.multi_agent import multi_agent_manager
    from .services.workflow_engine import workflow_manager

    recovered_multi = multi_agent_manager.recover_interrupted()
    recovered_workflows = workflow_manager.recover_interrupted()
    if recovered_multi or recovered_workflows:
        logger.info(
            "Recovered interrupted runs after restart: multi_agent=%s workflows=%s",
            recovered_multi,
            recovered_workflows,
        )
    try:
        yield
    finally:
        await mcp_manager.close_all()


app = FastAPI(
    title="NEXUS AI",
    description="Local automation and agent service for NEXUS AI",
    version=settings.version,
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def require_local_token(request: Request, call_next):
    if settings.api_token and request.url.path.startswith("/api"):
        if request.url.path == "/api/health":
            return await call_next(request)
        cookie = request.cookies.get("nexus_session")
        header = request.headers.get("authorization", "")
        # Auth scheme is case-insensitive (RFC 9110) and either credential
        # may be the valid one: a stale cookie must not mask a valid
        # Bearer token (and vice versa).
        scheme_parts = header.split(None, 1)
        bearer = (
            scheme_parts[1].strip()
            if len(scheme_parts) == 2 and scheme_parts[0].lower() == "bearer"
            else ""
        )
        candidates = [value for value in (cookie, bearer) if value]
        if not any(
            hmac.compare_digest(value, settings.api_token) for value in candidates
        ):
            return JSONResponse({"detail": "NEXUS session required"}, status_code=401)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/api"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    logger.exception("Unhandled API error on %s", request.url.path)
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


def _resolve_static_file(static_dir: Path, full_path: str) -> Path:
    static_root = static_dir.resolve()
    requested = (static_root / full_path).resolve()
    if (
        full_path
        and requested != static_root
        and requested.is_relative_to(static_root)
        and requested.is_file()
    ):
        return requested
    return static_root / "index.html"


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.version,
        "data_dir": str(settings.data_dir),
    }


for router in (
    system.router,
    projects.router,
    sessions.router,
    providers.router,
    chat.router,
    agents.router,
    commands.router,
    skills.router,
    mcp.router,
    memory.router,
    workflows.router,
    events.router,
    games.router,
    terminal.router,
    github.router,
    browser.router,
    capabilities.router,
    computer_use.router,
    monitor.router,
    multi_agent.router,
    hub.router,
):
    app.include_router(router)


static_dir = settings.static_dir
if static_dir is None:
    candidate = Path(__file__).resolve().parents[3] / "apps" / "desktop" / "dist"
    if candidate.is_dir():
        static_dir = candidate
if static_dir and Path(static_dir).is_dir():
    assets = Path(static_dir) / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        lowered = full_path.lower()
        if lowered == "api" or lowered.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        return FileResponse(_resolve_static_file(Path(static_dir), full_path))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.getenv("NEXUS_HOST", "127.0.0.1"),
        port=int(os.getenv("NEXUS_PORT", "8765")),
    )
