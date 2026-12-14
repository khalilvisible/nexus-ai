from __future__ import annotations

import os
import shlex
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..models import AppSetting

DEFAULT_PERMISSIONS = {
    "command_mode": "safe",
    "allow_file_writes": True,
    "allow_network": True,
    "allow_browser": False,
    "allow_computer_use": False,
    "allow_github_writes": False,
    "allow_screenshots": False,
    "require_approval_for_writes": False,
}

SAFE_COMMAND_PREFIXES = (
    ("git", "status"),
    ("git", "diff"),
    ("git", "log"),
    ("git", "show"),
    ("git", "branch"),
    ("git", "rev-parse"),
    ("npm", "test"),
    ("npm", "run", "test"),
    ("npm", "run", "lint"),
    ("npm", "run", "build"),
    ("npm", "run", "typecheck"),
    ("pnpm", "test"),
    ("pnpm", "lint"),
    ("pnpm", "build"),
    ("python", "-m", "pytest"),
    ("python3", "-m", "pytest"),
    ("pytest",),
    ("node", "--version"),
    ("python", "--version"),
    ("python3", "--version"),
    ("ruff", "check"),
    ("uv", "run", "pytest"),
)

BLOCKED_COMMAND_FRAGMENTS = (
    "rm -rf /",
    "rm -rf /*",
    "mkfs",
    "format c:",
    "del /s /q c:\\",
    "shutdown",
    "reg delete hklm",
    "reg delete hkcu",
    "bcdedit",
    "vssadmin delete",
    "cipher /w",
)

SHELL_OPERATORS = {";", "&&", "||", "|", ">", ">>", "<", "`", "$("}


@dataclass
class CommandDecision:
    allowed: bool
    requires_approval: bool
    reason: str


def load_permissions(db: Session) -> dict:
    stored = db.get(AppSetting, "permissions")
    return {**DEFAULT_PERMISSIONS, **(stored.value if stored else {})}


def save_permissions(db: Session, permissions: dict) -> dict:
    merged = {**DEFAULT_PERMISSIONS, **permissions}
    merged["command_mode"] = (
        merged["command_mode"]
        if merged["command_mode"] in {"safe", "workspace", "full"}
        else "safe"
    )
    stored = db.get(AppSetting, "permissions")
    if stored:
        stored.value = merged
    else:
        db.add(AppSetting(key="permissions", value=merged))
    db.commit()
    return merged


def classify_command(command: str, mode: str = "safe") -> CommandDecision:
    normalized = " ".join(command.strip().split())
    lowered = normalized.lower()
    if any(fragment in lowered for fragment in BLOCKED_COMMAND_FRAGMENTS):
        return CommandDecision(False, False, "Command is blocked by NEXUS safety policy")
    if mode == "full":
        return CommandDecision(True, False, "Full command access is enabled")
    try:
        tokens = shlex.split(normalized, posix=os.name != "nt")
    except ValueError:
        return CommandDecision(False, True, "Command could not be parsed safely")
    if not tokens:
        return CommandDecision(False, False, "Empty command")
    has_operator = any(token in SHELL_OPERATORS for token in tokens)
    if has_operator and mode != "full":
        return CommandDecision(False, True, "Shell operators require approval")
    if any(tuple(tokens[: len(prefix)]) == prefix for prefix in SAFE_COMMAND_PREFIXES):
        return CommandDecision(True, False, "Command is on the safe list")
    if mode == "workspace":
        return CommandDecision(False, True, "This command requires user approval")
    return CommandDecision(False, False, "Command is not on the safe list")
