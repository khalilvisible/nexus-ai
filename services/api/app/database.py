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


def _schema_is_complete() -> bool:
    """True when every model table and column exists in the live database.

    ``create_all`` only ever *adds* missing tables/indexes; it cannot add a
    column to an existing table or drop/rename one. Comparing the live
    schema against the models is therefore the only way to know whether
    the additive repair below actually produced a usable schema instead
    of silently running against drifted tables.
    """
    inspector = inspect(engine)
    live_tables = set(inspector.get_table_names())
    for table_name, table in Base.metadata.tables.items():
        if table_name not in live_tables:
            return False
        live_columns = {column["name"] for column in inspector.get_columns(table_name)}
        if not {column.name for column in table.columns} <= live_columns:
            return False
        # Named indexes are part of the schema contract too: a migration
        # that forgets one (as d4e5f6a7b8c9 did for usage_ledger) otherwise
        # passes silently while fresh installs lose the indexes.
        expected_indexes = {index.name for index in table.indexes if index.name}
        if expected_indexes:
            live_indexes = {entry["name"] for entry in inspector.get_indexes(table_name)}
            if not expected_indexes <= live_indexes:
                return False
    return True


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
                # create_all cannot add columns to existing tables, so only
                # stamp when the repaired schema really matches the models;
                # otherwise leave the DB unstamped and fail loudly below
                # instead of pretending it is at head.
                _create_all_and_indexes()
                if not _schema_is_complete():
                    raise RuntimeError(
                        "Pre-Alembic database schema does not match the current "
                        "models (missing columns create_all cannot add); "
                        "refusing to stamp it at head"
                    )
                command.stamp(config, "head")
            else:
                command.upgrade(config, "head")
        else:
            command.upgrade(config, "head")
    except Exception as exc:  # noqa: BLE001 - see handling below
        # Additive repair only, never a silent success: log the migration
        # failure at ERROR (visible in Diagnostics), repair missing
        # tables/indexes, then verify the live schema really matches the
        # models. If it does not, startup fails with a clear error rather
        # than running against drifted tables.
        logger.exception("Database migration failed; attempting additive repair")
        _create_all_and_indexes()
        if not _schema_is_complete():
            raise RuntimeError(
                "Database migration failed and the schema is incomplete "
                "(missing tables/columns); startup aborted instead of "
                "running on a drifted schema"
            ) from exc
        logger.error(
            "Database schema is complete after additive repair, but the "
            "migration itself failed; check the log above"
        )
