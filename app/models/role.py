import uuid
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Index, text
from sqlmodel import Field, Relationship, UniqueConstraint

from app.models.base_model import BaseModel
from app.models.mixins import AuditMixin, TenantMixin

if TYPE_CHECKING:
    from .module import Module
    from .user import UserRole


class RoleModule(BaseModel, AuditMixin, TenantMixin, table=True):
    __tablename__ = "role_module"
    __table_args__ = (
        UniqueConstraint("role_id", "module_slug", name="uq_role_module_roles"),
    )
    description: str | None = Field(default=None)
    is_active: bool = Field(default=True)

    can_create: bool = Field(default=False)
    # can_read: bool = Field(default=False)
    can_update: bool = Field(default=False)
    can_delete: bool = Field(default=False)
    scope_all: bool = Field(
        default=False,
        description="If True, user can see all data. If False, only own data.",
    )

    # Relationship
    role_id: uuid.UUID = Field(foreign_key="role.id")
    role: Optional["Role"] = Relationship(back_populates="role_modules")

    module_slug: str | None = Field(default=None, foreign_key="module.slug")
    module: Optional["Module"] = Relationship(back_populates="role_modules")


class Role(BaseModel, AuditMixin, TenantMixin, table=True):
    __tablename__ = "role"
    __table_args__ = (
        # System roles (tenant_id NULL) keep a globally unique slug.
        Index(
            "uq_role_system_slug",
            "slug",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
            sqlite_where=text("tenant_id IS NULL"),
        ),
        # Custom roles (tenant_id set) are unique per tenant only.
        Index(
            "uq_role_tenant_slug",
            "tenant_id",
            "slug",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL"),
            sqlite_where=text("tenant_id IS NOT NULL"),
        ),
    )

    name: str = Field(index=True)
    slug: str = Field(index=True)
    description: str | None = Field(default=None)
    is_active: bool = Field(default=True)
    is_system: bool = Field(
        default=False,
        description="True for platform template roles (tenant_id IS NULL)",
    )
    icon: str | None = Field(default=None)
    sort_order: int | None = Field(default=None)

    # Relationship
    role_modules: List["RoleModule"] = Relationship(back_populates="role")
    user_roles: List["UserRole"] = Relationship(back_populates="role")
