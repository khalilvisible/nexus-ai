from __future__ import annotations

import shutil
import sys
from pathlib import Path

from ..config import settings

_NODE_NAME = "node.exe" if sys.platform == "win32" else "node"


def _bundled_candidates() -> list[Path]:
    candidates: list[Path] = []
    exe_dir = Path(sys.executable).resolve().parent
    # Packaged layout: Electron copies the runtime to resources/node/,
    # PyInstaller freezes the backend next to it (see electron-builder config).
    candidates.append(exe_dir / "node" / _NODE_NAME)
    candidates.append(exe_dir / _NODE_NAME)
    # Frozen backend: resources are unpacked under sys._MEIPASS.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "node" / _NODE_NAME)
        candidates.append(Path(meipass) / _NODE_NAME)
    # Development checkout: scripts/fetch-node-runtime.* drops the binary in
    # services/api/node-runtime/ (gitignored, fetched at packaging time).
    repo_runtime = Path(__file__).resolve().parents[2] / "node-runtime" / _NODE_NAME
    candidates.append(repo_runtime)
    return candidates


def resolve_node() -> str | None:
    """Return the Node.js binary to use for PTC batch execution, or None.

    Precedence: explicit ``NEXUS_NODE_PATH`` setting, bundled runtime shipped
    with the packaged app, then ``node`` on the system PATH.
    """
    if settings.node_path:
        configured = Path(settings.node_path).expanduser()
        if configured.is_file():
            return str(configured)
    for candidate in _bundled_candidates():
        if candidate.is_file():
            return str(candidate)
    return shutil.which("node")


def node_available() -> bool:
    return resolve_node() is not None
