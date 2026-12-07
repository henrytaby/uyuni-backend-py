"""set investment round status server default to ACTIVE

Revision ID: 8e2b4d6f1a90
Revises: 4c8a1d92e7f3
Create Date: 2026-12-04 21:46:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8e2b4d6f1a90"
down_revision: str | Sequence[str] | None = "4c8a1d92e7f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _alter_status_default(existing_default: str, new_default: str) -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("commerce_investment_round") as batch_op:
            batch_op.alter_column(
                "status",
                existing_type=sa.String(length=50),
                existing_nullable=False,
                existing_server_default=existing_default,
                server_default=new_default,
            )
        return

    op.alter_column(
        "commerce_investment_round",
        "status",
        existing_type=sa.String(length=50),
        existing_nullable=False,
        existing_server_default=existing_default,
        server_default=new_default,
    )


def upgrade() -> None:
    """Align the DB server default with the canonical uppercase status."""
    _alter_status_default("active", "ACTIVE")


def downgrade() -> None:
    """Restore the legacy lowercase server default."""
    _alter_status_default("ACTIVE", "active")
