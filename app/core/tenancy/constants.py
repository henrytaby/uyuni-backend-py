"""Deterministic identifiers for the SaaS tenant bootstrap.

These constants are shared between the Alembic migration that seeds the
founder Plan and the historical Tenant #1 (the current production business)
and the application code that must remain backwards compatible until the
TenantContext (Etapa 2) is wired.
"""

import uuid

#: Fixed UUID for the founder/enterprise plan seeded by the Expand migration.
DEFAULT_PLAN_ID: uuid.UUID = uuid.UUID("00000000-0000-0000-0000-000000000010")

#: Fixed UUID for the historical Tenant #1 (current real business data).
DEFAULT_TENANT_ID: uuid.UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")

#: Fixed UUID for the Tenancy domain module group placeholder (unused yet).
DEFAULT_PLAN_SLUG: str = "founder"


class PaymentState:
    """Allowed values for :attr:`Tenant.payment_state`."""

    ACTIVO = "ACTIVO"
    MOROSO = "MOROSO"
    SUSPENDIDO = "SUSPENDIDO"

    ALL: tuple[str, ...] = (ACTIVO, MOROSO, SUSPENDIDO)
