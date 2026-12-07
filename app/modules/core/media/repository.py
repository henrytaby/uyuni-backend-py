from typing import Any

from sqlmodel import Session, col

from app.core.filters import FilterOp
from app.core.repository import BaseRepository
from app.core.storage.asset_deletion import MAX_ATTEMPTS
from app.models.pending_asset_deletion import PendingAssetDeletion


class PendingAssetDeletionRepository(BaseRepository[PendingAssetDeletion]):
    """Repositorio de consulta para la cola de eliminación de assets en Cloudinary."""

    searchable_fields = ["public_id", "reason", "last_error"]
    filter_fields = {
        "reason": FilterOp.EQ,
    }
    sortable_fields = frozenset(
        {"created_at", "updated_at", "attempts", "reason", "public_id"}
    )

    def __init__(self, session: Session):
        super().__init__(session, PendingAssetDeletion)

    @staticmethod
    def build_extra_filters(abandoned: bool | None) -> list[Any]:
        """Construye filtros adicionales compartidos entre listado y conteo."""
        if abandoned is True:
            return [col(PendingAssetDeletion.attempts) >= MAX_ATTEMPTS]
        if abandoned is False:
            return [col(PendingAssetDeletion.attempts) < MAX_ATTEMPTS]
        return []
