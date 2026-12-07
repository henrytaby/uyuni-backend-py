"""drop commerce_storage_location.label

Revision ID: d8f2a4c6b9e1
Revises: c5a1e9b7d2f4
Create Date: 2026-12-07 20:40:00.000000

Removes the redundant ``label`` column from ``commerce_storage_location``. The
selectbox label is now derived from ``name`` and ``code`` in the catalog
provider, matching the other commerce catalog providers.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8f2a4c6b9e1"
down_revision: str | Sequence[str] | None = "c5a1e9b7d2f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("commerce_storage_location", "label")


def downgrade() -> None:
    op.add_column(
        "commerce_storage_location",
        sa.Column(
            "label",
            sa.String(length=200),
            nullable=False,
            server_default=sa.text("''"),
        ),
    )
