from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, computed_field
from sqlmodel import Field, SQLModel

from app.core.filters import (
    BaseFilterParams,
    ListQueryMixin,
    OptBool,
    OptStr,
    PaginatedResponse,
    SortOrder,
)
from app.core.storage.asset_deletion import MAX_ATTEMPTS


class MediaUploadResponse(SQLModel):
    url: str = Field(description="URL pública y segura de la imagen optimizada (HTTPS)")
    public_id: str = Field(
        description="Identificador público del archivo en Cloudinary"
    )
    format: str = Field(description="Formato de la imagen (ej: webp, jpg, png)")
    bytes: int = Field(description="Tamaño del archivo en bytes")
    width: int = Field(description="Ancho de la imagen en píxeles")
    height: int = Field(description="Alto de la imagen en píxeles")

    model_config = ConfigDict(extra="ignore")  # type: ignore


class PendingAssetDeletionFilterParams(BaseFilterParams):
    """Filtros estándar para la cola de borrado pendiente en Cloudinary."""

    reason: OptStr = None
    abandoned: OptBool = None


class PendingAssetDeletionListQuery(ListQueryMixin, PendingAssetDeletionFilterParams):
    """Query params paginados para listar assets pendientes de eliminación."""

    sort_by: OptStr = "created_at"
    sort_order: SortOrder = "desc"


class PendingAssetDeletionRead(BaseModel):
    """Vista de lectura de un registro en ``pending_asset_deletion``."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    public_id: str
    reason: str
    attempts: int
    last_error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @computed_field
    def is_abandoned(self) -> bool:
        return self.attempts >= MAX_ATTEMPTS


class PendingAssetDeletionListResponse(PaginatedResponse[PendingAssetDeletionRead]):
    """Respuesta paginada con métricas de pendientes vs. abandonadas."""

    pending_count: int
    abandoned_count: int


class PendingAssetDeletionProcessResponse(BaseModel):
    """Resultado de la ejecución manual de la cola de eliminación."""

    processed_deleted: int
    remaining_total: int
    remaining_pending: int
    remaining_abandoned: int


class PendingAssetDeletionRetryResponse(BaseModel):
    """Resultado del reintento individual sobre una fila pendiente."""

    deleted: bool
    item: PendingAssetDeletionRead | None = None
