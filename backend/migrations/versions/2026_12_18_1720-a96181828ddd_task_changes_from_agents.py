"""task changes from agents

Adds 'agent' to task_changes.source, for writes made by tasks_agent in chat
(docs/specs/agents/Tasks Agent.md §3). Autogenerate doesn't see check
constraint changes, so this one is written by hand.

Revision ID: a96181828ddd
Revises: 926071386efc
Create Date: 2026-12-18 17:20:20.856794

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a96181828ddd'
down_revision: Union[str, Sequence[str], None] = '926071386efc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f("ck_task_changes_source"), "task_changes", type_="check")
    op.create_check_constraint(
        op.f("ck_task_changes_source"), "task_changes", "source IN ('mcp', 'web', 'script', 'agent')"
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Fails while any 'agent' rows exist: decide what they become before going back.
    op.drop_constraint(op.f("ck_task_changes_source"), "task_changes", type_="check")
    op.create_check_constraint(op.f("ck_task_changes_source"), "task_changes", "source IN ('mcp', 'web', 'script')")
