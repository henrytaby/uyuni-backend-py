"""add direct purchase fields to commerce_product

Revision ID: e4c1a9f3b2d8
Revises: d8f2a4c6b9e1
Create Date: 2026-12-08 16:15:00.000000

Adds optional item-level purchase provenance columns (``purchase_date``,
``supplier_name``, ``supplier_phone``) to ``commerce_product`` for
``SPECIFIC_ITEM`` / ``ON_DEMAND`` batches.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e4c1a9f3b2d8"
down_revision: str | Sequence[str] | None = "d8f2a4c6b9e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "commerce_product",
        sa.Column("purchase_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "commerce_product",
        sa.Column("supplier_name", sa.String(length=150), nullable=True),
    )
    op.add_column(
        "commerce_product",
        sa.Column("supplier_phone", sa.String(length=50), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("commerce_product", "supplier_phone")
    op.drop_column("commerce_product", "supplier_name")
    op.drop_column("commerce_product", "purchase_date")
