"""Optional Google account integration (§7) -- deliberately minimal.

Safety posture by design:
- Gmail is NEVER treated as a source of connected providers or API keys.
  No code here reads mail, extracts keys/tokens, or scans a mailbox.
- The only supported flow is an explicit user OAuth consent for the
  narrowest identity scopes; mail-reading scopes require a separate,
  explicit opt-in that is currently not exposed.
- Without a user-configured Google OAuth client
  (``NEXUS_GOOGLE_CLIENT_ID``), the integration honestly reports
  ``not_configured`` instead of pretending to be connected.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Narrowest viable scopes for account identity only. Deliberately no
# gmail.readonly: subscription-evidence scanning would need its own
# explicit authorization flow and is not implemented.
IDENTITY_SCOPES = ["openid", "email", "profile"]

TOKEN_FILENAME = "google_token.json"


def _token_path() -> Path:
    override = os.getenv("NEXUS_GOOGLE_TOKEN_PATH", "").strip()
    if override:
        return Path(override)
    from ..config import settings

    return Path(settings.data_dir) / TOKEN_FILENAME


def _token_state(path: Path) -> str:
    """Derive connection state from a locally stored OAuth token file.

    Honest limits: a token file is local evidence, not a live Google
    validation -- ``connected`` means an unexpired token is present;
    ``permission_revoked`` is reported only when the stored token
    explicitly records revocation (``revoked: true`` / ``invalid_grant``).
    """

    if not path.exists():
        return "oauth_pending"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "connection_error"
    if not isinstance(payload, dict):
        return "connection_error"
    if payload.get("revoked") is True or str(payload.get("error") or "") == "invalid_grant":
        return "permission_revoked"
    expires_at = payload.get("expires_at")
    if isinstance(expires_at, str):
        try:
            expiry = datetime.fromisoformat(expires_at)
        except ValueError:
            return "connection_error"
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        return "connected" if expiry > datetime.now(UTC) else "oauth_pending"
    # A token without expiry metadata cannot be proven live; treat its
    # presence as connected-but-unverified rather than inventing validity.
    return "connected" if payload.get("access_token") or payload.get("refresh_token") else "connection_error"


def gmail_status() -> dict[str, Any]:
    client_id = os.getenv("NEXUS_GOOGLE_CLIENT_ID", "").strip()
    configured = bool(client_id)
    state = _token_state(_token_path()) if configured else "not_configured"
    notes = {
        "not_configured": (
            "Set NEXUS_GOOGLE_CLIENT_ID to enable optional Google account "
            "sign-in. Gmail is never scanned and never used as evidence of "
            "provider connections."
        ),
        "oauth_pending": (
            "Google OAuth is configured but no valid token is stored yet; "
            "complete the official consent flow (identity scopes only) in "
            "the browser. Gmail content is never read."
        ),
        "connected": (
            "A Google account token is stored (identity scopes only). "
            "Gmail content is never read and never used as evidence of "
            "connected AI providers; provider connections are confirmed "
            "only through each provider's own API."
        ),
        "permission_revoked": (
            "The stored Google grant was revoked; sign in again to reconnect. "
            "Gmail content is never read."
        ),
        "connection_error": (
            "The stored Google token data is unreadable or incomplete; "
            "reconnect the Google account to refresh it."
        ),
    }
    return {
        "configured": configured,
        "state": state,
        "identity_scopes": IDENTITY_SCOPES,
        "gmail_access": False,
        "mail_scanning": False,
        "token_path_configured": bool(os.getenv("NEXUS_GOOGLE_TOKEN_PATH", "").strip()),
        "note": notes[state],
    }
