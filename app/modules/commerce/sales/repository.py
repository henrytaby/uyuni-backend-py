from typing import Any, cast
from uuid import UUID

from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, or_, select

from app.core.filters import FilterOp, FilterSpec, accent_insensitive_ilike
from app.core.repository import BaseRepository
from app.modules.commerce.batches.models import Batch
from app.modules.commerce.constants import parse_search_int
from app.modules.commerce.product_masters.models import ProductMaster
from app.modules.commerce.products.models import Product
from app.modules.commerce.sales.models import Sale, SaleItem


class SaleRepository(BaseRepository[Sale]):
    searchable_fields = [
        "customer_name",
        "customer_phone",
        "channel",
        "payment_method",
        "payment_status",
        "delivery_status",
        "delivery_address",
        "observations",
    ]
    filter_fields = {
        "channel": FilterOp.EQ,
        "channels": FilterSpec("channel", FilterOp.IN),
        "channel_id": FilterOp.EQ,
        "payment_method": FilterOp.EQ,
        "payment_methods": FilterSpec("payment_method", FilterOp.IN),
        "payment_status": FilterOp.EQ,
        "payment_statuses": FilterSpec("payment_status", FilterOp.IN),
        "delivery_status": FilterOp.EQ,
        "delivery_modality": FilterOp.EQ,
        "delivery_modalities": FilterSpec("delivery_modality", FilterOp.IN),
        "sale_date_from": FilterSpec("sale_date", FilterOp.DATE_FROM),
        "sale_date_to": FilterSpec("sale_date", FilterOp.DATE_TO),
        "min_total": FilterSpec("total_collected", FilterOp.GTE),
        "max_total": FilterSpec("total_collected", FilterOp.LTE),
        "min_profit": FilterSpec("net_profit", FilterOp.GTE),
        "max_profit": FilterSpec("net_profit", FilterOp.LTE),
    }

    def __init__(self, session: Session):
        super().__init__(session, Sale)

    def _base_select_statement(self) -> Any:
        """Precarga ítems, productos, fichas maestras, lotes y canal (evita N+1)."""
        product_loader = selectinload(Sale.items).selectinload(SaleItem.product)  # type: ignore[arg-type]
        return select(Sale).options(
            product_loader.selectinload(Product.master_product),  # type: ignore[arg-type]
            product_loader.selectinload(Product.batch),  # type: ignore[arg-type]
            selectinload(Sale.sales_channel),  # type: ignore[arg-type]
        )

    def get_with_details(self, id: UUID) -> Sale | None:
        """Obtiene una venta con todas sus relaciones de lectura precargadas."""
        statement = self._base_select_statement().where(col(Sale.id) == id)
        return cast("Sale | None", self.session.exec(statement).first())

    @staticmethod
    def build_item_relation_filter(
        *,
        batch_id: UUID | None = None,
        costing_method: str | None = None,
        master_product_id: UUID | None = None,
        product_id: UUID | None = None,
    ) -> Any | None:
        """Construye EXISTS sobre SaleItem/Product/Batch sin duplicar filas."""
        cleaned_method = (
            costing_method.strip().upper()
            if isinstance(costing_method, str) and costing_method.strip()
            else None
        )
        if not any((batch_id, cleaned_method, master_product_id, product_id)):
            return None

        stmt = select(1).select_from(SaleItem)
        needs_product = any((batch_id, cleaned_method, master_product_id))
        if needs_product:
            stmt = stmt.join(Product, col(SaleItem.product_id) == col(Product.id))
        if cleaned_method is not None:
            stmt = stmt.join(Batch, col(Product.batch_id) == col(Batch.id))

        conditions: list[Any] = [col(SaleItem.sale_id) == col(Sale.id)]
        if product_id is not None:
            conditions.append(col(SaleItem.product_id) == product_id)
        if batch_id is not None:
            conditions.append(col(Product.batch_id) == batch_id)
        if master_product_id is not None:
            conditions.append(col(Product.master_product_id) == master_product_id)
        if cleaned_method is not None:
            conditions.append(col(Batch.costing_method) == cleaned_method)

        return stmt.where(*conditions).exists()

    def _apply_search(self, statement: Any, search: str | None = None) -> Any:
        if not search:
            return statement

        cleaned = search.strip()
        if not cleaned:
            return statement

        item_search_exists = (
            select(1)
            .select_from(SaleItem)
            .join(Product, col(SaleItem.product_id) == col(Product.id))
            .join(
                ProductMaster,
                col(Product.master_product_id) == col(ProductMaster.id),
            )
            .outerjoin(Batch, col(Product.batch_id) == col(Batch.id))
            .where(
                col(SaleItem.sale_id) == col(Sale.id),
                or_(
                    accent_insensitive_ilike(col(ProductMaster.name), cleaned),
                    accent_insensitive_ilike(col(ProductMaster.code), cleaned),
                    accent_insensitive_ilike(col(Product.variant_name), cleaned),
                    accent_insensitive_ilike(col(Batch.code), cleaned),
                    accent_insensitive_ilike(col(Batch.name), cleaned),
                ),
            )
            .exists()
        )

        search_filters: list[Any] = [
            accent_insensitive_ilike(col(Sale.customer_name), cleaned),
            accent_insensitive_ilike(col(Sale.customer_phone), cleaned),
            accent_insensitive_ilike(col(Sale.channel), cleaned),
            accent_insensitive_ilike(col(Sale.payment_method), cleaned),
            accent_insensitive_ilike(col(Sale.payment_status), cleaned),
            accent_insensitive_ilike(col(Sale.delivery_status), cleaned),
            accent_insensitive_ilike(col(Sale.delivery_address), cleaned),
            accent_insensitive_ilike(col(Sale.observations), cleaned),
            item_search_exists,
        ]

        num = parse_search_int(cleaned, prefixes=("#", "VTA-"))
        if num is not None:
            search_filters.append(col(Sale.sale_number) == num)
            search_filters.append(col(Sale.sheet_sale_id) == num)

        return statement.where(or_(*search_filters))


class SaleItemRepository(BaseRepository[SaleItem]):
    def __init__(self, session: Session):
        super().__init__(session, SaleItem)
