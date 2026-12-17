import uuid
from datetime import datetime

from sqlmodel import DateTime, Field, SQLModel

from app.core.tenancy.constants import DEFAULT_TENANT_ID
from app.util.datetime import get_current_time


class AuditMixin(SQLModel):
    """
    Mixin to add audit fields (created_at, updated_at, created_by_id, updated_by_id)
    to a model.
    """

    created_at: datetime | None = Field(
        default_factory=get_current_time,
        sa_type=DateTime(timezone=False),  # type: ignore
        description="The timestamp when the data was created",
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=False),  # type: ignore
        sa_column_kwargs={"onupdate": get_current_time},
        description="The timestamp when the data was last updated",
    )

    created_by_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="user.id",
        description="The user who created this record",
    )
    updated_by_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="user.id",
        description="The user who last updated this record",
    )


class TenantMixin(SQLModel):
    """Adds a nullable ``tenant_id`` scope column to a *hybrid* model.

    ``tenant_id IS NULL`` means a platform/system row (e.g. base roles,
    pre-auth audit events). Hybrid tables never get ``SET NOT NULL``.
    """

    tenant_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="tenant.id",
        description="Owning tenant (NULL only for hybrid/platform rows)",
    )


class TenantScopedMixin(SQLModel):
    """Adds a mandatory ``tenant_id`` scope column to a *strict* model.

    Etapa 1 is still effectively single-tenant: until the request-scoped
    TenantContext (Etapa 2) is wired, new rows default to the historical
    Tenant #1. The column is already ``NOT NULL`` here so the model matches
    the Contract migration and inserts never violate the DB constraint.
    """

    tenant_id: uuid.UUID = Field(
        default_factory=lambda: DEFAULT_TENANT_ID,
        foreign_key="tenant.id",
        description="Owning tenant (strictly scoped)",
    )
