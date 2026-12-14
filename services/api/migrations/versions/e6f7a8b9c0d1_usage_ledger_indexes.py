"""usage ledger indexes (models declare index=True; d4e5 omitted them)

Revision ID: e6f7a8b9c0d1
Revises: d4e5f6a7b8c9
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = (
    ("ix_usage_ledger_request_id", "request_id"),
    ("ix_usage_ledger_provider_id", "provider_id"),
    ("ix_usage_ledger_model_id", "model_id"),
    ("ix_usage_ledger_project_id", "project_id"),
)


def upgrade() -> None:
    for name, column in _INDEXES:
        op.create_index(name, "usage_ledger", [column])


def downgrade() -> None:
    for name, _column in reversed(_INDEXES):
        op.drop_index(name, table_name="usage_ledger")
