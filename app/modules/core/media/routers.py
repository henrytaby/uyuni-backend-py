from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile

from app.auth.permissions import require_superuser
from app.auth.utils import get_current_user
from app.core.db import SessionDep
from app.core.exceptions import BadRequestException
from app.core.storage.asset_deletion import AssetDeletionService
from app.core.storage.cloudinary_service import cloudinary_service
from app.models.user import User
from app.modules.core.media.repository import PendingAssetDeletionRepository
from app.modules.core.media.schemas import (
    MediaUploadResponse,
    PendingAssetDeletionListQuery,
    PendingAssetDeletionListResponse,
    PendingAssetDeletionProcessResponse,
    PendingAssetDeletionRead,
    PendingAssetDeletionRetryResponse,
)

router = APIRouter(prefix="/media", tags=["Media / Storage"])

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


@router.post(
    "/upload",
    response_model=MediaUploadResponse,
    summary="Subir imagen a Cloudinary (Avatares / Catálogo)",
    description=(
        "Sube y optimiza una imagen a Cloudinary. Soporta carpetas: avatars, products, "
        "categories, general. Convierte y sirve automáticamente en WebP "
        "con compresión inteligente."
    ),
)
async def upload_image(
    file: UploadFile = File(
        ..., description="Archivo de imagen (JPG, PNG, WEBP, GIF, máx 5MB)"
    ),
    folder: Literal["avatars", "products", "categories", "general"] = Query(
        default="avatars",
        description="Carpeta de destino en Cloudinary",
    ),
    current_user: User = Depends(get_current_user),
):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise BadRequestException(
            detail=(
                f"Tipo de archivo no permitido: {file.content_type}. "
                "Formatos permitidos: JPG, PNG, WEBP, GIF."
            )
        )

    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        raise BadRequestException(
            detail="El archivo excede el tamaño máximo permitido de 5 MB."
        )

    if len(file_bytes) == 0:
        raise BadRequestException(detail="El archivo está vacío.")

    result = cloudinary_service.upload_image(
        file_bytes=file_bytes,
        filename=file.filename,
        folder=folder,
    )
    return result


@router.get(
    "/pending-deletions",
    response_model=PendingAssetDeletionListResponse,
    summary="Listar cola de assets pendientes de eliminación en Cloudinary",
)
def list_pending_asset_deletions(
    session: SessionDep,
    query: Annotated[PendingAssetDeletionListQuery, Query()],
    _: User = Depends(require_superuser),
):
    repo = PendingAssetDeletionRepository(session)
    extra_filters = repo.build_extra_filters(query.abandoned)
    rows = repo.get_all(
        offset=query.offset,
        limit=query.limit,
        sort_by=query.sort_by,
        sort_order=query.sort_order,
        search=query.search,
        extra_filters=extra_filters,
        filters=query,
    )
    total = repo.count(
        search=query.search,
        extra_filters=extra_filters,
        filters=query,
    )
    summary = AssetDeletionService(session).summary()
    return PendingAssetDeletionListResponse(
        items=[PendingAssetDeletionRead.model_validate(row) for row in rows],
        total=total,
        pending_count=summary["pending"],
        abandoned_count=summary["abandoned"],
        offset=query.offset,
        limit=query.limit,
    )


@router.post(
    "/pending-deletions/process",
    response_model=PendingAssetDeletionProcessResponse,
    summary="Procesar cola de assets pendientes de eliminación en Cloudinary",
)
def process_pending_asset_deletions_endpoint(
    session: SessionDep,
    limit: int = Query(default=100, ge=1, le=500),
    include_abandoned: bool = Query(
        default=False,
        description=(
            "Si es True, también reintenta registros que superaron el límite."
        ),
    ),
    _: User = Depends(require_superuser),
):
    service = AssetDeletionService(session)
    deleted = service.process_pending(limit=limit, include_abandoned=include_abandoned)
    summary = service.summary()
    return PendingAssetDeletionProcessResponse(
        processed_deleted=deleted,
        remaining_total=summary["total"],
        remaining_pending=summary["pending"],
        remaining_abandoned=summary["abandoned"],
    )


@router.post(
    "/pending-deletions/{id}/retry",
    response_model=PendingAssetDeletionRetryResponse,
    summary="Reintentar eliminación de un asset específico en Cloudinary",
)
def retry_pending_asset_deletion(
    id: UUID,
    session: SessionDep,
    _: User = Depends(require_superuser),
):
    deleted, updated_row = AssetDeletionService(session).retry_row(id)
    return PendingAssetDeletionRetryResponse(
        deleted=deleted,
        item=(
            PendingAssetDeletionRead.model_validate(updated_row)
            if updated_row is not None
            else None
        ),
    )


@router.delete(
    "/pending-deletions/{id}",
    summary="Descartar manualmente un registro de la cola de eliminación",
)
def discard_pending_asset_deletion(
    id: UUID,
    session: SessionDep,
    _: User = Depends(require_superuser),
):
    AssetDeletionService(session).discard_row(id)
    return {"message": "Registro descartado de la cola de eliminación"}
