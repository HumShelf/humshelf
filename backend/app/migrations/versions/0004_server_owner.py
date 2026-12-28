"""Owner of a server

Revision ID: d41c8f2a6e57
Revises: b3e95d1c7a20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d41c8f2a6e57"
down_revision: Union[str, None] = "b3e95d1c7a20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the column. An account that is the only one on its server becomes the owner."""
    op.add_column("user", sa.Column("is_owner", sa.Boolean(), nullable=False, server_default=sa.false()))
    # With several accounts nobody can tell who the owner is, so ADMIN_EMAILS and ADMIN_USER_IDS decide as before.
    op.execute("UPDATE user SET is_owner = 1 WHERE id != 'local' AND (SELECT COUNT(*) FROM user) = 1")


def downgrade() -> None:
    """Remove the column."""
    op.drop_column("user", "is_owner")
