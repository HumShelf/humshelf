"""Search text, Google id, path index and no orphaned rows

Revision ID: 7c1f0a52b9d4
Revises: 48d8d9246ea5
"""

import unicodedata
from typing import Optional, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "7c1f0a52b9d4"
down_revision: Union[str, None] = "48d8d9246ea5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (child table, its column, parent table)
_REFERENCES = [
    ("refreshtoken", "user_id", "user"),
    ("playlist", "owner_id", "user"),
    ("playlisttrack", "playlist_id", "playlist"),
    ("playlisttrack", "track_id", "track"),
    ("playhistory", "user_id", "user"),
    ("playhistory", "track_id", "track"),
    ("useractivity", "user_id", "user"),
    ("useractivity", "track_id", "track"),
]


def _search_text(*parts: Optional[str]) -> str:
    """Copy of ``app.utils.search_text.build_search_text``: a migration must not change later."""
    text = unicodedata.normalize("NFKD", " ".join(part for part in parts if part))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold()


def upgrade() -> None:
    """Add and fill the new columns, and remove rows that point to nothing."""
    bind = op.get_bind()

    # Foreign keys are enforced from this version on; leftovers would break later changes.
    for table, column, parent in _REFERENCES:
        bind.execute(sa.text(
            f'DELETE FROM "{table}" WHERE "{column}" IS NOT NULL AND "{column}" NOT IN (SELECT id FROM "{parent}")'
        ))

    op.add_column("track", sa.Column("search_text", sa.String(), nullable=False, server_default=""))
    rows = bind.execute(sa.text("SELECT id, title, artist, album FROM track")).all()
    if rows:
        bind.execute(
            sa.text("UPDATE track SET search_text = :text WHERE id = :id"),
            [{"id": row.id, "text": _search_text(row.title, row.artist, row.album)} for row in rows],
        )
    op.create_index("ix_track_local_path", "track", ["local_path"])

    op.add_column("user", sa.Column("google_sub", sa.String(), nullable=True))
    # Accounts opened by a Google login use the numeric Google id as their own id.
    bind.execute(sa.text(
        "UPDATE \"user\" SET google_sub = id WHERE hashed_password IS NULL AND id NOT GLOB '*[^0-9]*'"
    ))
    op.create_index("ix_user_google_sub", "user", ["google_sub"], unique=True)


def downgrade() -> None:
    """Remove the added columns and indexes."""
    op.drop_index("ix_user_google_sub", "user")
    op.drop_column("user", "google_sub")
    op.drop_index("ix_track_local_path", "track")
    op.drop_column("track", "search_text")
