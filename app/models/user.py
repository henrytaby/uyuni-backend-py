import uuid
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlmodel import Column, DateTime, Field, Relationship

from app.models.base_model import BaseModel
from app.models.mixins import AuditMixin, TenantMixin, TenantScopedMixin
from app.util.datetime import get_current_time

if TYPE_CHECKING:
    from .role import Role


class User(BaseModel, AuditMixin, table=True):
    __tablename__ = "user"
    # Legacy login identifier. Optional during the transition to email login.
    username: str | None = Field(default=None, index=True, unique=True)
    email: str = Field(index=True, unique=True)
    first_name: str | None = Field(default=None)
    last_name: str | None = Field(default=None)
    is_verified: bool = Field(default=False)
    is_active: bool = Field(default=True)
    is_superuser: bool = Field(default=False)
    is_platform_admin: bool = Field(
        default=False,
        description="Platform-level (cross-tenant) administrator",
    )
    password_hash: str = Field(exclude=True)

    # Profile & Contact Fields
    phone: str | None = Field(default=None, max_length=30)
    avatar_url: str | None = Field(default=None, max_length=500)
    country: str | None = Field(default="BO", max_length=10)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None)
    timezone: str | None = Field(default="America/La_Paz", max_length=50)

    # Security & Analytics
    failed_login_attempts: int = Field(default=0)
    locked_until: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True)
    )
    last_login_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True)
    )
    # Relationship
    user_roles: List["UserRole"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={"foreign_keys": "UserRole.user_id"},
    )

    @property
    def roles(self) -> List["Role"]:
        if not self.user_roles:
            return []
        active_roles: list["Role"] = []
        for ur in self.user_roles:
            if ur.is_active and ur.role and ur.role.is_active:
                active_roles.append(ur.role)
        active_roles.sort(key=lambda r: r.sort_order if r.sort_order is not None else 0)
        return active_roles

    @property
    def role_slugs(self) -> List[str]:
        return [r.slug for r in self.roles if r.slug]


class UserRole(BaseModel, AuditMixin, TenantScopedMixin, table=True):
    __tablename__ = "user_role"
    is_active: bool = Field(default=True)

    # Relationship
    user_id: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    user: Optional["User"] = Relationship(
        back_populates="user_roles",
        sa_relationship_kwargs={"foreign_keys": "[UserRole.user_id]"},
    )

    role_id: uuid.UUID = Field(foreign_key="role.id")
    role: Optional["Role"] = Relationship(back_populates="user_roles")


class UserRevokedToken(BaseModel, TenantScopedMixin, table=True):
    __tablename__ = "user_revoked_token"
    token: str = Field(index=True, unique=True)
    user_id: uuid.UUID = Field(index=True)
    revoked_at: datetime | None = Field(
        default_factory=get_current_time,
        sa_column=Column(DateTime(timezone=False), nullable=True),
        description="The timestamp when the token was Revoked",
    )


class UserLogLogin(BaseModel, TenantMixin, table=True):
    __tablename__ = "user_log_login"
    created_at: datetime | None = Field(
        default_factory=get_current_time,
        sa_column=Column(DateTime(timezone=False), nullable=True),
        description="The timestamp when the log was created",
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=False), onupdate=get_current_time, nullable=True
        ),
        description="The timestamp when the log was last updated",
    )
    user_id: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    username: str | None = Field(
        description="The username used in the login attempt", default=None
    )
    # Security: Password field removed to prevent logging sensitive data

    token: str | None = Field(description="The generated token", default=None)
    token_expiration: datetime | None = Field(
        description="The expiration date and time of the token", default=None
    )
    ip_address: str = Field(
        description="The IP address from where the user is authenticating"
    )
    host_info: str = Field(description="Host information")
    logged_out_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False), nullable=True),
        description="The timestamp when the user logged out",
    )
    is_successful: bool = Field(
        description="Indicates if the login attempt was successful"
    )
