"""expand saas schema (plan/tenant/tenant_user/tenant_invitation + tenant_id/role_id)

Revision ID: a1f0b2c3d4e5
Revises: e4c1a9f3b2d8
Create Date: 2026-12-16 00:00:00.000000

Etapa 1 — Migration A (Expand).

Purely additive and fast: creates the SaaS tables, seeds the founder Plan and
the historical Tenant #1, populates ``tenant_user`` for existing users, and
adds nullable ``tenant_id`` / ``role_id`` columns. No data is deleted and no
long locks are taken; FK constraints on existing tables are added as
``NOT VALID`` (PostgreSQL) and validated later in the Contract migration.
"""

import uuid
from datetime import date, datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.tenancy.constants import (
    DEFAULT_PLAN_ID,
    DEFAULT_PLAN_SLUG,
    DEFAULT_TENANT_ID,
)

# revision identifiers, used by Alembic.
revision: str = "a1f0b2c3d4e5"
down_revision: Union[str, Sequence[str], None] = "e4c1a9f3b2d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# --- Scope maps (must match app/core/tenancy/models_registry.py) -------------
HYBRID_TENANT_TABLES = ["role", "role_module", "audit_log", "user_log_login"]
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
ALL_TENANT_ID_TABLES = HYBRID_TENANT_TABLES + STRICT_TENANT_TABLES


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _dialect() -> str:
    return op.get_bind().dialect.name


def upgrade() -> None:
    dialect = _dialect()

    # 1. New SaaS tables -----------------------------------------------------
    op.create_table(
        "plan",
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("tier_level", sa.Integer(), nullable=False),
        sa.Column("max_users", sa.Integer(), nullable=False),
        sa.Column("max_products", sa.Integer(), nullable=False),
        sa.Column("storage_limit_mb", sa.Integer(), nullable=False),
        sa.Column("max_ai_queries_month", sa.Integer(), nullable=False),
        sa.Column("module_access", sa.JSON(), nullable=True),
        sa.Column("price_monthly", sa.Float(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_slug", "plan", ["slug"], unique=True)
    op.create_index("ix_plan_is_active", "plan", ["is_active"], unique=False)

    op.create_table(
        "tenant",
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("payment_state", sa.String(length=20), nullable=False),
        sa.Column("subscription_start", sa.Date(), nullable=True),
        sa.Column("subscription_end", sa.Date(), nullable=True),
        sa.Column("settings", sa.JSON(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["plan.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tenant_slug", "tenant", ["slug"], unique=True)
    op.create_index("ix_tenant_plan_id", "tenant", ["plan_id"], unique=False)
    op.create_index(
        "ix_tenant_payment_state", "tenant", ["payment_state"], unique=False
    )
    op.create_index("ix_tenant_is_active", "tenant", ["is_active"], unique=False)

    op.create_table(
        "tenant_user",
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("is_owner", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("joined_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_user_tenant_user"),
    )
    op.create_index(
        "ix_tenant_user_tenant_id", "tenant_user", ["tenant_id"], unique=False
    )
    op.create_index("ix_tenant_user_user_id", "tenant_user", ["user_id"], unique=False)
    op.create_index(
        "ix_tenant_user_is_active", "tenant_user", ["is_active"], unique=False
    )

    op.create_table(
        "tenant_invitation",
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("invited_by_id", sa.Uuid(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"]),
        sa.ForeignKeyConstraint(["role_id"], ["role.id"]),
        sa.ForeignKeyConstraint(["invited_by_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tenant_invitation_tenant_id", "tenant_invitation", ["tenant_id"]
    )
    op.create_index(
        "ix_tenant_invitation_email", "tenant_invitation", ["email"], unique=False
    )
    op.create_index(
        "ix_tenant_invitation_token_hash",
        "tenant_invitation",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_tenant_invitation_role_id", "tenant_invitation", ["role_id"], unique=False
    )

    # 2. Evolve the existing `user` and `role` tables ------------------------
    op.add_column(
        "user",
        sa.Column(
            "is_platform_admin",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    # Drop the bootstrap server_default now that existing rows are populated so
    # the final schema matches the model (which only declares a Python default).
    # username becomes legacy/optional (email login arrives in Etapa 3).
    if dialect == "postgresql":
        op.alter_column("user", "is_platform_admin", server_default=None)
        op.alter_column("user", "username", existing_type=sa.String(), nullable=True)
    else:
        with op.batch_alter_table("user") as batch:
            batch.alter_column("is_platform_admin", server_default=None)
            batch.alter_column("username", existing_type=sa.String(), nullable=True)

    op.add_column(
        "role",
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    if dialect == "postgresql":
        op.alter_column("role", "is_system", server_default=None)
    else:
        with op.batch_alter_table("role") as batch:
            batch.alter_column("is_system", server_default=None)

    # 3. Add nullable tenant_id to the 20 tenant-bearing tables --------------
    for table in ALL_TENANT_ID_TABLES:
        op.add_column(table, sa.Column("tenant_id", sa.Uuid(), nullable=True))

    # 4. Add nullable role_id (FK role.id) to role_module / user_role --------
    op.add_column("role_module", sa.Column("role_id", sa.Uuid(), nullable=True))
    op.add_column("user_role", sa.Column("role_id", sa.Uuid(), nullable=True))

    # 5. Seed founder Plan + Tenant #1 and populate tenant_user -------------
    bind = op.get_bind()
    _seed_plan_and_tenant(bind)

    # 6. PostgreSQL: add FK constraints as NOT VALID (no full scan) ----------
    if dialect == "postgresql":
        for table in ALL_TENANT_ID_TABLES:
            op.execute(
                sa.text(
                    f'ALTER TABLE "{table}" ADD CONSTRAINT '
                    f"fk_{table}_tenant_id FOREIGN KEY (tenant_id) "
                    f"REFERENCES tenant(id) NOT VALID"
                )
            )
        op.execute(
            sa.text(
                "ALTER TABLE role_module ADD CONSTRAINT "
                "fk_role_module_role_id FOREIGN KEY (role_id) "
                "REFERENCES role(id) NOT VALID"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE user_role ADD CONSTRAINT "
                "fk_user_role_role_id FOREIGN KEY (role_id) "
                "REFERENCES role(id) NOT VALID"
            )
        )


def _seed_plan_and_tenant(bind: sa.Connection) -> None:
    """Insert the founder plan and Tenant #1, then populate memberships."""

    now = _now()

    plan_tbl = sa.table(
        "plan",
        sa.column("id", sa.Uuid()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
        sa.column("created_by_id", sa.Uuid()),
        sa.column("updated_by_id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("slug", sa.String()),
        sa.column("tier_level", sa.Integer()),
        sa.column("max_users", sa.Integer()),
        sa.column("max_products", sa.Integer()),
        sa.column("storage_limit_mb", sa.Integer()),
        sa.column("max_ai_queries_month", sa.Integer()),
        sa.column("module_access", sa.JSON()),
        sa.column("price_monthly", sa.Float()),
        sa.column("is_active", sa.Boolean()),
    )

    existing_plan = bind.execute(
        sa.text("SELECT 1 FROM plan WHERE id = :id"), {"id": DEFAULT_PLAN_ID.hex}
    ).first()
    if not existing_plan:
        bind.execute(
            plan_tbl.insert().values(
                id=DEFAULT_PLAN_ID,
                created_at=now,
                updated_at=now,
                name="Enterprise / Founder",
                slug=DEFAULT_PLAN_SLUG,
                tier_level=100,
                max_users=-1,
                max_products=-1,
                storage_limit_mb=-1,
                max_ai_queries_month=-1,
                module_access={"all": True},
                price_monthly=0.0,
                is_active=True,
            )
        )

    tenant_tbl = sa.table(
        "tenant",
        sa.column("id", sa.Uuid()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
        sa.column("created_by_id", sa.Uuid()),
        sa.column("updated_by_id", sa.Uuid()),
        sa.column("plan_id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("slug", sa.String()),
        sa.column("payment_state", sa.String()),
        sa.column("subscription_start", sa.Date()),
        sa.column("subscription_end", sa.Date()),
        sa.column("settings", sa.JSON()),
        sa.column("is_active", sa.Boolean()),
    )
    existing_tenant = bind.execute(
        sa.text("SELECT 1 FROM tenant WHERE id = :id"), {"id": DEFAULT_TENANT_ID.hex}
    ).first()
    if not existing_tenant:
        bind.execute(
            tenant_tbl.insert().values(
                id=DEFAULT_TENANT_ID,
                created_at=now,
                updated_at=now,
                plan_id=DEFAULT_PLAN_ID,
                name="Uyuni (Founder)",
                slug="uyuni",
                payment_state="ACTIVO",
                subscription_start=date.today(),
                subscription_end=None,
                settings={},
                is_active=True,
            )
        )

    # Populate memberships for every existing user (idempotent).
    user_tbl = sa.table(
        "user",
        sa.column("id", sa.Uuid()),
        sa.column("username", sa.String()),
        sa.column("is_superuser", sa.Boolean()),
    )
    tenant_user_tbl = sa.table(
        "tenant_user",
        sa.column("id", sa.Uuid()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
        sa.column("tenant_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("is_owner", sa.Boolean()),
        sa.column("is_active", sa.Boolean()),
        sa.column("joined_at", sa.DateTime()),
    )
    users = bind.execute(
        sa.select(user_tbl.c.id, user_tbl.c.username, user_tbl.c.is_superuser)
    ).fetchall()
    for row in users:
        already = bind.execute(
            sa.text(
                "SELECT 1 FROM tenant_user WHERE tenant_id = :tid AND user_id = :uid"
            ),
            {"tid": DEFAULT_TENANT_ID.hex, "uid": row.id.hex},
        ).first()
        if already:
            continue
        is_owner = bool(row.is_superuser) or row.username == "admin"
        bind.execute(
            tenant_user_tbl.insert().values(
                id=uuid.uuid7(),  # type: ignore[attr-defined]
                created_at=now,
                updated_at=now,
                tenant_id=DEFAULT_TENANT_ID,
                user_id=row.id,
                is_owner=is_owner,
                is_active=True,
                joined_at=now,
            )
        )


def downgrade() -> None:
    dialect = _dialect()

    if dialect == "postgresql":
        for table in ALL_TENANT_ID_TABLES:
            op.execute(
                sa.text(
                    f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS '
                    f"fk_{table}_tenant_id"
                )
            )
        op.execute(
            sa.text(
                "ALTER TABLE role_module DROP CONSTRAINT IF EXISTS "
                "fk_role_module_role_id"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE user_role DROP CONSTRAINT IF EXISTS fk_user_role_role_id"
            )
        )

    op.drop_column("user_role", "role_id")
    op.drop_column("role_module", "role_id")

    for table in ALL_TENANT_ID_TABLES:
        op.drop_column(table, "tenant_id")

    op.drop_column("role", "is_system")

    if dialect == "postgresql":
        op.alter_column("user", "username", existing_type=sa.String(), nullable=False)
    else:
        with op.batch_alter_table("user") as batch:
            batch.alter_column("username", existing_type=sa.String(), nullable=False)
    op.drop_column("user", "is_platform_admin")

    op.drop_table("tenant_invitation")
    op.drop_table("tenant_user")
    op.drop_table("tenant")
    op.drop_table("plan")
