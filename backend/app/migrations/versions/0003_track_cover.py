"""Cover of local tracks

Revision ID: b3e95d1c7a20
Revises: 7c1f0a52b9d4
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3e95d1c7a20"
down_revision: Union[str, None] = "7c1f0a52b9d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the column. The next library scan fills it."""
    op.add_column("track", sa.Column("cover", sa.String(), nullable=True))


def downgrade() -> None:
    """Remove the column."""
    op.drop_column("track", "cover")
