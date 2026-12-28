"""The database is created and upgraded at startup."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, select

from app.db import create_app_engine, init_db
from app.models import PlaylistTrack, Track, User

# The schema of v2.9.36, which was created without migrations.
_OLD_SCHEMA = """
CREATE TABLE user (id VARCHAR NOT NULL PRIMARY KEY, username VARCHAR NOT NULL, email VARCHAR NOT NULL,
  hashed_password VARCHAR, role VARCHAR NOT NULL, created_at DATETIME NOT NULL);
CREATE TABLE track (id VARCHAR NOT NULL PRIMARY KEY, title VARCHAR NOT NULL, artist VARCHAR, album VARCHAR,
  source_type VARCHAR NOT NULL, remote_id VARCHAR, local_path VARCHAR, is_cached BOOLEAN NOT NULL,
  duration INTEGER, added_at DATETIME NOT NULL, thumbnail VARCHAR);
CREATE TABLE playlist (id VARCHAR NOT NULL PRIMARY KEY, name VARCHAR NOT NULL,
  owner_id VARCHAR NOT NULL REFERENCES user(id), is_offline BOOLEAN NOT NULL, is_public BOOLEAN NOT NULL);
CREATE TABLE playlisttrack (playlist_id VARCHAR NOT NULL REFERENCES playlist(id),
  track_id VARCHAR NOT NULL REFERENCES track(id), position INTEGER NOT NULL, PRIMARY KEY (playlist_id, track_id));
INSERT INTO user VALUES ('123', 'g', 'g@example.com', NULL, 'user', '2026-01-01 00:00:00');
INSERT INTO user VALUES ('uuid-1', 'p', 'p@example.com', 'hash', 'user', '2026-01-01 00:00:00');
INSERT INTO track VALUES ('t1', 'Группа крови', 'Кино', NULL, 'local', NULL, '/a.mp3', 1, 1,
  '2026-01-01 00:00:00', NULL);
INSERT INTO playlist VALUES ('good', 'x', '123', 0, 0), ('ownerless', 'x', 'ghost', 0, 0);
INSERT INTO playlisttrack VALUES ('good', 't1', 0), ('good', 'gone', 1), ('ownerless', 't1', 0);
"""


def _engine(path: Path):
    return create_app_engine(f"sqlite:///{path.as_posix()}")


def test_new_database_matches_the_models(tmp_path: Path) -> None:
    engine = _engine(tmp_path / "sub" / "new.db")
    init_db(engine)
    init_db(engine)
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), SQLModel.metadata) == []
    engine.dispose()
    assert not list(tmp_path.rglob("*.bak"))


def test_old_database_is_upgraded_with_a_backup(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(_OLD_SCHEMA)
    engine = _engine(path)
    init_db(engine)
    with Session(engine) as session:
        assert session.get(Track, "t1").search_text == "группа крови кино"
        assert {u.id: u.google_sub for u in session.exec(select(User)).all()} == {"123": "123", "uuid-1": None}
        # Only the row whose playlist and track both exist is left.
        assert [(r.playlist_id, r.track_id) for r in session.exec(select(PlaylistTrack)).all()] == [("good", "t1")]
    engine.dispose()
    with closing(sqlite3.connect(tmp_path / "old.db.unversioned.bak")) as backup:
        assert backup.execute("SELECT count(*) FROM playlisttrack").fetchone() == (3,)


@pytest.mark.parametrize("removed, owners", [("", []), ("uuid-1", ["123"]), ("123", ["uuid-1"])])
def test_only_account_becomes_the_owner(tmp_path: Path, removed: str, owners: list[str]) -> None:
    """With several accounts, nobody can tell whose server it is."""
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(_OLD_SCHEMA)
        connection.execute("DELETE FROM user WHERE id = ?", (removed,))
        connection.commit()
    engine = _engine(path)
    init_db(engine)
    with Session(engine) as session:
        assert [user.id for user in session.exec(select(User)).all() if user.is_owner] == owners
    engine.dispose()


def test_failed_upgrade_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(_OLD_SCHEMA + "CREATE INDEX ix_user_google_sub ON user (id);")
    engine = _engine(path)
    with pytest.raises(Exception, match="ix_user_google_sub"):
        init_db(engine)
    engine.dispose()
    with closing(sqlite3.connect(path)) as connection:
        assert "search_text" not in [row[1] for row in connection.execute("PRAGMA table_info(track)")]
        assert connection.execute("SELECT count(*) FROM playlisttrack").fetchone() == (3,)


def test_foreign_keys_are_enforced(db: Session) -> None:
    db.add(PlaylistTrack(playlist_id="none", track_id="none", position=0))
    with pytest.raises(IntegrityError):
        db.commit()
