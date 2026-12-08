from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, model_validator

from app.core.filters import (
    BaseFilterParams,
    ListQueryMixin,
    MultiStr,
    MultiUUID,
    OptBool,
    OptDate,
    OptFloat,
    OptInt,
    OptStr,
    OptUUID,
    SortOrder,
)
from app.modules.commerce.constants import StockStatusFilter


class ProductFilterParams(BaseFilterParams):
    """Filtros estándar para listado y conteo de productos físicos."""

    batch_id: OptUUID = None
    batch_ids: MultiUUID = None
    without_batch: OptBool = None
    master_product_id: OptUUID = None
    category_id: OptUUID = None
    category_ids: MultiUUID = None
    storage_location_id: OptUUID = None
    storage_location_ids: MultiUUID = None
    stock_status: StockStatusFilter = None
    status: OptStr = None
    statuses: MultiStr = None
    is_reviewed: OptBool = None
    min_price: OptFloat = None
    max_price: OptFloat = None
    min_cost_price: OptFloat = None
    max_cost_price: OptFloat = None
    min_available_qty: OptInt = None
    max_available_qty: OptInt = None
    purchase_date_from: OptDate = None
    purchase_date_to: OptDate = None
    supplier_name: OptStr = None


class ProductListQuery(ListQueryMixin, ProductFilterParams):
    """Query params completos para listado paginado de productos."""

    sort_by: OptStr = "created_at"
    sort_order: SortOrder = "desc"


class ProductBase(BaseModel):
    master_product_id: UUID
    batch_id: UUID | None = None
    sheet_row_id: int | None = None
    variant_name: str | None = None
    purchase_date: date | None = None
    supplier_name: str | None = None
    supplier_phone: str | None = None
    cost_price: float | None = None
    published_price: float | None = None
    minimum_price: float | None = None
    initial_quantity: int = 1
    sold_quantity: int = 0
    merma_quantity: int = 0
    available_quantity: int = 1
    status: str = "AVAILABLE"
    defect_detail: str | None = None
    is_reviewed: bool = False


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    master_product_id: UUID | None = None
    batch_id: UUID | None = None
    sheet_row_id: int | None = None
    variant_name: str | None = None
    purchase_date: date | None = None
    supplier_name: str | None = None
    supplier_phone: str | None = None
    cost_price: float | None = None
    published_price: float | None = None
    minimum_price: float | None = None
    initial_quantity: int | None = None
    sold_quantity: int | None = None
    merma_quantity: int | None = None
    available_quantity: int | None = None
    status: str | None = None
    defect_detail: str | None = None
    is_reviewed: bool | None = None


class ProductRead(ProductBase):
    id: UUID
    created_at: datetime | None = None
    name: str = ""
    item_number: int | None = None
    master_code: str | None = None
    image_url: str | None = None
    category_name: str | None = None
    batch_code: str | None = None
    batch_name: str | None = None
    currency: str = "BOB"
    official_price: float = 0.0
    minimum_price: float = 0.0
    published_price: float = 0.0
    estimated_margin: float | None = None
    discount_margin: float = 0.0

    @model_validator(mode="before")
    @classmethod
    def fallback_prices(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        pub = getattr(data, "published_price", None)
        min_p = getattr(data, "minimum_price", None)
        if (pub is not None and pub > 0) and (min_p is not None and min_p > 0):
            return data
        master = getattr(data, "master_product", None)
        if not master:
            return data
        d = {
            field: getattr(data, field)
            for field in cls.model_fields
            if hasattr(data, field)
        }
        if pub is None or pub <= 0:
            d["published_price"] = getattr(master, "published_price", 0.0) or 0.0
        if min_p is None or min_p <= 0:
            d["minimum_price"] = getattr(master, "minimum_price", 0.0) or 0.0
        return d
