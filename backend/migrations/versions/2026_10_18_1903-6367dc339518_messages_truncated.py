"""messages truncated

Revision ID: 6367dc339518
Revises: c150f719b7bc
Create Date: 2026-10-18 19:03:51.000000

Recreated: central's database was already at this revision, applied from a
migration file that was lost before it was committed. Same id and the same
change, so the database and the history agree again.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6367dc339518'
down_revision: Union[str, Sequence[str], None] = 'c150f719b7bc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('messages', sa.Column('truncated', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('messages', 'truncated')
