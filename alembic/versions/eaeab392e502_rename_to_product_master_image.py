"""rename_to_product_master_image

Revision ID: eaeab392e502
Revises: b3ff00d4f9b4
Create Date: 2026-11-13 19:35:49.070902

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "eaeab392e502"
down_revision: Union[str, Sequence[str], None] = "b3ff00d4f9b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _rename_indexes(prefix_from: str, prefix_to: str) -> None:
    """Rename the legacy image indexes (PostgreSQL only)."""
    suffixes = (
        "id",
        "image_type",
        "is_cover",
        "product_id",
        "product_master_id",
        "public_id",
        "sort_order",
    )
    for suffix in suffixes:
        op.execute(
            f"ALTER INDEX IF EXISTS {prefix_from}_{suffix} "
            f"RENAME TO {prefix_to}_{suffix}"
        )


def upgrade() -> None:
    """Upgrade schema."""
    op.rename_table("commerce_product_image", "commerce_product_master_image")

    if op.get_bind().dialect.name == "postgresql":
        _rename_indexes(
            "ix_commerce_product_image",
            "ix_commerce_product_master_image",
        )


def downgrade() -> None:
    """Downgrade schema."""
    if op.get_bind().dialect.name == "postgresql":
        _rename_indexes(
            "ix_commerce_product_master_image",
            "ix_commerce_product_image",
        )

    op.rename_table("commerce_product_master_image", "commerce_product_image")
