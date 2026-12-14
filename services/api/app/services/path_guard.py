from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path


class PathGuardError(PermissionError):
    pass


PROTECTED_NAMES = {
    ".git",
    ".nexus",
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
}


def _normalize_part(part: str) -> str:
    # Windows silently strips trailing dots/spaces from path components,
    # so ".env." and ".env " both address the real ".env" file there.
    return part.rstrip(". ").lower()


class PathGuard:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, relative: str) -> Path:
        candidate = (self.root / relative).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise PathGuardError("Path is outside the project workspace") from exc
        return candidate

    def validate(self, relative: str, *, write: bool = False) -> Path:
        path = self.resolve(relative)
        if path == self.root and write:
            raise PathGuardError("The project root cannot be overwritten")
        parts = {_normalize_part(part) for part in path.relative_to(self.root).parts}
        if write and parts & PROTECTED_NAMES:
            raise PathGuardError("This path is protected from agent writes")
        if write and os.name == "nt" and any(":" in part for part in parts):
            # NTFS alternate data streams ("file.txt:hidden") and drive
            # syntax cannot be legitimate Windows filenames.
            raise PathGuardError("This path is protected from agent writes")
        if write and path.exists() and not path.is_file():
            raise PathGuardError("Only files can be written by this operation")
        return path

    def backup(self, path: Path) -> Path | None:
        if not path.exists() or not path.is_file():
            return None
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
        backup_dir = self.root / ".nexus" / "backups" / stamp
        backup_dir.mkdir(parents=True, exist_ok=False)
        destination = backup_dir / path.name
        shutil.copy2(path, destination)
        return destination

    def is_protected_read(self, path: Path) -> bool:
        return _normalize_part(path.name) in {
            ".env",
            ".env.local",
            ".env.production",
            "id_rsa",
            "id_ed25519",
            "credentials.json",
            "secrets.json",
        }


def detect_language(path: str | Path) -> str:
    suffix = Path(path).suffix.lower().lstrip(".")
    return {
        "js": "javascript",
        "jsx": "javascript",
        "ts": "typescript",
        "tsx": "typescript",
        "py": "python",
        "ps1": "powershell",
        "sh": "shell",
        "yml": "yaml",
        "yaml": "yaml",
        "md": "markdown",
    }.get(suffix, suffix or "plaintext")


def safe_relative_path(root: Path, path: Path) -> str:
    # API paths are always POSIX-style, regardless of the host OS, so clients
    # (and tests) see "src/main.txt" on Windows as well as on Linux/macOS.
    try:
        return path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()
