import structlog
from sqlmodel import Session

from app.core.db import engine
from app.core.storage.asset_deletion import AssetDeletionService

logger = structlog.get_logger(__name__)


def main() -> None:
    # El drenaje del outbox confirma una fila por transacción (commit_per_row),
    # por lo que la sesión dedicada es el dueño real de la transacción.
    with Session(engine) as session:
        deleted = AssetDeletionService(session, commit_per_row=True).process_pending(
            limit=500
        )
    logger.info("pending_asset_deletions_processed", deleted=deleted)


if __name__ == "__main__":
    main()
