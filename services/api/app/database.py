from __future__ import annotations

import logging
import sys
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


settings.ensure_dirs()
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _create_all_and_indexes() -> None:
    Base.metadata.create_all(bind=engine)
    # create_all only creates indexes for tables it creates. Apply missing
    # indexes to existing user databases as well.
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            for index in sorted(table.indexes, key=lambda item: item.name):
                index.create(bind=connection, checkfirst=True)


def _alembic_ini() -> Path | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "alembic.ini")
    candidates.append(Path(__file__).resolve().parents[1] / "alembic.ini")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def init_db() -> None:
    from . import models  # noqa: F401

    ini = _alembic_ini()
    if ini is None:
        _create_all_and_indexes()
        return
    try:
        from alembic import command
        from alembic.config import Config

        config = Config(str(ini))
        # Alembic validates script_location from the ini (relative to the
        # process cwd) before env.py runs; in the packaged app the cwd is the
        # backend directory while migrations live in _internal/. Pin an
        # absolute path next to alembic.ini so both layouts work.
        migrations_dir = ini.resolve().parent / "migrations"
        if migrations_dir.is_dir():
            config.set_main_option("script_location", str(migrations_dir))
        tables = set(inspect(engine).get_table_names())
        app_tables = set(Base.metadata.tables)
        if "alembic_version" not in tables:
            if tables & app_tables:
                # Pre-Alembic database: keep every row, fill any missing
                # table/index, then stamp it at head so future migrations apply.
                _create_all_and_indexes()
                command.stamp(config, "head")
            else:
                command.upgrade(config, "head")
        else:
            command.upgrade(config, "head")
    except Exception:  # noqa: BLE001 - startup must never fail on migration plumbing
        logger.exception("Database migration failed; falling back to create_all")
        _create_all_and_indexes()
