from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import settings

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_SCREENSHOTS = 50
CAPTURE_TIMEOUT_SECONDS = 30


class ScreenshotError(RuntimeError):
    pass


def screenshots_dir() -> Path:
    path = settings.screenshots_dir
    path.mkdir(parents=True, exist_ok=True)
    return path


def _png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 24 and data.startswith(PNG_SIGNATURE):
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return None


def _prune(directory: Path) -> None:
    try:
        files = sorted(
            directory.glob("*.png"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for stale in files[MAX_SCREENSHOTS:]:
        try:
            stale.unlink()
        except OSError:
            continue


def _windows_command(path: Path) -> list[str]:
    escaped = str(path).replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "Add-Type -AssemblyName System.Drawing\n"
        "$bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen\n"
        "$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height\n"
        "$graphics = [System.Drawing.Graphics]::FromImage($bitmap)\n"
        "$graphics.CopyFromScreen($bounds.Left, $bounds.Top, 0, 0, $bounds.Size)\n"
        f"$bitmap.Save('{escaped}', [System.Drawing.Imaging.ImageFormat]::Png)\n"
        "$graphics.Dispose()\n"
        "$bitmap.Dispose()\n"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
        encoded,
    ]


def _linux_command(path: Path) -> list[str]:
    if shutil.which("grim"):
        return ["grim", str(path)]
    if shutil.which("gnome-screenshot"):
        return ["gnome-screenshot", "-f", str(path)]
    if shutil.which("scrot"):
        return ["scrot", "-o", str(path)]
    if shutil.which("import"):
        return ["import", "-window", "root", str(path)]
    raise ScreenshotError(
        "No screenshot tool is available. Install grim (Wayland) or scrot (X11) "
        "and make sure a graphical session is running."
    )


def _capture_kind() -> str:
    """Host capture backend. Isolated so tests can patch this function
    instead of mutating ``os.name`` (which breaks ``pathlib`` on
    Python 3.11/Windows at runtime)."""
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def capture_screen() -> dict[str, Any]:
    """Capture the full desktop to a PNG file inside the NEXUS data directory."""
    directory = screenshots_dir()
    captured_at = datetime.now(UTC)
    path = directory / f"nexus-{captured_at:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}.png"

    kind = _capture_kind()
    if kind == "windows":
        command = _windows_command(path)
    elif kind == "darwin":
        command = ["screencapture", "-x", str(path)]
    else:
        command = _linux_command(path)

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=CAPTURE_TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ScreenshotError(f"Screenshot tool is not installed: {exc.filename}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScreenshotError(
            f"Screenshot command timed out after {CAPTURE_TIMEOUT_SECONDS} seconds"
        ) from exc

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:500]
        raise ScreenshotError(f"Screenshot command failed: {detail or 'unknown error'}")
    if not path.exists() or path.stat().st_size < 100:
        raise ScreenshotError("Screenshot command did not produce an image")
    data = path.read_bytes()
    dimensions = _png_dimensions(data)
    if not dimensions:
        path.unlink(missing_ok=True)
        raise ScreenshotError("Screenshot tool did not produce a valid PNG image")

    _prune(directory)
    width, height = dimensions
    return {
        "path": str(path),
        "bytes": len(data),
        "width": width,
        "height": height,
        "captured_at": captured_at.isoformat(),
    }
