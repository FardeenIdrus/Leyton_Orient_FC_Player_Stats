"""fixture_assignments.how: Live or Video for an assigned game

Revision ID: a7c3e1f5b902
Revises: f6a2c8d4e913
Create Date: 2026-12-04

Owner 2026-12-04 (Home weekly briefing, N47): the head of recruitment chooses Live or Video when
assigning a scout; Home's upcoming games show it. Existing assignments become Live (the default
for a new assignment). USER DATA.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7c3e1f5b902'
down_revision: Union[str, None] = 'f6a2c8d4e913'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("fixture_assignments", sa.Column("how", sa.String(), nullable=True))
    op.execute("UPDATE fixture_assignments SET how = 'Live' WHERE how IS NULL")


def downgrade() -> None:
    op.drop_column("fixture_assignments", "how")
