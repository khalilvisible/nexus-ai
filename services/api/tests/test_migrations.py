from __future__ import annotations

from sqlalchemy import inspect, text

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
