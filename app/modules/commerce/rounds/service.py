from typing import Mapping, Sequence
from uuid import UUID

from sqlmodel import Session, col, func, select

from app.core.exceptions import BadRequestException
from app.core.filters import BaseFilterParams
from app.core.transactions import atomic
from app.modules.commerce.constants import RoundFinancialStatus
from app.modules.commerce.rounds.models import InvestmentRound
from app.modules.commerce.rounds.repository import InvestmentRoundRepository


class InvestmentRoundService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = InvestmentRoundRepository(session)

    def create(self, data: InvestmentRound) -> InvestmentRound:
        if not data.code or not data.code.strip():
            count = self.session.exec(select(func.count(col(InvestmentRound.id)))).one()
            data.code = f"RONDA-{int(count) + 1:02d}"
        else:
            data.code = data.code.strip().upper()
        return self.repository.create(data)

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
        filters: BaseFilterParams | Mapping[str, object] | None = None,
    ) -> Sequence[InvestmentRound]:
        return self.repository.get_all(
            offset, limit, sort_by, sort_order, search, filters=filters
        )

    def get_by_id(self, id: UUID) -> InvestmentRound | None:
        return self.repository.get_by_id(id)

    def update(self, id: UUID, data: dict) -> InvestmentRound | None:
        from app.modules.commerce.batches.models import Batch

        round_obj = self.repository.get_by_id(id)
        if not round_obj:
            return None

        # Si la ronda tiene lotes asociados, capital_invested y status NO deben
        # sobreescribirse manualmente para proteger la integridad financiera.
        batches_count = self.session.exec(
            select(func.count(col(Batch.id))).where(Batch.investment_round_id == id)
        ).one()

        if batches_count > 0:
            data.pop("capital_invested", None)
            data.pop("status", None)

        with atomic(
            self.session,
            "No se pudo actualizar la ronda por un conflicto de datos.",
        ):
            updated = self.repository.update(id, data, commit=False)
            if updated and batches_count > 0:
                return self.recalculate_round(id, commit=False)
        return updated

    def delete(self, id: UUID) -> bool:
        from app.modules.commerce.batches.models import Batch

        round_obj = self.repository.get_by_id_for_update(id)
        if not round_obj:
            return False

        batches_count = self.session.exec(
            select(func.count(col(Batch.id))).where(Batch.investment_round_id == id)
        ).one()

        if batches_count > 0:
            raise BadRequestException(
                detail=(
                    f"No se puede eliminar la ronda '{round_obj.name}' "
                    f"({round_obj.code}) porque tiene {batches_count} "
                    "lote(s) asociado(s). Desvincule o elimine los lotes primero."
                )
            )

        round_label = f"{round_obj.name} ({round_obj.code})"
        with atomic(
            self.session,
            f"No se puede eliminar la ronda '{round_label}' porque tiene "
            "registros dependientes asociados.",
        ):
            return self.repository.delete(id, commit=False)

    def count(
        self,
        search: str | None = None,
        filters: BaseFilterParams | Mapping[str, object] | None = None,
    ) -> int:
        return self.repository.count(search, filters=filters)

    def _sum_collected_sales(self, batch_ids: list[UUID]) -> float:
        """Suma ventas efectivamente cobradas.

        Excluye pendientes, cortesías y reembolsos.
        """
        if not batch_ids:
            return 0.0

        from app.modules.commerce.constants import (
            SalePaymentMethod,
            SalePaymentStatus,
        )
        from app.modules.commerce.products.models import Product
        from app.modules.commerce.sales.models import Sale, SaleItem

        sales_stmt = (
            select(func.coalesce(func.sum(SaleItem.total_price), 0.0))
            .join(Product, col(SaleItem.product_id) == col(Product.id))
            .join(Sale, col(SaleItem.sale_id) == col(Sale.id))
            .where(
                col(Product.batch_id).in_(batch_ids),
                col(Sale.payment_status) == SalePaymentStatus.COLLECTED.value,
                col(Sale.payment_method) != SalePaymentMethod.COURTESY.value,
            )
        )
        return float(self.session.exec(sales_stmt).one())

    def recalculate_round(
        self, round_id: UUID, *, commit: bool = True
    ) -> InvestmentRound | None:
        """
        Recalcula automáticamente el capital invertido y el estado de la ronda
        a partir de sus lotes asociados (commerce_batch) y ventas cobradas.
        """
        round_obj = self.repository.get_by_id(round_id)
        if not round_obj:
            return None

        from app.modules.commerce.batches.models import Batch
        from app.modules.commerce.products.models import Product

        # 1. Total capital invertido = suma de total_cost de los lotes de la ronda
        batches_stmt = select(Batch).where(Batch.investment_round_id == round_id)
        batches = list(self.session.exec(batches_stmt).all())
        total_invested = round(sum(b.total_cost for b in batches), 2)
        round_obj.capital_invested = total_invested

        # 2. Capital recuperado = suma de ventas cobradas asociadas a estos lotes
        batch_ids = [b.id for b in batches]
        capital_recovered = 0.0
        total_available_qty = 0
        total_sellable_qty = 0

        if batch_ids:
            capital_recovered = self._sum_collected_sales(batch_ids)

            qty_stmt = select(
                func.coalesce(func.sum(Product.available_quantity), 0),
                func.coalesce(
                    func.sum(Product.initial_quantity - Product.merma_quantity), 0
                ),
            ).where(col(Product.batch_id).in_(batch_ids))
            avail_q, sellable_q = self.session.exec(qty_stmt).one()
            total_available_qty = int(avail_q)
            total_sellable_qty = int(sellable_q)

        # 3. Determinar status financiero
        if total_invested == 0:
            if total_available_qty == 0 and total_sellable_qty > 0:
                round_obj.status = RoundFinancialStatus.LIQUIDATED.value
            elif capital_recovered > 0:
                round_obj.status = RoundFinancialStatus.RECOVERED.value
            else:
                round_obj.status = RoundFinancialStatus.ACTIVE.value
        elif capital_recovered >= total_invested:
            if total_available_qty == 0 and total_sellable_qty > 0:
                round_obj.status = RoundFinancialStatus.LIQUIDATED.value
            else:
                round_obj.status = RoundFinancialStatus.RECOVERED.value
        elif capital_recovered >= (0.8 * total_invested):
            round_obj.status = RoundFinancialStatus.NEAR_BREAKEVEN.value
        elif capital_recovered > 0:
            round_obj.status = RoundFinancialStatus.IN_RECOVERY.value
        else:
            round_obj.status = RoundFinancialStatus.ACTIVE.value

        self.session.add(round_obj)
        if commit:
            self.session.commit()
            self.session.refresh(round_obj)
        else:
            self.session.flush()
        return round_obj

    def get_round_metrics(self, round_id: UUID) -> dict | None:
        """
        Retorna el resumen financiero y métricas de recuperación de la ronda.
        """
        round_obj = self.repository.get_by_id(round_id)
        if not round_obj:
            return None

        from app.modules.commerce.batches.models import Batch
        from app.modules.commerce.products.models import Product

        batches_stmt = select(Batch).where(Batch.investment_round_id == round_id)
        batches = list(self.session.exec(batches_stmt).all())
        batch_ids = [b.id for b in batches]

        capital_invested = round(sum(b.total_cost for b in batches), 2)
        capital_recovered = 0.0
        total_items = 0
        available_items = 0
        sold_items = 0
        merma_items = 0

        if batch_ids:
            capital_recovered = round(self._sum_collected_sales(batch_ids), 2)

            counts_stmt = select(
                func.coalesce(func.sum(Product.initial_quantity), 0),
                func.coalesce(func.sum(Product.available_quantity), 0),
                func.coalesce(func.sum(Product.sold_quantity), 0),
                func.coalesce(func.sum(Product.merma_quantity), 0),
            ).where(col(Product.batch_id).in_(batch_ids))
            t_tot, t_avail, t_sold, t_merma = self.session.exec(counts_stmt).one()
            total_items = int(t_tot)
            available_items = int(t_avail)
            sold_items = int(t_sold)
            merma_items = int(t_merma)

        net_profit = round(capital_recovered - capital_invested, 2)
        progress_pct = (
            round((capital_recovered / capital_invested) * 100, 2)
            if capital_invested > 0
            else (100.0 if capital_recovered > 0 else 0.0)
        )

        return {
            "round_id": round_obj.id,
            "code": round_obj.code,
            "name": round_obj.name,
            "status": round_obj.status,
            "capital_invested": capital_invested,
            "capital_recovered": capital_recovered,
            "net_profit": net_profit,
            "break_even_progress_percent": progress_pct,
            "is_break_even": (
                capital_recovered >= capital_invested and capital_invested > 0
            ),
            "batches_count": len(batches),
            "total_items": total_items,
            "available_items": available_items,
            "sold_items": sold_items,
            "merma_items": merma_items,
        }
