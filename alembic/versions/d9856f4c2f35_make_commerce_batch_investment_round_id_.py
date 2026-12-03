"""make commerce_batch investment_round_id not null

Revision ID: d9856f4c2f35
Revises: 6ed0e09971b2
Create Date: 2026-12-03 11:29:18.727915

"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d9856f4c2f35"
down_revision: str | Sequence[str] | None = "6ed0e09971b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY_ROUND_CODE = "RONDA-LEGACY"
LEGACY_ROUND_NAME = "Ronda Legacy (Lotes sin ronda de origen)"

_round_table = sa.table(
    "commerce_investment_round",
    sa.column("id", sa.Uuid()),
    sa.column("code", sa.String()),
    sa.column("name", sa.String()),
    sa.column("capital_invested", sa.Float()),
    sa.column("currency", sa.String()),
    sa.column("status", sa.String()),
    sa.column("created_at", sa.DateTime()),
)

_batch_table = sa.table(
    "commerce_batch",
    sa.column("investment_round_id", sa.Uuid()),
)


def _get_or_create_legacy_round(bind: sa.Connection) -> uuid.UUID:
    """Resuelve (o crea) la ronda usada para lotes sin ronda de origen."""
    legacy_id = bind.execute(
        sa.select(_round_table.c.id).where(_round_table.c.code == LEGACY_ROUND_CODE)
    ).scalar()
    if legacy_id is not None:
        return legacy_id

    legacy_id = uuid.uuid4()
    bind.execute(
        sa.insert(_round_table).values(
            id=legacy_id,
            code=LEGACY_ROUND_CODE,
            name=LEGACY_ROUND_NAME,
            capital_invested=0.0,
            currency="BOB",
            status="ACTIVE",
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )
    )
    return legacy_id


def upgrade() -> None:
    """Backfill lotes sin ronda y exigir la relación a nivel de BD."""
    bind = op.get_bind()
    legacy_id = _get_or_create_legacy_round(bind)

    bind.execute(
        sa.update(_batch_table)
        .where(_batch_table.c.investment_round_id.is_(None))
        .values(investment_round_id=legacy_id)
    )

    with op.batch_alter_table("commerce_batch") as batch_op:
        batch_op.alter_column(
            "investment_round_id",
            existing_type=sa.Uuid(),
            nullable=False,
        )


def downgrade() -> None:
    """Permitir de nuevo lotes sin ronda (no elimina la ronda legacy)."""
    with op.batch_alter_table("commerce_batch") as batch_op:
        batch_op.alter_column(
            "investment_round_id",
            existing_type=sa.Uuid(),
            nullable=True,
        )
