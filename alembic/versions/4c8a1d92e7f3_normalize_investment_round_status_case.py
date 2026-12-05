"""normalize investment round status case

Revision ID: 4c8a1d92e7f3
Revises: 0afa7f5f8c84
Create Date: 2026-12-04 21:25:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4c8a1d92e7f3"
down_revision: str | Sequence[str] | None = "0afa7f5f8c84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE commerce_investment_round SET status = 'ACTIVE' WHERE status = 'active'"
    )


def downgrade() -> None:
    """No-op: case normalization is irreversible and cannot be re-derived.

    After this migration ships, ``recalculate_round`` writes canonical
    ``ACTIVE`` for legitimate rows, so it is impossible to distinguish rows
    normalized here from rows written by the application. Reverting them to
    lowercase ``active`` would produce values outside ``RoundFinancialStatus``,
    so the downgrade intentionally leaves the data untouched.
    """
