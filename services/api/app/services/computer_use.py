"""Windows Computer Use (Milestone 0.4.0 Phase C).

Modular, permission-gated desktop automation:

* disabled unless the `allow_computer_use` permission is explicitly enabled;
* a persisted emergency stop halts every action until the user clears it;
* application launches are allowlist-only (persisted setting) and require an
  explicit `confirmed=true` (a synthetic confirmation — agents cannot
  self-confirm);
* window/UI inspection uses Windows UI Automation (element names, types,
  automation ids, rectangles) rather than screenshot-coordinate guessing;
* keyboard/mouse go through user32; text typing through SendKeys;
* every action is audited and time-boxed; mutating actions can request a
  post-action verification capture.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..models import AppSetting
from .audit import record_audit
from .permissions import load_permissions
from .processes import communicate_with_timeout

_EMERGENCY_STOP_KEY = "computer_use_emergency_stop"
_ALLOWED_APPS_KEY = "computer_use_allowed_apps"

_VK_KEYS = {
    "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10,
    "win": 0x5B, "meta": 0x5B,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
_MODIFIERS = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "meta": 0x5B}
_MOUSE_EVENTS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}


class ComputerUseError(RuntimeError):
    pass


class ComputerUseBlocked(ComputerUseError):
    """Permission, emergency-stop, allowlist, or confirmation gate denial (HTTP 403)."""


def _setting(db: Session, key: str, default: dict[str, Any]) -> dict[str, Any]:
    row = db.get(AppSetting, key)
    return dict(row.value) if row and isinstance(row.value, dict) else dict(default)


def _set_setting(db: Session, key: str, value: dict[str, Any]) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()


def emergency_stop_engaged(db: Session) -> bool:
    return bool(_setting(db, _EMERGENCY_STOP_KEY, {"engaged": False}).get("engaged"))


def set_emergency_stop(db: Session, engaged: bool) -> dict[str, Any]:
    _set_setting(db, _EMERGENCY_STOP_KEY, {"engaged": bool(engaged)})
    record_audit(db, "computer_use.emergency_stop", actor="user", details={"engaged": bool(engaged)})
    return {"emergency_stop": bool(engaged)}


def allowed_apps(db: Session) -> list[str]:
    return [str(item) for item in _setting(db, _ALLOWED_APPS_KEY, {"apps": []}).get("apps", [])]


def set_allowed_apps(db: Session, apps: list[str]) -> list[str]:
    cleaned = [str(item).strip() for item in apps if str(item).strip()]
    _set_setting(db, _ALLOWED_APPS_KEY, {"apps": cleaned})
    record_audit(db, "computer_use.allowlist.update", actor="user", details={"apps": cleaned})
    return cleaned


def computer_use_status(db: Session) -> dict[str, Any]:
    permissions = load_permissions(db)
    return {
        "platform": sys.platform,
        "is_windows": sys.platform.startswith("win"),
        "enabled": bool(permissions.get("allow_computer_use")),
        "emergency_stop": emergency_stop_engaged(db),
        "allowed_apps": allowed_apps(db),
    }


def _require_enabled(db: Session) -> None:
    if not sys.platform.startswith("win"):
        raise ComputerUseError("Computer Use is only available on Windows")
    if emergency_stop_engaged(db):
        raise ComputerUseBlocked(
            "Emergency stop is engaged; clear it in Settings → Computer Use before any action"
        )
    if not load_permissions(db).get("allow_computer_use"):
        raise ComputerUseBlocked(
            "Computer Use is disabled; enable 'Allow computer use' in Settings → Permissions"
        )


async def _run_powershell(script: str, *, timeout: float = 30.0) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-NonInteractive", "-Command", script,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await communicate_with_timeout(process, timeout)
    except TimeoutError:
        raise ComputerUseError(f"PowerShell action timed out after {timeout:.0f}s") from None
    except OSError as exc:
        raise ComputerUseError(f"Failed to launch PowerShell: {exc}") from exc
    if process.returncode != 0:
        message = stderr.decode("utf-8", errors="replace").strip()
        raise ComputerUseError(message[:1000] or f"PowerShell exited with code {process.returncode}")
    return stdout.decode("utf-8", errors="replace").strip()


async def list_windows() -> list[dict[str, Any]]:
    raw = await _run_powershell(
        "Get-Process | Where-Object { $_.MainWindowTitle } | "
        "Select-Object Id, ProcessName, MainWindowTitle | ConvertTo-Json -Compress",
        timeout=20,
    )
    if not raw:
        return []
    data = json.loads(raw)
    entries = data if isinstance(data, list) else [data]
    return [
        {"pid": entry.get("Id"), "process": entry.get("ProcessName"), "title": entry.get("MainWindowTitle")}
        for entry in entries
    ]


_INSPECT_SCRIPT = r"""
Add-Type -AssemblyName UIAutomationClient
$ErrorActionPreference = 'Stop'
$root = [System.Windows.Automation.AutomationElement]::RootElement
$windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children,
  [System.Windows.Automation.Condition]::TrueCondition)
$target = $null
foreach ($w in $windows) {
  if ($w.Current.Name -like "*$args[0]*") { $target = $w; break }
}
if (-not $target) { Write-Output '{"error":"window not found"}'; exit 0 }
$walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
$results = New-Object System.Collections.Generic.List[object]
$queue = New-Object System.Collections.Generic.Queue[object]
$queue.Enqueue(@($target, 0))
while ($queue.Count -gt 0 -and $results.Count -lt [int]$args[1]) {
  $item = $queue.Dequeue(); $el = $item[0]; $depth = [int]$item[1]
  $rect = $el.Current.BoundingRectangle
  $results.Add(@{
    name = $el.Current.Name
    control_type = $el.Current.ControlType.ProgrammaticName
    automation_id = $el.Current.AutomationId
    enabled = $el.Current.IsEnabled
    depth = $depth
    rect = @{ x = [int]$rect.X; y = [int]$rect.Y; width = [int]$rect.Width; height = [int]$rect.Height }
  })
  if ($depth -lt 6) {
    $child = $walker.GetFirstChild($el)
    while ($child) {
      $queue.Enqueue(@($child, $depth + 1))
      $child = $walker.GetNextSibling($child)
    }
  }
}
$results | ConvertTo-Json -Depth 4 -Compress
"""


async def inspect_ui(title_contains: str = "", *, max_nodes: int = 80) -> dict[str, Any]:
    title = (title_contains or "").replace("'", "''")
    script = _INSPECT_SCRIPT.replace("$args[0]", f"'{title}'").replace("$args[1]", str(max(1, min(max_nodes, 300))))
    raw = await _run_powershell(script, timeout=45)
    if not raw:
        return {"elements": []}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ComputerUseError(f"UI inspection returned invalid output: {exc}") from exc
    if isinstance(data, dict) and data.get("error"):
        raise ComputerUseError(str(data["error"]))
    elements = data if isinstance(data, list) else [data]
    return {"title_contains": title_contains, "elements": elements, "count": len(elements)}


async def activate_window(title_contains: str) -> dict[str, Any]:
    needle = (title_contains or "").replace("'", "''")
    raw = await _run_powershell(
        f"$p = Get-Process | Where-Object {{ $_.MainWindowTitle -like '*{needle}*' }} | Select-Object -First 1; "
        "if (-not $p) { Write-Output '{\"error\":\"window not found\"}'; exit 0 }; "
        "Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; "
        "public static class W { [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h); }'; "
        "[W]::SetForegroundWindow($p.MainWindowHandle) | Out-Null; "
        "$p.MainWindowTitle",
        timeout=20,
    )
    if raw.startswith("{"):
        raise ComputerUseError("Window not found for activation")
    return {"activated": raw}


def _user32_action(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """user32 mouse/keyboard actions. Seam for tests: monkeypatch this."""
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    if kind in {"click", "double_click", "move"}:
        x, y = int(payload["x"]), int(payload["y"])
        user32.SetCursorPos(x, y)
        if kind == "move":
            return {"moved_to": [x, y]}
        down, up = _MOUSE_EVENTS.get(str(payload.get("button") or "left"), _MOUSE_EVENTS["left"])
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)
        if kind == "double_click":
            user32.mouse_event(down, 0, 0, 0, 0)
            user32.mouse_event(up, 0, 0, 0, 0)
        return {"clicked": [x, y], "button": payload.get("button") or "left"}
    if kind == "key_press":
        vk = _vk_for(str(payload["key"]))
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)
        return {"pressed": payload["key"]}
    if kind == "hotkey":
        keys = [str(item) for item in payload["keys"]]
        codes = [_vk_for_modifiers(item) if item.lower() in _MODIFIERS else _vk_for(item) for item in keys]
        for code in codes:
            user32.keybd_event(code, 0, 0, 0)
        for code in reversed(codes):
            user32.keybd_event(code, 0, 2, 0)
        return {"hotkey": keys}
    raise ComputerUseError(f"Unsupported user32 action: {kind}")


def _vk_for(key: str) -> int:
    lowered = key.strip().lower()
    if lowered in _VK_KEYS:
        return _VK_KEYS[lowered]
    if len(key.strip()) == 1:
        char = key.strip().upper()
        if char.isalpha() or char.isdigit():
            return ord(char)
    raise ComputerUseError(f"Unsupported key (use a named key or single character): {key!r}")


def _vk_for_modifiers(key: str) -> int:
    return _MODIFIERS[key.strip().lower()]


async def _type_text(text: str) -> dict[str, Any]:
    escaped = text.replace("'", "''").replace("{", "{{}").replace("}", "{{}}")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        f"[System.Windows.Forms.SendKeys]::SendWait('{escaped}')"
    )
    await _run_powershell(script, timeout=max(30.0, len(text) / 20.0))
    return {"typed_chars": len(text)}


def _launch_process(exe: str, arguments: str) -> dict[str, Any]:
    """Seam for tests."""
    kwargs: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    process = subprocess.Popen([exe, *([arguments] if arguments else [])], **kwargs)  # noqa: S603 - allowlisted exe
    return {"launched": exe, "pid": process.pid}


async def _capture_verification() -> dict[str, Any]:
    from .screenshots import capture_screen

    capture = await asyncio.to_thread(capture_screen)
    windows = await list_windows()
    return {"capture": capture, "window_titles": [item["title"] for item in windows][:20]}


SENSITIVE_ACTIONS = {"launch_app"}
_MUTATING_ACTIONS = {"click", "double_click", "move", "key_press", "hotkey", "type_text", "launch_app", "activate_window"}


async def perform_action(db: Session, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    params = params or {}
    _require_enabled(db)
    result: dict[str, Any]
    if action == "list_windows":
        result = {"windows": await list_windows()}
    elif action == "inspect_ui":
        result = await inspect_ui(str(params.get("title_contains") or ""), max_nodes=int(params.get("max_nodes") or 80))
    elif action == "capture":
        from .screenshots import capture_screen

        result = {"capture": await asyncio.to_thread(capture_screen)}
    elif action == "activate_window":
        result = await activate_window(str(params.get("title_contains") or ""))
    elif action == "launch_app":
        exe = str(params.get("exe") or "").strip()
        if not exe:
            raise ComputerUseError("launch_app requires params.exe")
        allowed = {Path(item).name.lower() for item in allowed_apps(db)}
        if Path(exe).name.lower() not in allowed:
            raise ComputerUseBlocked(
                f"Application '{Path(exe).name}' is not in the Computer Use allowlist "
                f"(allowed: {', '.join(sorted(allowed)) or 'none — set an allowlist first'})"
            )
        if params.get("confirmed") is not True:
            raise ComputerUseBlocked(
                "launch_app is a sensitive operation and requires params.confirmed=true "
                "from the authorizing user"
            )
        result = await asyncio.to_thread(_launch_process, exe, str(params.get("arguments") or ""))
    elif action == "type_text":
        text = str(params.get("text") or "")
        if not text:
            raise ComputerUseError("type_text requires params.text")
        result = await _type_text(text)
    elif action in {"click", "double_click", "move", "key_press", "hotkey"}:
        result = await asyncio.to_thread(_user32_action, action, params)
    else:
        raise ComputerUseError(
            f"Unsupported computer-use action: {action!r} "
            f"(supported: {sorted(_MUTATING_ACTIONS | {'list_windows', 'inspect_ui', 'capture'})})"
        )

    if action in _MUTATING_ACTIONS and params.get("verify"):
        result["verification"] = await _capture_verification()
    record_audit(db, "computer_use.action", actor="user", details={
        "action": action,
        "params": {key: value for key, value in params.items() if key in {"exe", "title_contains", "key", "keys", "x", "y", "button"}},
        "result_keys": sorted(result.keys()),
    })
    return {"action": action, "ok": True, **result}
