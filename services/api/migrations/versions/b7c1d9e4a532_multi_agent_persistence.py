"""multi-agent persistence (0.4.0 Phase A)

Revision ID: b7c1d9e4a532
Revises: 43fe787b9769
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1d9e4a532"
down_revision: str | None = "43fe787b9769"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "multi_agent_runs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("on_failure", sa.String(length=32), nullable=False),
        sa.Column("synthesizer_agent_id", sa.String(length=64), nullable=True),
        sa.Column("synthesizer_prompt", sa.Text(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("blackboard", sa.JSON(), nullable=False),
        sa.Column("synthesis", sa.JSON(), nullable=True),
        sa.Column("levels", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_multi_agent_runs_status_created", "multi_agent_runs", ["status", "created_at"]
    )
    op.create_index(
        "ix_multi_agent_runs_project_created", "multi_agent_runs", ["project_id", "created_at"]
    )
    op.create_index("ix_multi_agent_runs_status", "multi_agent_runs", ["status"])
    op.create_index("ix_multi_agent_runs_project_id", "multi_agent_runs", ["project_id"])
    op.create_table(
        "multi_agent_tasks",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("command", sa.Text(), nullable=False),
        sa.Column("depends_on", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("checkpoint", sa.JSON(), nullable=False),
        sa.Column("agent_run_id", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["multi_agent_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "task_id", name="uq_multi_agent_tasks_run_task"),
    )
    op.create_index("ix_multi_agent_tasks_run_status", "multi_agent_tasks", ["run_id", "status"])
    op.create_index("ix_multi_agent_tasks_run_id", "multi_agent_tasks", ["run_id"])
    op.create_index("ix_multi_agent_tasks_status", "multi_agent_tasks", ["status"])


def downgrade() -> None:
    op.drop_table("multi_agent_tasks")
    op.drop_table("multi_agent_runs")
