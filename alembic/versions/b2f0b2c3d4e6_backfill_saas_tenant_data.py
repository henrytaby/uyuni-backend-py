"""backfill saas tenant/role data (batched, non-blocking)

Revision ID: b2f0b2c3d4e6
Revises: a1f0b2c3d4e5
Create Date: 2026-12-16 00:00:01.000000

Etapa 1 — Migration B (Backfill).

Fills the new columns with real data while keeping writes from the POS
flowing:

* ``role_id`` is resolved from the legacy ``role_slug``.
* ``tenant_id`` is backfilled to Tenant #1 in **batches of 5000 rows**
  (PostgreSQL, using ``ctid``) so no single ``UPDATE`` locks the tables.
* The sales folio counter becomes ``(tenant_id, name)`` keeping ``last_value``.
* ``ANALYZE`` refreshes planner statistics before concurrent index creation.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.tenancy.constants import DEFAULT_TENANT_ID

# revision identifiers, used by Alembic.
revision: str = "b2f0b2c3d4e6"
down_revision: Union[str, Sequence[str], None] = "a1f0b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


STRICT_TENANT_TABLES = [
    "user_role",
    "user_revoked_token",
    "pending_asset_deletion",
    "task",
    "commerce_category",
    "commerce_channel",
    "commerce_storage_location",
    "commerce_investment_round",
    "commerce_batch",
    "commerce_product_master",
    "commerce_product_master_image",
    "commerce_product_master_external_link",
    "commerce_product",
    "commerce_sale_number_sequence",
    "commerce_sale",
    "commerce_sale_item",
]
# Historical logging rows also belong to Tenant #1 (but stay nullable).
BACKFILL_TENANT_TABLES = STRICT_TENANT_TABLES + ["audit_log", "user_log_login"]

BATCH_SIZE = 5000


def _dialect() -> str:
    return op.get_bind().dialect.name


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. role_id backfill from role.slug ------------------------------------
    if dialect == "postgresql":
        op.execute(
            sa.text(
                "UPDATE role_module rm SET role_id = r.id "
                "FROM role r WHERE rm.role_slug = r.slug AND rm.role_id IS NULL"
            )
        )
        op.execute(
            sa.text(
                "UPDATE user_role ur SET role_id = r.id "
                "FROM role r WHERE ur.role_slug = r.slug AND ur.role_id IS NULL"
            )
        )
        # 2. Mark existing global roles as system templates.
        op.execute(sa.text("UPDATE role SET is_system = TRUE WHERE tenant_id IS NULL"))
    else:
        op.execute(
            sa.text(
                "UPDATE role_module SET role_id = ("
                "SELECT r.id FROM role r WHERE r.slug = role_module.role_slug"
                ") WHERE role_id IS NULL"
            )
        )
        op.execute(
            sa.text(
                "UPDATE user_role SET role_id = ("
                "SELECT r.id FROM role r WHERE r.slug = user_role.role_slug"
                ") WHERE role_id IS NULL"
            )
        )
        op.execute(sa.text("UPDATE role SET is_system = 1 WHERE tenant_id IS NULL"))

    # 3. Batched tenant_id backfill to Tenant #1 ----------------------------
    # Each batch must COMMIT and release its row locks before the next one,
    # otherwise the whole migration would hold locks until the end and block
    # concurrent POS writes. ``autocommit_block()`` runs the loop outside the
    # migration transaction (PostgreSQL), committing after every batch.
    if dialect == "postgresql":
        with op.get_context().autocommit_block():
            for table in BACKFILL_TENANT_TABLES:
                _backfill_table_tenant(bind, dialect, table)
    else:
        for table in BACKFILL_TENANT_TABLES:
            _backfill_table_tenant(bind, dialect, table)

    # 4. Migrate the sales folio counter to a composite PK ------------------
    _migrate_sale_number_sequence(bind, dialect)

    # 5. Refresh planner statistics (PostgreSQL only) -----------------------
    if dialect == "postgresql":
        for table in BACKFILL_TENANT_TABLES:
            op.execute(sa.text(f'ANALYZE "{table}"'))
        op.execute(sa.text('ANALYZE "role_module"'))
        op.execute(sa.text('ANALYZE "user_role"'))


def _backfill_table_tenant(bind: sa.Connection, dialect: str, table: str) -> None:
    """Assign Tenant #1 to remaining NULL rows, in bounded batches."""

    if dialect == "postgresql":
        while True:
            result = bind.execute(
                sa.text(
                    f'UPDATE "{table}" SET tenant_id = :tid '
                    f"WHERE tenant_id IS NULL AND ctid IN ("
                    f'SELECT ctid FROM "{table}" WHERE tenant_id IS NULL '
                    f"LIMIT {BATCH_SIZE})"
                ),
                {"tid": str(DEFAULT_TENANT_ID)},
            )
            if not result.rowcount:
                break
    else:
        bind.execute(
            sa.text(f'UPDATE "{table}" SET tenant_id = :tid WHERE tenant_id IS NULL'),
            {"tid": DEFAULT_TENANT_ID.hex},
        )


def _migrate_sale_number_sequence(bind: sa.Connection, dialect: str) -> None:
    """Turn ``commerce_sale_number_sequence`` PK into ``(tenant_id, name)``."""

    if dialect == "postgresql":
        op.execute(
            sa.text(
                "ALTER TABLE commerce_sale_number_sequence "
                "DROP CONSTRAINT commerce_sale_number_sequence_pkey"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE commerce_sale_number_sequence "
                "ALTER COLUMN tenant_id SET NOT NULL"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE commerce_sale_number_sequence "
                "ADD CONSTRAINT commerce_sale_number_sequence_pkey "
                "PRIMARY KEY (tenant_id, name)"
            )
        )
    # SQLite (dev/tests) builds this table from the model with the composite
    # PK already, so no in-place DDL is required here.


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute(
            sa.text(
                "ALTER TABLE commerce_sale_number_sequence "
                "DROP CONSTRAINT commerce_sale_number_sequence_pkey"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE commerce_sale_number_sequence "
                "ADD CONSTRAINT commerce_sale_number_sequence_pkey "
                "PRIMARY KEY (name)"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE commerce_sale_number_sequence "
                "ALTER COLUMN tenant_id DROP NOT NULL"
            )
        )
    # tenant_id values are left in place; the Contract/Expand downgrades
    # remove the columns themselves.
