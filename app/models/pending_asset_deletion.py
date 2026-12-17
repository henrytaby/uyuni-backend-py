from sqlalchemy import Index
from sqlmodel import Field

from app.models.base_model import BaseModel
from app.models.mixins import AuditMixin, TenantScopedMixin


class PendingAssetDeletion(BaseModel, AuditMixin, TenantScopedMixin, table=True):
    """Cola persistente de assets de Cloudinary pendientes de eliminar."""

    __tablename__ = "pending_asset_deletion"
    __table_args__ = (Index("ix_pending_asset_deletion_created_at", "created_at"),)

    public_id: str = Field(
        max_length=255,
        index=True,
        description="Identificador del recurso en Cloudinary",
    )
    reason: str = Field(
        default="asset_deleted",
        max_length=100,
        description="Origen de la solicitud de borrado",
    )
    attempts: int = Field(
        default=0,
        description="Cantidad de intentos de eliminación realizados",
    )
    last_error: str | None = Field(
        default=None,
        max_length=500,
        description="Último error registrado por el procesador",
    )
