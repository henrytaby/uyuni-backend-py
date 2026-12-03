from collections.abc import Iterable

import structlog
from sqlmodel import Session, col, func, select

from app.core.storage.cloudinary_service import cloudinary_service
from app.models.pending_asset_deletion import PendingAssetDeletion

logger = structlog.get_logger(__name__)

# Tras estos intentos la fila se considera "abandonada": deja de reintentarse
# y queda disponible para inspección manual (se alerta por log).
MAX_ATTEMPTS = 5


class AssetDeletionService:
    """Gestiona el borrado de assets de Cloudinary con reintentos."""

    def __init__(self, session: Session):
        self.session = session

    def enqueue(self, public_ids: Iterable[str], reason: str = "asset_deleted") -> int:
        unique_ids = list(dict.fromkeys(pid for pid in public_ids if pid))
        if not unique_ids:
            return 0

        existing = set(
            self.session.exec(
                select(PendingAssetDeletion.public_id).where(
                    col(PendingAssetDeletion.public_id).in_(unique_ids)
                )
            ).all()
        )
        queued = 0
        for public_id in unique_ids:
            if public_id in existing:
                continue
            self.session.add(PendingAssetDeletion(public_id=public_id, reason=reason))
            queued += 1
        return queued

    def process_pending(self, limit: int = 100) -> int:
        """Borra assets pendientes con reintentos acotados y transacciones cortas.

        - Excluye filas que superaron ``MAX_ATTEMPTS`` (evita bloqueo de cabeza).
        - Ordena por ``attempts`` y antigüedad para drenar primero lo recuperable.
        - En PostgreSQL usa ``FOR UPDATE SKIP LOCKED`` para workers concurrentes.
        - Confirma por fila: una falla aislada no revierte los borrados exitosos.
        """
        statement = (
            select(PendingAssetDeletion)
            .where(PendingAssetDeletion.attempts < MAX_ATTEMPTS)
            .order_by(
                col(PendingAssetDeletion.attempts).asc(),
                col(PendingAssetDeletion.created_at).asc(),
            )
            .limit(limit)
        )
        if self.session.bind and self.session.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)

        # Copia valores simples antes de cualquier commit: las instancias ORM
        # quedan expiradas tras cada confirmación.
        rows = [
            (row.id, row.public_id, row.attempts)
            for row in self.session.exec(statement).all()
        ]
        if not rows:
            self._log_abandoned_total()
            return 0

        deleted = 0
        for row_id, public_id, attempts in rows:
            try:
                if cloudinary_service.delete_image(public_id):
                    row = self.session.get(PendingAssetDeletion, row_id)
                    if row is not None:
                        self.session.delete(row)
                        deleted += 1
                else:
                    row = self.session.get(PendingAssetDeletion, row_id)
                    if row is None:
                        self.session.commit()
                        continue
                    row.attempts = attempts + 1
                    row.last_error = "Cloudinary no confirmó la eliminación"
                    self.session.add(row)
                    if row.attempts >= MAX_ATTEMPTS:
                        logger.error(
                            "asset_deletion_abandoned",
                            public_id=public_id,
                            attempts=row.attempts,
                        )
                    else:
                        logger.warning(
                            "asset_deletion_pending",
                            public_id=public_id,
                            attempts=row.attempts,
                        )
                self.session.commit()
            except Exception as exc:
                self.session.rollback()
                logger.error(
                    "asset_deletion_row_failed",
                    public_id=public_id,
                    error=str(exc),
                )

        self._log_abandoned_total()
        return deleted

    def _log_abandoned_total(self) -> None:
        """Alerta si quedan assets abandonados que requieren revisión manual."""
        total = self.session.exec(
            select(func.count(col(PendingAssetDeletion.id))).where(
                PendingAssetDeletion.attempts >= MAX_ATTEMPTS
            )
        ).one()
        if total:
            logger.error("asset_deletion_abandoned_total", count=total)
