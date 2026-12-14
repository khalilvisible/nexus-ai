from __future__ import annotations

import pytest
from sqlalchemy import inspect, text

import app.database as database
from app.database import Base, engine, init_db


def test_init_db_applies_alembic_head_and_is_idempotent(db):
    init_db()
    init_db()

    tables = set(inspect(engine).get_table_names())
    assert set(Base.metadata.tables) <= tables
    assert "alembic_version" in tables
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert version


def test_schema_is_complete_on_migrated_db(db):
    init_db()
    assert database._schema_is_complete() is True


def test_usage_ledger_indexes_exist_on_migrated_db(db):
    # Regression: d4e5f6a7b8c9 created usage_ledger without the indexes the
    # models declare (index=True); e6f7a8b9c0d1 adds them and
    # _schema_is_complete now verifies named indexes.
    init_db()
    live = {entry["name"] for entry in inspect(engine).get_indexes("usage_ledger")}
    assert {
        "ix_usage_ledger_request_id",
        "ix_usage_ledger_provider_id",
        "ix_usage_ledger_model_id",
        "ix_usage_ledger_project_id",
    } <= live


def test_failed_migration_with_complete_schema_repairs_and_continues(db, monkeypatch):
    """Migration failure is logged at ERROR and additively repaired; when
    the live schema matches the models, startup may continue."""
    import alembic.command

    def boom(*args, **kwargs):
        raise RuntimeError("simulated migration failure")

    monkeypatch.setattr(alembic.command, "upgrade", boom)
    init_db()  # must not raise: schema is complete after repair
    assert database._schema_is_complete() is True


def test_failed_migration_with_incomplete_schema_fails_loudly(db, monkeypatch):
    """If additive repair cannot produce a complete schema, init_db must
    raise instead of silently running against drifted tables (audit P1)."""
    import alembic.command

    def boom(*args, **kwargs):
        raise RuntimeError("simulated migration failure")

    monkeypatch.setattr(alembic.command, "upgrade", boom)
    monkeypatch.setattr(database, "_schema_is_complete", lambda: False)
    with pytest.raises(RuntimeError, match="schema is incomplete"):
        init_db()
