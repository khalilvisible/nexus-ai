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

import os
from typing import Any

# Narrowest viable scopes for account identity only. Deliberately no
# gmail.readonly: subscription-evidence scanning would need its own
# explicit authorization flow and is not implemented.
IDENTITY_SCOPES = ["openid", "email", "profile"]


def gmail_status() -> dict[str, Any]:
    client_id = os.getenv("NEXUS_GOOGLE_CLIENT_ID", "").strip()
    configured = bool(client_id)
    return {
        "configured": configured,
        "state": "configured" if configured else "not_configured",
        "identity_scopes": IDENTITY_SCOPES,
        "gmail_access": False,
        "mail_scanning": False,
        "note": (
            "Google sign-in is configured via NEXUS_GOOGLE_CLIENT_ID. "
            "Gmail content is never read and never used as evidence of "
            "connected AI providers; provider connections are confirmed "
            "only through each provider's own API."
            if configured
            else "Set NEXUS_GOOGLE_CLIENT_ID to enable optional Google account "
            "sign-in. Gmail is never scanned and never used as evidence of "
            "provider connections."
        ),
    }
