from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..config import harden_windows_access, settings


class CredentialStore:
    """Encrypts provider secrets at rest. The key never leaves the data directory."""

    def __init__(self, secrets_dir: Path | None = None) -> None:
        self.directory = secrets_dir or settings.secrets_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        harden_windows_access(self.directory)
        self.key_path = self.directory / "master.key"

    def _fernet(self) -> Fernet:
        if self.key_path.exists():
            key = self.key_path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            self.key_path.write_bytes(key)
            if os.name != "nt":
                self.key_path.chmod(0o600)
            else:
                harden_windows_access(self.key_path)
        return Fernet(key)

    def encrypt(self, plaintext: str) -> str:
        return self._fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise ValueError("Stored credential could not be decrypted") from exc


credential_store = CredentialStore()
