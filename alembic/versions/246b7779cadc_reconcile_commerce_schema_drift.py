"""reconcile commerce schema drift

Revision ID: 246b7779cadc
Revises: 8e2b4d6f1a90
Create Date: 2026-12-04 17:46:23.345369

Reconciles the remaining autogenerate drift after excluding GIN trigram
indexes: unmanaged column comments, a missing ``id`` index on
``commerce_product_master_external_link``, its legacy ``ondelete=CASCADE``
foreign key name, and the missing ``created_at`` index on
``pending_asset_deletion``.

SQLite does not support column comments or altering foreign keys, so those
parts are skipped for that dialect. Index creation still applies everywhere.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "246b7779cadc"
down_revision: str | Sequence[str] | None = "8e2b4d6f1a90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_FK = "commerce_product_external_link_product_master_id_fkey"
_CANONICAL_FK = "commerce_product_master_external_link_product_master_id_fkey"


def upgrade() -> None:
    """Align the DB with the models (comments, indexes, FK)."""
    is_pg = op.get_bind().dialect.name == "postgresql"

    if is_pg:
        op.alter_column(
            "commerce_product",
            "published_price",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment=None,
            existing_comment="Precio de venta específico para este lote físico",
            existing_nullable=True,
        )
        op.alter_column(
            "commerce_product",
            "minimum_price",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment=None,
            existing_comment=(
                "Piso mínimo de regateo específico para este lote físico"
            ),
            existing_nullable=True,
        )
        op.alter_column(
            "commerce_product_master_image",
            "is_public",
            existing_type=sa.BOOLEAN(),
            comment=None,
            existing_comment="¿Visible en catálogo público?",
            existing_nullable=False,
            existing_server_default=sa.text("false"),
        )
        op.alter_column(
            "commerce_sale",
            "amount_tendered",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment=None,
            existing_comment="Monto entregado por el cliente en efectivo",
            existing_nullable=True,
        )
        op.alter_column(
            "commerce_sale",
            "change_given",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment=None,
            existing_comment="Cambio o vuelto devuelto al cliente",
            existing_nullable=True,
        )

    op.create_index(
        op.f("ix_commerce_product_master_external_link_id"),
        "commerce_product_master_external_link",
        ["id"],
        unique=False,
        if_not_exists=True,
    )

    if is_pg:
        op.drop_constraint(
            _LEGACY_FK, "commerce_product_master_external_link", type_="foreignkey"
        )
        op.create_foreign_key(
            _CANONICAL_FK,
            "commerce_product_master_external_link",
            "commerce_product_master",
            ["product_master_id"],
            ["id"],
        )

    op.create_index(
        "ix_pending_asset_deletion_created_at",
        "pending_asset_deletion",
        ["created_at"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    """Restore the legacy comments, indexes and cascading FK."""
    is_pg = op.get_bind().dialect.name == "postgresql"

    op.drop_index(
        "ix_pending_asset_deletion_created_at",
        table_name="pending_asset_deletion",
        if_exists=True,
    )

    if is_pg:
        op.drop_constraint(
            _CANONICAL_FK, "commerce_product_master_external_link", type_="foreignkey"
        )
        op.create_foreign_key(
            _LEGACY_FK,
            "commerce_product_master_external_link",
            "commerce_product_master",
            ["product_master_id"],
            ["id"],
            ondelete="CASCADE",
        )

    op.drop_index(
        op.f("ix_commerce_product_master_external_link_id"),
        table_name="commerce_product_master_external_link",
        if_exists=True,
    )

    if is_pg:
        op.alter_column(
            "commerce_sale",
            "change_given",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment="Cambio o vuelto devuelto al cliente",
            existing_nullable=True,
        )
        op.alter_column(
            "commerce_sale",
            "amount_tendered",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment="Monto entregado por el cliente en efectivo",
            existing_nullable=True,
        )
        op.alter_column(
            "commerce_product_master_image",
            "is_public",
            existing_type=sa.BOOLEAN(),
            comment="¿Visible en catálogo público?",
            existing_nullable=False,
            existing_server_default=sa.text("false"),
        )
        op.alter_column(
            "commerce_product",
            "minimum_price",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment="Piso mínimo de regateo específico para este lote físico",
            existing_nullable=True,
        )
        op.alter_column(
            "commerce_product",
            "published_price",
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            comment="Precio de venta específico para este lote físico",
            existing_nullable=True,
        )
