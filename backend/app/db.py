"""Database engine, migrations and sessions."""

import shutil
import sqlite3
import typing
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, event, inspect
from sqlmodel import Session, create_engine

from app.config import settings
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def create_app_engine(url: str) -> Engine:
    """
    Create an engine with the settings this app needs.

    Args:
        url: SQLAlchemy database URL.
    """
    if not url.startswith("sqlite"):
        return create_engine(url)

    # Endpoints run in up to 40 worker threads, and each may need a connection.
    new_engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": 30}, pool_size=20, max_overflow=30
    )

    @event.listens_for(new_engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn: typing.Any, _: object) -> None:
        """Let readers work during writes, and reject rows that point to nothing."""
        dbapi_conn.execute("PRAGMA journal_mode=WAL")
        dbapi_conn.execute("PRAGMA synchronous=NORMAL")
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return new_engine


engine = create_app_engine(settings.DATABASE_URL)


def init_db(target: typing.Optional[Engine] = None) -> None:
    """
    Bring the database to the current schema, creating it if needed.

    An existing SQLite database is copied to ``<name>.<revision>.bak`` first.

    Args:
        target: Engine to migrate; the app's own by default.
    """
    db = target if target is not None else engine
    path = _sqlite_path(db)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)

    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS_DIR).replace("%", "%%"))
    head = ScriptDirectory.from_config(config).get_current_head()
    with db.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()
        has_data = inspect(connection).has_table("user")
    if current == head:
        return
    if path and has_data:
        _backup(path, current or "unversioned")
    _logger.info("db: migrating from=%s to=%s", current, head)
    with db.begin() as connection:
        if db.dialect.name == "sqlite":
            # Python's sqlite3 module does not open a transaction for schema changes by itself.
            # Foreign keys are checked at the end, once all orphaned rows are gone.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def _sqlite_path(db: Engine) -> typing.Optional[Path]:
    """Return the file of a SQLite engine, or None for in-memory and other databases."""
    name = db.url.database
    return Path(name) if db.dialect.name == "sqlite" and name and name != ":memory:" else None


def _backup(path: Path, revision: str) -> None:
    """Copy a SQLite database, including changes that are still in its write-ahead log."""
    backup = path.with_name(f"{path.name}.{revision}.bak")
    if backup.exists():
        return  # Made by an earlier attempt that failed; it is the untouched original.
    if shutil.disk_usage(path.parent).free < 2 * path.stat().st_size:
        raise RuntimeError(f"Not enough disk space to back up {path} before the migration")
    partial = backup.with_suffix(".part")
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(partial)) as copy:
        source.backup(copy)
    partial.replace(backup)
    _logger.info("db: backup written path=%s", backup)


def ensure_admin_roles() -> None:
    """Apply the admin rules to all accounts at startup (see ``app.services.accounts``)."""
    from app.services.accounts import sync_all_roles

    with Session(engine) as session:
        sync_all_roles(session)


def get_session() -> typing.Generator[Session, None, None]:
    """Dependency generator for database sessions with automatic rollback on error."""
    with Session(engine) as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise
