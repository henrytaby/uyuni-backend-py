"""add pending asset deletion outbox

Revision ID: 6ed0e09971b2
Revises: 91b73d99d7e1
Create Date: 2026-11-30 22:39:48.788723

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6ed0e09971b2"
down_revision: str | Sequence[str] | None = "91b73d99d7e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the persistent Cloudinary deletion outbox."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()
    public_id_index = "ix_pending_asset_deletion_public_id"
    created_at_index = "ix_pending_asset_deletion_created_at"

    if "pending_asset_deletion" not in tables:
        op.create_table(
            "pending_asset_deletion",
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column("created_by_id", sa.Uuid(), nullable=True),
            sa.Column("updated_by_id", sa.Uuid(), nullable=True),
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("public_id", sa.String(length=255), nullable=False),
            sa.Column("reason", sa.String(length=100), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False),
            sa.Column("last_error", sa.String(length=500), nullable=True),
            sa.ForeignKeyConstraint(["created_by_id"], ["user.id"]),
            sa.ForeignKeyConstraint(["updated_by_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            public_id_index,
            "pending_asset_deletion",
            ["public_id"],
        )
        op.create_index(
            created_at_index,
            "pending_asset_deletion",
            ["created_at"],
        )
        return

    existing_indexes = {
        index["name"]
        for index in sa.inspect(bind).get_indexes("pending_asset_deletion")
    }
    if public_id_index not in existing_indexes:
        op.create_index(
            public_id_index,
            "pending_asset_deletion",
            ["public_id"],
        )
    if created_at_index not in existing_indexes:
        op.create_index(
            created_at_index,
            "pending_asset_deletion",
            ["created_at"],
        )


def downgrade() -> None:
    """Drop the persistent Cloudinary deletion outbox."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "pending_asset_deletion" not in inspector.get_table_names():
        return

    public_id_index = "ix_pending_asset_deletion_public_id"
    created_at_index = "ix_pending_asset_deletion_created_at"
    existing_indexes = {
        index["name"]
        for index in sa.inspect(bind).get_indexes("pending_asset_deletion")
    }
    if public_id_index in existing_indexes:
        op.drop_index(public_id_index, table_name="pending_asset_deletion")
    if created_at_index in existing_indexes:
        op.drop_index(created_at_index, table_name="pending_asset_deletion")
    op.drop_table("pending_asset_deletion")
