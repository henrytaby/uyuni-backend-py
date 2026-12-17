from collections.abc import Iterable, Sequence
from uuid import UUID

import structlog
from fastapi import BackgroundTasks
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, func, select

from app.core import db
from app.core.exceptions import NotFoundException
from app.core.storage.cloudinary_service import cloudinary_service
from app.models.pending_asset_deletion import PendingAssetDeletion

logger = structlog.get_logger(__name__)

# Tras estos intentos la fila se considera "abandonada": deja de reintentarse
# automáticamente y queda disponible para inspección manual (se alerta por log).
MAX_ATTEMPTS = 5


_ENQUEUED_TRACKING_KEY = "_enqueued_asset_public_ids"


class AssetDeletionService:
    """Gestiona el borrado de assets de Cloudinary con reintentos.

    ``commit_per_row`` distingue dos modos:

    - ``False`` (por defecto): la instancia opera sobre la ``Session`` de un
      request HTTP gestionada por el ``UnitOfWork``. Nunca debe hacer
      ``commit()``/``rollback()`` porque rompería la transacción única del
      request (y en PostgreSQL borraría ``SET LOCAL app.tenant_id``). Aquí solo
      se hace ``flush()``.
    - ``True``: la instancia opera sobre una sesión **dedicada** (BackgroundTasks
      o CLI) donde el commit por fila es intencional para liberar locks y hacer
      durable el progreso del drenaje.
    """

    def __init__(self, session: Session, *, commit_per_row: bool = False):
        self.session = session
        self.commit_per_row = commit_per_row

    @staticmethod
    def reset_enqueued_tracking(session: Session) -> None:
        """Limpia el tracking temporal de public_ids encolados en la sesión."""
        session.info.pop(_ENQUEUED_TRACKING_KEY, None)

    @staticmethod
    def consume_enqueued_ids(session: Session) -> list[str]:
        """Retorna y limpia los public_ids únicos encolados durante la operación."""
        tracked = session.info.pop(_ENQUEUED_TRACKING_KEY, None)
        if not tracked:
            return []
        return list(dict.fromkeys(tracked))

    def enqueue(self, public_ids: Iterable[str], reason: str = "asset_deleted") -> int:
        unique_ids = list(dict.fromkeys(pid for pid in public_ids if pid))
        if not unique_ids:
            return 0

        tracked = self.session.info.setdefault(_ENQUEUED_TRACKING_KEY, [])
        tracked.extend(unique_ids)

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

    def process_pending(
        self,
        limit: int = 100,
        *,
        include_abandoned: bool = False,
        public_ids: Sequence[str] | None = None,
    ) -> int:
        """Borra assets pendientes de a una fila por transacción.

        - Salvo que ``include_abandoned=True``, excluye filas que superaron
          ``MAX_ATTEMPTS`` (evita bloqueo de cabeza).
        - Si ``public_ids`` se especifica, procesa únicamente esos assets.
        - Toma y bloquea 1 fila por transacción (``FOR UPDATE SKIP LOCKED LIMIT 1``)
          para que cada commit no libere locks pendientes frente a otros workers.
        """
        target_ids: list[str] | None = None
        if public_ids is not None:
            target_ids = list(dict.fromkeys(pid for pid in public_ids if pid))
            if not target_ids:
                return 0

        seen_ids: set[UUID] = set()
        deleted = 0
        processed = 0
        is_postgres = bool(
            self.session.bind and self.session.bind.dialect.name == "postgresql"
        )

        while processed < limit:
            statement = select(PendingAssetDeletion)
            if not include_abandoned:
                statement = statement.where(
                    PendingAssetDeletion.attempts < MAX_ATTEMPTS
                )
            if target_ids is not None:
                statement = statement.where(
                    col(PendingAssetDeletion.public_id).in_(target_ids)
                )
            if seen_ids:
                statement = statement.where(
                    col(PendingAssetDeletion.id).notin_(seen_ids)
                )

            statement = statement.order_by(
                col(PendingAssetDeletion.attempts).asc(),
                col(PendingAssetDeletion.created_at).asc(),
            ).limit(1)

            if is_postgres:
                statement = statement.with_for_update(skip_locked=True)

            row = self.session.exec(statement).first()
            if row is None:
                break

            row_id, public_id, attempts = row.id, row.public_id, row.attempts
            seen_ids.add(row_id)
            processed += 1
            if self._try_delete_row(row_id, public_id, attempts):
                deleted += 1

        self._log_abandoned_total()
        return deleted

    def retry_row(self, row_id: UUID) -> tuple[bool, PendingAssetDeletion | None]:
        """Reintenta el borrado en Cloudinary para una fila específica."""
        row = self.session.get(PendingAssetDeletion, row_id)
        if row is None:
            raise NotFoundException(
                detail="Registro de eliminación pendiente no encontrado"
            )

        if self._try_delete_row(row.id, row.public_id, row.attempts):
            return True, None

        return False, self.session.get(PendingAssetDeletion, row_id)

    def discard_row(self, row_id: UUID) -> None:
        """Descarta manualmente una fila de la cola sin invocar a Cloudinary.

        No hace ``commit()`` sobre la sesión del request: el ``UnitOfWork`` es
        el único dueño de la transacción. Solo ``flush()`` (y ``commit`` por
        fila únicamente si la instancia opera en modo dedicado).
        """
        row = self.session.get(PendingAssetDeletion, row_id)
        if row is None:
            raise NotFoundException(
                detail="Registro de eliminación pendiente no encontrado"
            )
        self.session.delete(row)
        if self.commit_per_row:
            self.session.commit()
        else:
            self.session.flush()

    def summary(self) -> dict[str, int]:
        """Retorna el conteo total, recuperables pendientes y abandonadas."""
        pending = int(
            self.session.exec(
                select(func.count(col(PendingAssetDeletion.id))).where(
                    PendingAssetDeletion.attempts < MAX_ATTEMPTS
                )
            ).one()
        )
        abandoned = int(
            self.session.exec(
                select(func.count(col(PendingAssetDeletion.id))).where(
                    PendingAssetDeletion.attempts >= MAX_ATTEMPTS
                )
            ).one()
        )
        return {
            "total": pending + abandoned,
            "pending": pending,
            "abandoned": abandoned,
        }

    def _try_delete_row(self, row_id: UUID, public_id: str, attempts: int) -> bool:
        if self.commit_per_row:
            return self._try_delete_row_committed(row_id, public_id, attempts)
        return self._try_delete_row_transactional(row_id, public_id, attempts)

    def _try_delete_row_transactional(
        self, row_id: UUID, public_id: str, attempts: int
    ) -> bool:
        """Modo request: solo ``flush()``; la transacción pertenece a la UoW.

        Un fallo de red de Cloudinary se registra como intento fallido (sin
        abortar el request). Un fallo de base de datos se propaga para que el
        ``UnitOfWork`` haga rollback atómico de todo el request.
        """
        deleted = self._delete_cloudinary(public_id)
        outcome = self._apply_delete_outcome(
            row_id, public_id, attempts, deleted=deleted
        )
        self.session.flush()
        return outcome

    def _try_delete_row_committed(
        self, row_id: UUID, public_id: str, attempts: int
    ) -> bool:
        """Modo dedicado (worker/CLI): commit por fila para liberar locks."""
        try:
            deleted = cloudinary_service.delete_image(public_id)
            outcome = self._apply_delete_outcome(
                row_id, public_id, attempts, deleted=deleted
            )
            self.session.commit()
            return outcome
        except Exception as exc:
            self.session.rollback()
            logger.error(
                "asset_deletion_row_failed",
                public_id=public_id,
                error=str(exc),
            )
            return False

    def _delete_cloudinary(self, public_id: str) -> bool:
        """Invoca Cloudinary tratando un fallo de red como "no confirmado"."""
        try:
            return bool(cloudinary_service.delete_image(public_id))
        except Exception as exc:
            logger.error(
                "asset_deletion_row_failed",
                public_id=public_id,
                error=str(exc),
            )
            return False

    def _apply_delete_outcome(
        self, row_id: UUID, public_id: str, attempts: int, *, deleted: bool
    ) -> bool:
        """Aplica la regla de negocio de una fila procesada.

        - ``deleted=True``: elimina la fila de la cola (pendiente confirmado).
        - ``deleted=False``: incrementa ``attempts``, guarda ``last_error`` y
          alerta si la fila quedó abandonada.
        """
        row = self.session.get(PendingAssetDeletion, row_id)
        if row is None:
            return False

        if deleted:
            self.session.delete(row)
            return True

        row.attempts = attempts + 1
        row.last_error = "Cloudinary no confirmó la eliminación"
        self.session.add(row)
        self._log_row_failure(public_id, row.attempts)
        return False

    @staticmethod
    def _log_row_failure(public_id: str, attempts: int) -> None:
        if attempts >= MAX_ATTEMPTS:
            logger.error(
                "asset_deletion_abandoned",
                public_id=public_id,
                attempts=attempts,
            )
        else:
            logger.warning(
                "asset_deletion_pending",
                public_id=public_id,
                attempts=attempts,
            )

    def _log_abandoned_total(self) -> None:
        """Alerta si quedan assets abandonados que requieren revisión manual."""
        total = self.session.exec(
            select(func.count(col(PendingAssetDeletion.id))).where(
                PendingAssetDeletion.attempts >= MAX_ATTEMPTS
            )
        ).one()
        if total:
            logger.error("asset_deletion_abandoned_total", count=total)


def process_pending_asset_deletions(
    limit: int = 100,
    *,
    public_ids: Sequence[str] | None = None,
    bind: Engine | None = None,
) -> int:
    """Drena la cola de borrado en una sesión independiente (BackgroundTasks / CLI)."""
    target_engine = bind or db.engine
    effective_limit = len(public_ids) if public_ids is not None else limit
    if effective_limit <= 0:
        return 0
    try:
        with Session(target_engine) as session:
            deleted = AssetDeletionService(
                session, commit_per_row=True
            ).process_pending(
                limit=effective_limit,
                public_ids=public_ids,
            )
        if deleted:
            logger.info("pending_asset_deletions_processed", deleted=deleted)
        return deleted
    except Exception as exc:
        logger.error("pending_asset_deletions_background_failed", error=str(exc))
        return 0


def schedule_enqueued_asset_deletions(
    background_tasks: BackgroundTasks, session: Session
) -> None:
    """Agenda el borrado en Cloudinary solo para los public_ids del request actual."""
    public_ids = AssetDeletionService.consume_enqueued_ids(session)
    if public_ids:
        background_tasks.add_task(
            process_pending_asset_deletions, public_ids=public_ids
        )
