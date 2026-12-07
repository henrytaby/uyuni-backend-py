"""drop commerce_storage_location.location_type

Revision ID: c5a1e9b7d2f4
Revises: 403809ec541e
Create Date: 2026-12-07 20:10:00.000000

Removes the unused ``location_type`` classification column and its index from
``commerce_storage_location``. The field only drove optional filtering and had
no business logic tied to it.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5a1e9b7d2f4"
down_revision: str | Sequence[str] | None = "403809ec541e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index(
        "ix_commerce_storage_location_location_type",
        table_name="commerce_storage_location",
        if_exists=True,
    )
    op.drop_column("commerce_storage_location", "location_type")


def downgrade() -> None:
    op.add_column(
        "commerce_storage_location",
        sa.Column(
            "location_type",
            sa.String(length=30),
            nullable=False,
            server_default=sa.text("'OTHER'"),
        ),
    )
    op.create_index(
        "ix_commerce_storage_location_location_type",
        "commerce_storage_location",
        ["location_type"],
        unique=False,
    )
