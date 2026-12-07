"""player_injuries.scraped_on: the day Transfermarkt was scraped

Revision ID: c4d8e2a6f310
Revises: a7c3e1f5b902
Create Date: 2026-12-07

Owner 2026-12-07 (N53): the report form shows the date of the last injury scrape. `created_at`
is the LOAD time and every reload of the same file moves it, so the scrape date is stored on its
own. The rows already held come from the scrape of 24 Aug 2026 (the date of injuries.csv on the
Mac, where the scrape runs); hand-entered rows have no scrape date.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c4d8e2a6f310'
down_revision: Union[str, None] = 'a7c3e1f5b902'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("player_injuries", sa.Column("scraped_on", sa.Date(), nullable=True))
    op.execute("UPDATE player_injuries SET scraped_on = DATE '2026-08-24' "
               "WHERE source = 'transfermarkt' AND scraped_on IS NULL")


def downgrade() -> None:
    op.drop_column("player_injuries", "scraped_on")
