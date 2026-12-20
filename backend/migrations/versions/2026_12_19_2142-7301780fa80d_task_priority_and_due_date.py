"""task priority and due date

Revision ID: 7301780fa80d
Revises: a96181828ddd
Create Date: 2026-12-19 21:42:24.335427

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7301780fa80d'
down_revision: Union[str, Sequence[str], None] = 'a96181828ddd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1 low, 2 normal, 3 high: higher matters more, so a level above high is 4.
    # app/tasks.py holds the words and the allowed values; with no check here,
    # adding a level needs no migration. Existing tasks become normal.
    op.add_column("tasks", sa.Column("priority", sa.SmallInteger(), server_default=sa.text("2"), nullable=False))
    # A day, with no time. Null: no due date.
    op.add_column("tasks", sa.Column("due_date", sa.Date(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tasks", "due_date")
    op.drop_column("tasks", "priority")
