"""fixture_watch: the players a scout is to watch at an assigned game

Revision ID: f6a2c8d4e913
Revises: e5f1b9c3a206
Create Date: 2026-11-30

Owner 2026-11-30 (scout plans, N33): the head of recruitment ticks, per assigned game, the
players the scout should watch; the scout's plan and his Excel list exactly these. USER DATA.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f6a2c8d4e913'
down_revision: Union[str, None] = 'e5f1b9c3a206'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fixture_watch",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("fixture_key", sa.String(), nullable=False),
        sa.Column("player_id", sa.BigInteger(), nullable=False),
        sa.Column("added_by", sa.Integer(), nullable=True),
        sa.Column("added_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("fixture_key", "player_id", name="uq_fixture_watch"),
    )
    op.create_index("ix_fixture_watch_key", "fixture_watch", ["fixture_key"])


def downgrade() -> None:
    op.drop_index("ix_fixture_watch_key", table_name="fixture_watch")
    op.drop_table("fixture_watch")
