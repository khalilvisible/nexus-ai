from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


def harden_windows_access(path: Path) -> None:
    """Restrict a Windows path to the current user only (ACL hardening).

    Removes inherited ACEs and grants full control to the current user.
    This is best-effort hardening for the secrets directory/key file: on
    failure we log a warning and continue (POSIX uses 0o600/0o700 instead).
    """
    if os.name != "nt":
        return
    try:
        import getpass

        user = os.getenv("USERNAME") or getpass.getuser()
        completed = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if completed.returncode != 0:
            logger.warning(
                "Could not harden Windows ACL on %s: %s",
                path,
                (completed.stderr or completed.stdout or "").strip()[:200],
            )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Could not harden Windows ACL on %s: %s", path, exc)


def default_data_dir() -> Path:
    override = os.getenv("NEXUS_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / ".local" / "share"
    return (base / "NEXUS-AI-DATA").resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_", extra="ignore")

    app_name: str = "NEXUS AI"
    version: str = "0.4.0"
    data_dir: Path = default_data_dir()
    api_token: str | None = None
    # Explicit Node.js binary for PTC batch execution (NEXUS_NODE_PATH).
    # Leave unset to use the bundled runtime, then the system PATH.
    node_path: Path | None = None
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    static_dir: Path | None = None
    log_level: str = "INFO"
    max_agent_iterations: int = 24
    max_agent_seconds: int = 900
    max_agent_depth: int = 2
    max_sub_agents: int = 4
    sub_agent_timeout: int = 600
    max_command_seconds: int = 120
    max_concurrent_agents: int = 3
    default_provider_timeout: float = 120.0
    context_token_budget: int = 32_000
    compaction_keep_messages: int = 6
    compaction_reserve_tokens: int = 4096

    @property
    def database_path(self) -> Path:
        return self.data_dir / "database" / "nexus.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.database_path}"

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / "secrets"

    @property
    def skills_dir(self) -> Path:
        return self.data_dir / "skills"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def screenshots_dir(self) -> Path:
        return self.data_dir / "screenshots"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.data_dir / "database",
            self.secrets_dir,
            self.skills_dir,
            self.backups_dir,
            self.logs_dir,
            self.screenshots_dir,
            self.data_dir / "projects",
            self.data_dir / "sessions",
            self.data_dir / "memory",
            self.data_dir / "agents",
            self.data_dir / "plugins",
            self.data_dir / "workflows",
            self.data_dir / "exports",
            self.data_dir / "settings",
        ):
            path.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.secrets_dir.chmod(0o700)
        else:
            # Windows has no chmod: restrict the secrets directory ACL to
            # the current user so other local accounts cannot read master.key.
            harden_windows_access(self.secrets_dir)


settings = Settings()
