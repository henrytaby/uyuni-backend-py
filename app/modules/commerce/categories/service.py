from typing import Sequence
from uuid import UUID

from sqlmodel import Session, col, func, select

from app.core.exceptions import BadRequestException
from app.core.transactions import atomic
from app.modules.commerce.categories.models import Category
from app.modules.commerce.categories.repository import CategoryRepository
from app.modules.commerce.product_masters.models import ProductMaster


class CategoryService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = CategoryRepository(session)

    def create(self, data: Category) -> Category:
        return self.repository.create(data)

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
    ) -> Sequence[Category]:
        return self.repository.get_all(offset, limit, sort_by, sort_order, search)

    def get_by_id(self, id: UUID) -> Category | None:
        return self.repository.get_by_id(id)

    def update(self, id: UUID, data: dict) -> Category | None:
        return self.repository.update(id, data)

    def delete(self, id: UUID) -> bool:
        category = self.repository.get_by_id_for_update(id)
        if not category:
            return False

        label = f"{category.name} ({category.code})"
        masters_count = self.session.exec(
            select(func.count(col(ProductMaster.id))).where(
                ProductMaster.category_id == id
            )
        ).one()

        if masters_count > 0:
            raise BadRequestException(
                detail=(
                    f"No se puede eliminar la categoría '{label}' porque tiene "
                    f"{masters_count} ficha(s) maestra(s) asociada(s). "
                    "Desvincule o elimine las fichas primero."
                )
            )

        with atomic(
            self.session,
            f"No se puede eliminar la categoría '{label}' porque tiene "
            "registros dependientes asociados.",
        ):
            return self.repository.delete(id, commit=False)

    def count(self, search: str | None = None) -> int:
        return self.repository.count(search)
