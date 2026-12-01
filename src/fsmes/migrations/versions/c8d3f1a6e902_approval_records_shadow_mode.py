"""An approval records whether shadow mode was on.

One nullable boolean on `recommended_adjustments`, `approved_in_shadow`,
set when a person approves. The agent writes only a row approved with
shadow mode off. Rows approved before this column existed are left NULL:
unknown, so they are asked for again rather than written.

Down is dropping the column.

Revision ID: c8d3f1a6e902
Revises: b4e9c2a7d815
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c8d3f1a6e902"
down_revision: str | None = "b4e9c2a7d815"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("recommended_adjustments") as batch:
        batch.add_column(sa.Column("approved_in_shadow", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("recommended_adjustments") as batch:
        batch.drop_column("approved_in_shadow")
