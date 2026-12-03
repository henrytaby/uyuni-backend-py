from typing import Any, Mapping, Sequence
from uuid import UUID

from sqlmodel import Session, col, func, select

from app.core.exceptions import BadRequestException
from app.core.filters import BaseFilterParams
from app.core.transactions import atomic
from app.modules.commerce.product_masters.models import ProductMaster
from app.modules.commerce.storage_locations.models import StorageLocation
from app.modules.commerce.storage_locations.repository import (
    StorageLocationRepository,
)


class StorageLocationService:
    """Servicio de gestión de ubicaciones físicas de almacenamiento y exhibición."""

    def __init__(self, session: Session):
        self.session = session
        self.repository = StorageLocationRepository(session)

    def create(self, data: StorageLocation) -> StorageLocation:
        return self.repository.create(data)

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> Sequence[StorageLocation]:
        return self.repository.get_all(
            offset=offset,
            limit=limit,
            sort_by=sort_by or "code",
            sort_order=sort_order,
            search=search,
            filters=filters,
        )

    def get_by_id(self, id: UUID) -> StorageLocation | None:
        return self.repository.get_by_id(id)

    def update(self, id: UUID, data: dict[str, Any]) -> StorageLocation | None:
        return self.repository.update(id, data)

    def delete(self, id: UUID) -> bool:
        location = self.repository.get_by_id_for_update(id)
        if not location:
            return False

        label = f"{location.name} ({location.code})"
        masters_count = self.session.exec(
            select(func.count(col(ProductMaster.id))).where(
                ProductMaster.storage_location_id == id
            )
        ).one()

        if masters_count > 0:
            raise BadRequestException(
                detail=(
                    f"No se puede eliminar la ubicación '{label}' porque tiene "
                    f"{masters_count} ficha(s) maestra(s) asociada(s). "
                    "Desvincule o reubique las fichas primero."
                )
            )

        with atomic(
            self.session,
            f"No se puede eliminar la ubicación '{label}' porque tiene "
            "registros dependientes asociados.",
        ):
            return self.repository.delete(id, commit=False)

    def count(
        self,
        search: str | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> int:
        return self.repository.count(search=search, filters=filters)
