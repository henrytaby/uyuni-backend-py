from typing import Sequence
from uuid import UUID

from sqlmodel import Session, col, func, select

from app.core.exceptions import BadRequestException
from app.core.transactions import atomic
from app.modules.commerce.channels.models import SalesChannel
from app.modules.commerce.channels.repository import SalesChannelRepository
from app.modules.commerce.sales.models import Sale


class SalesChannelService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = SalesChannelRepository(session)

    def create(self, data: SalesChannel) -> SalesChannel:
        return self.repository.create(data)

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
    ) -> Sequence[SalesChannel]:
        return self.repository.get_all(offset, limit, sort_by, sort_order, search)

    def get_by_id(self, id: UUID) -> SalesChannel | None:
        return self.repository.get_by_id(id)

    def update(self, id: UUID, data: dict) -> SalesChannel | None:
        return self.repository.update(id, data)

    def delete(self, id: UUID) -> bool:
        channel = self.repository.get_by_id_for_update(id)
        if not channel:
            return False

        label = f"{channel.name} ({channel.code})"
        sales_count = self.session.exec(
            select(func.count(col(Sale.id))).where(Sale.channel_id == id)
        ).one()

        if sales_count > 0:
            raise BadRequestException(
                detail=(
                    f"No se puede eliminar el canal '{label}' porque tiene "
                    f"{sales_count} venta(s) asociada(s). "
                    "Desvincule o elimine las ventas primero."
                )
            )

        with atomic(
            self.session,
            f"No se puede eliminar el canal '{label}' porque tiene registros "
            "dependientes asociados.",
        ):
            return self.repository.delete(id, commit=False)

    def count(self, search: str | None = None) -> int:
        return self.repository.count(search)
