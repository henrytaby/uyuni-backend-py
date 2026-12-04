"""add commerce sale number sequence counter

Revision ID: 0afa7f5f8c84
Revises: d9856f4c2f35
Create Date: 2026-12-04 13:24:33.312879

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0afa7f5f8c84"
down_revision: str | Sequence[str] | None = "d9856f4c2f35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the atomic sale-number counter used by engines without sequences."""
    context = op.get_context()
    if not context.as_sql:
        tables = sa.inspect(op.get_bind()).get_table_names()
        if "commerce_sale_number_sequence" in tables:
            return

    op.create_table(
        "commerce_sale_number_sequence",
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("last_value", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("name"),
    )


def downgrade() -> None:
    """Drop the sale-number counter table."""
    op.drop_table("commerce_sale_number_sequence")
