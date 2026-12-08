from typing import Any, Optional
from uuid import UUID

from sqlalchemy import and_, case, func
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, or_, select

from app.core.filters import FilterOp, FilterSpec, accent_insensitive_ilike
from app.core.repository import BaseRepository
from app.modules.commerce.batches.models import Batch
from app.modules.commerce.constants import parse_search_int
from app.modules.commerce.product_masters.models import (
    ProductMaster,
    ProductMasterImage,
)
from app.modules.commerce.product_masters.repository import (
    build_product_master_id_subquery,
)
from app.modules.commerce.products.models import Product

_MASTER_SORT_FIELDS: dict[str, str] = {
    "name": "name",
    "item_number": "item_number",
    "master_item_number": "item_number",
    "master_code": "code",
    "code": "code",
}

_BATCH_SORT_FIELDS: dict[str, str] = {
    "batch_name": "name",
    "batch_code": "code",
}

_EFFECTIVE_PRICE_FIELDS: dict[str, str] = {
    "published_price": "published_price",
    "minimum_price": "minimum_price",
}


class ProductRepository(BaseRepository[Product]):
    searchable_fields = [
        "variant_name",
        "supplier_name",
        "supplier_phone",
        "status",
        "defect_detail",
    ]
    filter_fields = {
        "batch_id": FilterOp.EQ,
        "batch_ids": FilterSpec("batch_id", FilterOp.IN),
        "without_batch": FilterSpec("batch_id", FilterOp.IS_NULL),
        "master_product_id": FilterOp.EQ,
        "status": FilterOp.EQ,
        "statuses": FilterSpec("status", FilterOp.IN),
        "is_reviewed": FilterOp.EQ,
        "min_cost_price": FilterSpec("cost_price", FilterOp.GTE),
        "max_cost_price": FilterSpec("cost_price", FilterOp.LTE),
        "min_available_qty": FilterSpec("available_quantity", FilterOp.GTE),
        "max_available_qty": FilterSpec("available_quantity", FilterOp.LTE),
        "purchase_date_from": FilterSpec("purchase_date", FilterOp.DATE_FROM),
        "purchase_date_to": FilterSpec("purchase_date", FilterOp.DATE_TO),
        "supplier_name": FilterOp.ILIKE,
    }
    sortable_fields = frozenset(
        {
            "id",
            "created_at",
            "updated_at",
            "variant_name",
            "purchase_date",
            "supplier_name",
            "sheet_row_id",
            "cost_price",
            "published_price",
            "minimum_price",
            "initial_quantity",
            "sold_quantity",
            "merma_quantity",
            "available_quantity",
            "status",
            "is_reviewed",
        }
    )

    def __init__(self, session: Session):
        super().__init__(session, Product)

    def _base_select_statement(self) -> Any:
        return select(Product).options(
            selectinload(Product.master_product)  # type: ignore[arg-type]
            .selectinload(ProductMaster.images)  # type: ignore[arg-type]
            .load_only(
                ProductMasterImage.id,  # type: ignore[arg-type]
                ProductMasterImage.product_master_id,  # type: ignore[arg-type]
                ProductMasterImage.url,  # type: ignore[arg-type]
                ProductMasterImage.is_cover,  # type: ignore[arg-type]
                ProductMasterImage.sort_order,  # type: ignore[arg-type]
            ),
            selectinload(Product.master_product).selectinload(ProductMaster.category),  # type: ignore[arg-type]
            selectinload(Product.batch),  # type: ignore[arg-type]
        )

    @staticmethod
    def effective_price_expr(product_col: Any, master_col: Any) -> Any:
        """Expresión SQL del precio efectivo con fallback al ProductMaster."""
        return case(
            (and_(product_col.is_not(None), product_col > 0), product_col),
            else_=func.coalesce(master_col, 0.0),
        )

    def build_extra_filters(
        self,
        category_id: UUID | None = None,
        category_ids: list[UUID] | None = None,
        storage_location_id: UUID | None = None,
        storage_location_ids: list[UUID] | None = None,
        stock_status: str | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
    ) -> list[Any] | None:
        """Construye cláusulas SQL relacionales compartidas entre listado y conteo."""
        extra_filters: list[Any] = []
        master_conditions: list[Any] = []
        if category_id is not None:
            master_conditions.append(col(ProductMaster.category_id) == category_id)
        if category_ids:
            master_conditions.append(col(ProductMaster.category_id).in_(category_ids))
        if storage_location_id is not None:
            master_conditions.append(
                col(ProductMaster.storage_location_id) == storage_location_id
            )
        if storage_location_ids:
            master_conditions.append(
                col(ProductMaster.storage_location_id).in_(storage_location_ids)
            )
        if master_conditions:
            extra_filters.append(
                col(Product.master_product_id).in_(
                    select(col(ProductMaster.id)).where(*master_conditions)
                )
            )

        normalized_stock = (
            stock_status.strip().lower() if isinstance(stock_status, str) else None
        )
        if normalized_stock == "in_stock":
            extra_filters.append(col(Product.available_quantity) > 0)
        elif normalized_stock == "out_of_stock":
            extra_filters.append(col(Product.available_quantity) <= 0)

        if min_price is not None or max_price is not None:
            master_pub_sq = (
                select(col(ProductMaster.published_price))
                .where(col(ProductMaster.id) == col(Product.master_product_id))
                .scalar_subquery()
            )
            eff_price = self.effective_price_expr(
                col(Product.published_price), master_pub_sq
            )
            if min_price is not None:
                extra_filters.append(eff_price >= min_price)
            if max_price is not None:
                extra_filters.append(eff_price <= max_price)

        return extra_filters or None

    def _apply_search(self, statement: Any, search: str | None = None) -> Any:
        if not search:
            return statement

        cleaned = search.strip()
        if not cleaned:
            return statement

        search_filters: list[Any] = [
            col(Product.master_product_id).in_(
                build_product_master_id_subquery(cleaned)
            ),
            accent_insensitive_ilike(col(Product.variant_name), cleaned),
            accent_insensitive_ilike(col(Product.supplier_name), cleaned),
            accent_insensitive_ilike(col(Product.supplier_phone), cleaned),
            accent_insensitive_ilike(col(Product.status), cleaned),
            accent_insensitive_ilike(col(Product.defect_detail), cleaned),
        ]
        num = parse_search_int(cleaned, prefixes=("#", "NOV-"))
        if num is not None:
            search_filters.append(col(Product.sheet_row_id) == num)

        return statement.where(or_(*search_filters))

    def _apply_sorting(
        self,
        statement: Any,
        sort_by: Optional[str] = None,
        sort_order: str = "asc",
    ) -> Any:
        if not sort_by:
            return statement

        if sort_by in _MASTER_SORT_FIELDS:
            master_attr = _MASTER_SORT_FIELDS[sort_by]
            statement = statement.outerjoin(
                ProductMaster,
                col(Product.master_product_id) == col(ProductMaster.id),
            )
            expr = col(getattr(ProductMaster, master_attr))
            return self._order_statement(
                statement, expr, sort_order=sort_order, sort_by=sort_by
            )

        if sort_by in _BATCH_SORT_FIELDS:
            batch_attr = _BATCH_SORT_FIELDS[sort_by]
            statement = statement.outerjoin(
                Batch,
                col(Product.batch_id) == col(Batch.id),
            )
            expr = col(getattr(Batch, batch_attr))
            return self._order_statement(
                statement, expr, sort_order=sort_order, sort_by=sort_by
            )

        if sort_by in _EFFECTIVE_PRICE_FIELDS:
            price_attr = _EFFECTIVE_PRICE_FIELDS[sort_by]
            statement = statement.outerjoin(
                ProductMaster,
                col(Product.master_product_id) == col(ProductMaster.id),
            )
            expr = self.effective_price_expr(
                col(getattr(Product, price_attr)),
                col(getattr(ProductMaster, price_attr)),
            )
            return self._order_statement(
                statement, expr, sort_order=sort_order, sort_by=sort_by
            )

        return super()._apply_sorting(statement, sort_by=sort_by, sort_order=sort_order)
