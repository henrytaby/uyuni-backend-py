"""contract saas schema (indexes CONCURRENTLY, drop role_slug, SET NOT NULL)

Revision ID: c3f0b2c3d4e7
Revises: b2f0b2c3d4e6
Create Date: 2026-12-16 00:00:02.000000

Etapa 1 — Migration C (Indexes + Contract).

* Verifies the backfill completed (0 NULLs) before enforcing ``NOT NULL``.
* Drops the legacy ``role_slug`` FK/columns now that ``role_id`` is populated.
* Replaces the global ``role`` uniqueness with per-tenant partial uniques.
* Creates tenant composite indexes with ``CREATE INDEX CONCURRENTLY`` (inside
  ``autocommit_block()``) so the POS is never blocked.

Commerce business-key uniques (``sale_number``, etc.) are intentionally left
global in Etapa 1; their per-tenant scoping belongs to Etapa 5 and would break
the existing collision-retry semantics in the meantime.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3f0b2c3d4e7"
down_revision: Union[str, Sequence[str], None] = "b2f0b2c3d4e6"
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
# tenant_id FK added NOT VALID in Expand (hybrid + strict).
ALL_TENANT_FK_TABLES = [
    "role",
    "role_module",
    "audit_log",
    "user_log_login",
] + STRICT_TENANT_TABLES

# Composite (tenant_id, <col>) indexes for the strict tables.
TENANT_COMPOSITE_COLUMNS: dict[str, list[str]] = {
    "user_role": ["created_at", "is_active", "created_by_id"],
    "user_revoked_token": ["user_id"],
    "pending_asset_deletion": ["created_at", "created_by_id"],
    "task": ["created_at", "created_by_id"],
    "commerce_category": ["created_at", "created_by_id"],
    "commerce_channel": ["created_at", "is_active", "created_by_id"],
    "commerce_storage_location": ["created_at", "is_active", "created_by_id"],
    "commerce_investment_round": ["created_at", "created_by_id"],
    "commerce_batch": ["created_at", "created_by_id"],
    "commerce_product_master": ["created_at", "is_active", "created_by_id"],
    "commerce_product_master_image": ["created_at", "created_by_id"],
    "commerce_product_master_external_link": ["created_at", "created_by_id"],
    "commerce_product": ["created_at", "created_by_id"],
    "commerce_sale_number_sequence": [],
    "commerce_sale": ["created_at", "created_by_id"],
    "commerce_sale_item": ["created_at", "created_by_id"],
}

# Legacy global unique indexes being replaced by tenant partial uniques.
LEGACY_ROLE_UNIQUE_INDEXES = ["ix_role_slug", "ix_role_name"]


def _dialect() -> str:
    return op.get_bind().dialect.name


def _assert_no_nulls(bind: sa.Connection, table: str, column: str) -> None:
    count = bind.execute(
        sa.text(f'SELECT COUNT(*) FROM "{table}" WHERE {column} IS NULL')
    ).scalar_one()
    if count:
        raise RuntimeError(
            f"Backfill incomplete: {table}.{column} still has {count} NULL rows"
        )


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. Verify backfill completeness before enforcing constraints -----------
    _assert_no_nulls(bind, "role_module", "role_id")
    _assert_no_nulls(bind, "user_role", "role_id")
    for table in STRICT_TENANT_TABLES:
        _assert_no_nulls(bind, table, "tenant_id")

    # 2. Drop the legacy role_slug FK/columns --------------------------------
    if dialect == "postgresql":
        op.drop_constraint("uq_role_module_slugs", "role_module", type_="unique")
        op.drop_column("role_module", "role_slug")
        op.drop_column("user_role", "role_slug")
        op.alter_column("role_module", "role_id", nullable=False)
        op.alter_column("user_role", "role_id", nullable=False)
        op.create_unique_constraint(
            "uq_role_module_roles", "role_module", ["role_id", "module_slug"]
        )
    else:
        with op.batch_alter_table("role_module") as batch:
            batch.drop_constraint("uq_role_module_slugs", type_="unique")
            batch.drop_column("role_slug")
            batch.alter_column("role_id", nullable=False)
            batch.create_unique_constraint(
                "uq_role_module_roles", ["role_id", "module_slug"]
            )
        with op.batch_alter_table("user_role") as batch:
            batch.drop_column("role_slug")
            batch.alter_column("role_id", nullable=False)

    # 3. Enforce NOT NULL on strict tenant_id --------------------------------
    for table in STRICT_TENANT_TABLES:
        if dialect == "postgresql":
            op.alter_column(table, "tenant_id", nullable=False)
        else:
            with op.batch_alter_table(table) as batch:
                batch.alter_column("tenant_id", nullable=False)

    # 4. Validate the NOT VALID FKs (PostgreSQL) -----------------------------
    if dialect == "postgresql":
        for table in ALL_TENANT_FK_TABLES:
            op.execute(
                sa.text(
                    f'ALTER TABLE "{table}" VALIDATE CONSTRAINT fk_{table}_tenant_id'
                )
            )
        op.execute(
            sa.text(
                "ALTER TABLE role_module VALIDATE CONSTRAINT fk_role_module_role_id"
            )
        )
        op.execute(
            sa.text("ALTER TABLE user_role VALIDATE CONSTRAINT fk_user_role_role_id")
        )

    # 5. Restructure role uniqueness and create tenant indexes ---------------
    if dialect == "postgresql":
        # Drop the legacy global unique indexes concurrently so the table is
        # never locked for writes during the switch to per-tenant uniqueness.
        with op.get_context().autocommit_block():
            for index_name in LEGACY_ROLE_UNIQUE_INDEXES:
                op.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{index_name}"')

        with op.get_context().autocommit_block():
            op.execute(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_role_name ON role (name)"
            )
            op.execute(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_role_slug ON role (slug)"
            )
            op.execute(
                "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS "
                "uq_role_system_slug ON role (slug) WHERE tenant_id IS NULL"
            )
            op.execute(
                "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS "
                "uq_role_tenant_slug ON role (tenant_id, slug) "
                "WHERE tenant_id IS NOT NULL"
            )
            for table, columns in TENANT_COMPOSITE_COLUMNS.items():
                for column in columns:
                    index_name = f"ix_{table}_tenant_{column}"
                    direction = " DESC" if column == "created_at" else ""
                    op.execute(
                        f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {index_name} "
                        f'ON "{table}" (tenant_id, {column}{direction})'
                    )
    else:
        for index_name in LEGACY_ROLE_UNIQUE_INDEXES:
            op.execute(sa.text(f'DROP INDEX IF EXISTS "{index_name}"'))
        op.create_index("ix_role_name", "role", ["name"])
        op.create_index("ix_role_slug", "role", ["slug"])
        op.create_index(
            "uq_role_system_slug",
            "role",
            ["slug"],
            unique=True,
            postgresql_where=sa.text("tenant_id IS NULL"),
            sqlite_where=sa.text("tenant_id IS NULL"),
        )
        op.create_index(
            "uq_role_tenant_slug",
            "role",
            ["tenant_id", "slug"],
            unique=True,
            postgresql_where=sa.text("tenant_id IS NOT NULL"),
            sqlite_where=sa.text("tenant_id IS NOT NULL"),
        )
        for table, columns in TENANT_COMPOSITE_COLUMNS.items():
            for column in columns:
                op.create_index(
                    f"ix_{table}_tenant_{column}",
                    table,
                    ["tenant_id", column],
                )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # Drop tenant composite indexes.
    for table, columns in TENANT_COMPOSITE_COLUMNS.items():
        for column in columns:
            index_name = f"ix_{table}_tenant_{column}"
            if dialect == "postgresql":
                with op.get_context().autocommit_block():
                    op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {index_name}")
            else:
                op.drop_index(index_name, table_name=table)

    # Restore legacy role uniqueness (concurrently on PostgreSQL).
    if dialect == "postgresql":
        with op.get_context().autocommit_block():
            for index_name in ["uq_role_system_slug", "uq_role_tenant_slug"]:
                op.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{index_name}"')
            for index_name in LEGACY_ROLE_UNIQUE_INDEXES:
                op.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{index_name}"')
            op.execute(
                "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS ix_role_name "
                "ON role (name)"
            )
            op.execute(
                "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS ix_role_slug "
                "ON role (slug)"
            )
    else:
        for index_name in ["uq_role_system_slug", "uq_role_tenant_slug"]:
            op.execute(sa.text(f'DROP INDEX IF EXISTS "{index_name}"'))
        for index_name in LEGACY_ROLE_UNIQUE_INDEXES:
            op.execute(sa.text(f'DROP INDEX IF EXISTS "{index_name}"'))
        op.create_index("ix_role_name", "role", ["name"], unique=True)
        op.create_index("ix_role_slug", "role", ["slug"], unique=True)

    # Restore role_slug columns and repopulate from role_id.
    op.add_column("role_module", sa.Column("role_slug", sa.String(), nullable=True))
    op.add_column("user_role", sa.Column("role_slug", sa.String(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE role_module SET role_slug = ("
            "SELECT r.slug FROM role r WHERE r.id = role_module.role_id)"
        )
    )
    op.execute(
        sa.text(
            "UPDATE user_role SET role_slug = ("
            "SELECT r.slug FROM role r WHERE r.id = user_role.role_id)"
        )
    )
    if dialect == "postgresql":
        op.drop_constraint("uq_role_module_roles", "role_module", type_="unique")
        op.alter_column("role_module", "role_id", nullable=True)
        op.alter_column("user_role", "role_id", nullable=True)
        op.create_unique_constraint(
            "uq_role_module_slugs", "role_module", ["role_slug", "module_slug"]
        )
        op.create_foreign_key(
            "role_module_role_slug_fkey",
            "role_module",
            "role",
            ["role_slug"],
            ["slug"],
        )
        op.create_foreign_key(
            "user_role_role_slug_fkey",
            "user_role",
            "role",
            ["role_slug"],
            ["slug"],
        )
    else:
        with op.batch_alter_table("role_module") as batch:
            batch.drop_constraint("uq_role_module_roles", type_="unique")
            batch.alter_column("role_id", nullable=True)
            batch.create_unique_constraint(
                "uq_role_module_slugs", ["role_slug", "module_slug"]
            )
            batch.create_foreign_key(
                "role_module_role_slug_fkey", "role", ["role_slug"], ["slug"]
            )
        with op.batch_alter_table("user_role") as batch:
            batch.alter_column("role_id", nullable=True)
            batch.create_foreign_key(
                "user_role_role_slug_fkey", "role", ["role_slug"], ["slug"]
            )

    # Relax the NOT NULL constraints again.
    # commerce_sale_number_sequence.tenant_id stays NOT NULL while it is part
    # of the composite PK; b2f0b2c3d4e6.downgrade() restores PRIMARY KEY (name)
    # and drops NOT NULL there.
    for table in STRICT_TENANT_TABLES:
        if table == "commerce_sale_number_sequence":
            continue
        if dialect == "postgresql":
            op.alter_column(table, "tenant_id", nullable=True)
        else:
            with op.batch_alter_table(table) as batch:
                batch.alter_column("tenant_id", nullable=True)
