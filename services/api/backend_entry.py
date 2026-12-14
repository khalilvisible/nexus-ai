from __future__ import annotations

import logging
import os
import sys
import threading
import time

import psutil
import uvicorn

from app.main import app


def watch_parent() -> None:
    parent = int(os.environ.get("NEXUS_PARENT_PID") or os.getppid())
    while True:
        time.sleep(3)
        try:
            if not psutil.pid_exists(parent):
                os._exit(0)
        except Exception:
            return


def configure_logging() -> None:
    """Log to stderr and, when Electron provides a path, to a persistent file.

    A windowed PyInstaller build has no usable stdout/stderr on Windows, so the
    file handler keeps startup errors available for the diagnostics panel.
    """
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    log_path = os.environ.get("NEXUS_BACKEND_LOG")
    if log_path:
        try:
            os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
            handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
        except OSError:
            pass
    requested_level = os.environ.get("NEXUS_LOG_LEVEL", "info").upper()
    level = getattr(logging, requested_level, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def main() -> None:
    configure_logging()
    port = int(os.environ.get("NEXUS_PORT", "8765"))
    threading.Thread(target=watch_parent, daemon=True).start()
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=port,
        log_level=os.environ.get("NEXUS_LOG_LEVEL", "info").lower(),
        log_config=None,
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    main()
