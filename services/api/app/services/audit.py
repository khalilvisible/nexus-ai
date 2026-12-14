from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models import AuditEvent


def record_audit(
    db: Session,
    action: str,
    *,
    actor: str = "user",
    resource: str = "",
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditEvent(
            action=action,
            actor=actor,
            resource=resource,
            details=details or {},
        )
    )
    db.commit()
