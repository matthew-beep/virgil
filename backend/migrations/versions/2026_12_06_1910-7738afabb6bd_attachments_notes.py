"""attachments notes

Revision ID: 7738afabb6bd
Revises: fe624c05a2cc
Create Date: 2026-12-06 19:10:06.526043

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7738afabb6bd'
down_revision: Union[str, Sequence[str], None] = 'fe624c05a2cc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # What vision_agent found when it looked again (Vision Agent §3). Nullable,
    # no default: existing images have no notes, and adding it is instant.
    op.add_column('attachments', sa.Column('notes', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('attachments', 'notes')
