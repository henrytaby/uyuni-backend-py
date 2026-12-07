"""drop commerce_category.icon

Revision ID: 403809ec541e
Revises: 246b7779cadc
Create Date: 2026-12-07 18:35:00.000000

Removes the free-text ``icon`` (emoji) column from ``commerce_category``.
Category icons are no longer stored as free-form emoji; the catalog label is
now derived from the category name only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "403809ec541e"
down_revision: str | Sequence[str] | None = "246b7779cadc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("commerce_category", "icon")


def downgrade() -> None:
    op.add_column(
        "commerce_category",
        sa.Column(
            "icon",
            sqlmodel.sql.sqltypes.AutoString(length=10),
            nullable=True,
        ),
    )
