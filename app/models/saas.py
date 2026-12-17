import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, List, Optional

from sqlalchemy import JSON, Column, DateTime, UniqueConstraint
from sqlmodel import Field, Relationship

from app.core.tenancy.constants import PaymentState
from app.models.base_model import BaseModel
from app.models.mixins import AuditMixin
from app.util.datetime import get_current_time

if TYPE_CHECKING:
    from app.models.role import Role
    from app.models.user import User


class Plan(BaseModel, AuditMixin, table=True):
    """Commercial subscription tier (global, shared across tenants)."""

    __tablename__ = "plan"

    name: str = Field(max_length=150, description="Commercial tier name")
    slug: str = Field(index=True, unique=True, max_length=80)
    tier_level: int = Field(default=0, description="Higher means a bigger tier")
    max_users: int = Field(default=0, description="-1 means unlimited")
    max_products: int = Field(default=0, description="-1 means unlimited")
    storage_limit_mb: int = Field(default=0, description="-1 means unlimited")
    max_ai_queries_month: int = Field(default=0, description="-1 means unlimited")
    module_access: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON),
        description="Module slugs / flags enabled for this plan",
    )
    price_monthly: float = Field(default=0.0)
    is_active: bool = Field(default=True, index=True)

    # Relationships
    tenants: List["Tenant"] = Relationship(back_populates="plan")


class Tenant(BaseModel, AuditMixin, table=True):
    """A client business (white-label retail/ERP instance)."""

    __tablename__ = "tenant"

    plan_id: uuid.UUID = Field(foreign_key="plan.id", index=True)
    name: str = Field(max_length=200)
    slug: str = Field(index=True, unique=True, max_length=80)
    payment_state: str = Field(
        default=PaymentState.ACTIVO,
        max_length=20,
        index=True,
        description="ACTIVO | MOROSO | SUSPENDIDO",
    )
    subscription_start: date | None = Field(default=None)
    subscription_end: date | None = Field(default=None)
    settings: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON),
        description="Per-tenant configuration overrides",
    )
    is_active: bool = Field(default=True, index=True)

    # Relationships
    plan: Optional["Plan"] = Relationship(back_populates="tenants")
    members: List["TenantUser"] = Relationship(back_populates="tenant")
    invitations: List["TenantInvitation"] = Relationship(back_populates="tenant")


class TenantUser(BaseModel, AuditMixin, table=True):
    """Membership of a global user inside a tenant (strict tenant scope)."""

    __tablename__ = "tenant_user"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_tenant_user_tenant_user"),
    )

    tenant_id: uuid.UUID = Field(foreign_key="tenant.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    is_owner: bool = Field(default=False)
    is_active: bool = Field(default=True, index=True)
    joined_at: datetime | None = Field(
        default_factory=get_current_time,
        sa_column=Column(DateTime(timezone=False), nullable=True),
    )

    # Relationships
    tenant: Optional["Tenant"] = Relationship(back_populates="members")
    user: Optional["User"] = Relationship(
        sa_relationship_kwargs={"foreign_keys": "[TenantUser.user_id]"}
    )


class TenantInvitation(BaseModel, AuditMixin, table=True):
    """Pending invitation for a user to join a tenant (strict tenant scope)."""

    __tablename__ = "tenant_invitation"

    tenant_id: uuid.UUID = Field(foreign_key="tenant.id", index=True)
    email: str = Field(index=True, max_length=255)
    role_id: uuid.UUID | None = Field(default=None, foreign_key="role.id", index=True)
    token_hash: str = Field(index=True, unique=True, max_length=255)
    expires_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True)
    )
    accepted_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True)
    )
    invited_by_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", index=True
    )
    is_active: bool = Field(default=True, index=True)

    # Relationships
    tenant: Optional["Tenant"] = Relationship(back_populates="invitations")
    role: Optional["Role"] = Relationship()
