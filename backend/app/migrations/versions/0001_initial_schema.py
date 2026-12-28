"""Initial schema

Databases created before migrations ran at startup already have these tables, and some lack the
unique index on remote_id. Every step is therefore skipped when its table or index exists.

Revision ID: 48d8d9246ea5
Revises:
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "48d8d9246ea5"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> dict[str, list[sa.Column]]:
    """Return new column objects, because each can belong to one table only."""
    return {
        "user": [
            sa.Column("id", sa.String(), primary_key=True, nullable=False),
            sa.Column("username", sa.String(), nullable=False),
            sa.Column("email", sa.String(), nullable=False),
            sa.Column("hashed_password", sa.String()),
            sa.Column("role", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        ],
        "track": [
            sa.Column("id", sa.String(), primary_key=True, nullable=False),
            sa.Column("title", sa.String(), nullable=False),
            sa.Column("artist", sa.String()),
            sa.Column("album", sa.String()),
            sa.Column("source_type", sa.String(), nullable=False),
            sa.Column("remote_id", sa.String()),
            sa.Column("local_path", sa.String()),
            sa.Column("is_cached", sa.Boolean(), nullable=False),
            sa.Column("duration", sa.Integer()),
            sa.Column("thumbnail", sa.String()),
            sa.Column("added_at", sa.DateTime(), nullable=False),
        ],
        "refreshtoken": [
            sa.Column("id", sa.String(), primary_key=True, nullable=False),
            sa.Column("user_id", sa.String(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        ],
        "playlist": [
            sa.Column("id", sa.String(), primary_key=True, nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("owner_id", sa.String(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("is_offline", sa.Boolean(), nullable=False),
            sa.Column("is_public", sa.Boolean(), nullable=False),
        ],
        "playlisttrack": [
            sa.Column("playlist_id", sa.String(), sa.ForeignKey("playlist.id"), primary_key=True, nullable=False),
            sa.Column("track_id", sa.String(), sa.ForeignKey("track.id"), primary_key=True, nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
        ],
        "playhistory": [
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("user_id", sa.String(), sa.ForeignKey("user.id")),
            sa.Column("track_id", sa.String(), sa.ForeignKey("track.id"), nullable=False),
            sa.Column("played_at", sa.DateTime(), nullable=False),
        ],
        "useractivity": [
            sa.Column("user_id", sa.String(), sa.ForeignKey("user.id"), primary_key=True, nullable=False),
            sa.Column("track_id", sa.String(), sa.ForeignKey("track.id"), primary_key=True, nullable=False),
            sa.Column("play_count", sa.Integer(), nullable=False),
            sa.Column("is_liked", sa.Boolean(), nullable=False),
            sa.Column("last_played", sa.DateTime()),
        ],
    }


# (table, column, unique)
_INDEXES = [
    ("user", "username", True),
    ("user", "email", True),
    ("track", "title", False),
    ("track", "artist", False),
    ("track", "album", False),
    ("track", "remote_id", True),
    ("refreshtoken", "user_id", False),
    ("refreshtoken", "token_hash", True),
    ("playhistory", "user_id", False),
    ("playhistory", "track_id", False),
    ("playhistory", "played_at", False),
]


def upgrade() -> None:
    """Create all missing tables and indexes."""
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    for table, columns in _tables().items():
        if table not in existing:
            op.create_table(table, *columns)
    for table, column, unique in _INDEXES:
        name = f"ix_{table}_{column}"
        if table in existing and name in {index["name"] for index in inspector.get_indexes(table)}:
            continue
        op.create_index(name, table, [column], unique=unique)


def downgrade() -> None:
    """Drop all tables."""
    for table in reversed(_tables()):
        op.drop_table(table)
