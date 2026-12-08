"""
Constants and canonical domain enums for the Commerce module.
"""

from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator


class CommerceModuleSlug:
    GENERAL = "commerce"
    ROUNDS = "commerce_rounds"
    BATCHES = "commerce_batches"
    CATEGORIES = "commerce_categories"
    STORAGE_LOCATIONS = "commerce_storage_locations"
    CHANNELS = "commerce_channels"
    PRODUCT_MASTERS = "commerce_product_masters"
    PRODUCTS = "commerce_products"
    SALES = "commerce_sales"


class SalePaymentMethod(str, Enum):
    QR = "QR"
    CASH = "CASH"
    TRANSFER = "TRANSFER"
    COURTESY = "COURTESY"


class SalePaymentStatus(str, Enum):
    COLLECTED = "COLLECTED"
    PENDING = "PENDING"
    COURTESY = "COURTESY"
    REFUNDED = "REFUNDED"


class SaleDeliveryModality(str, Enum):
    FREE_MEETING_POINT = "FREE_MEETING_POINT"
    HOME_DELIVERY = "HOME_DELIVERY"
    TERMINAL_BUS = "TERMINAL_BUS"
    NATIONAL_COURIER = "NATIONAL_COURIER"
    STORE_PICKUP = "STORE_PICKUP"
    PARCEL_SERVICE = "PARCEL_SERVICE"


class SaleDeliveryPaidBy(str, Enum):
    FREE = "FREE"
    CUSTOMER = "CUSTOMER"
    STORE = "STORE"


class SaleDeliveryStatus(str, Enum):
    DELIVERED = "DELIVERED"
    PENDING = "PENDING"


class RoundFinancialStatus(str, Enum):
    """Estados financieros canónicos de una ronda de inversión."""

    ACTIVE = "ACTIVE"
    IN_RECOVERY = "IN_RECOVERY"
    NEAR_BREAKEVEN = "NEAR_BREAKEVEN"
    RECOVERED = "RECOVERED"
    LIQUIDATED = "LIQUIDATED"


class ExternalLinkType(str, Enum):
    REFERENCE = "REFERENCE"
    MARKETPLACE = "MARKETPLACE"
    VIDEO = "VIDEO"


class VideoPlayerType(str, Enum):
    EMBED_IFRAME = "EMBED_IFRAME"
    HTML5_VIDEO = "HTML5_VIDEO"
    EXTERNAL_ONLY = "EXTERNAL_ONLY"


_PG_INT32_MAX = 2_147_483_647


def parse_search_int(
    search: str,
    prefixes: tuple[str, ...] = ("#", "NOV-", "VTA-"),
) -> int | None:
    """Extrae un entero positivo seguro (int32) desde un término de búsqueda.

    Evita crashes por dígitos Unicode como '³'/'²' donde `.isdigit()` es True
    pero `int()` falla, y evita desbordamientos int32 en PostgreSQL (barcodes).
    """
    cleaned = search.strip()
    changed = True
    while changed:
        changed = False
        for prefix in prefixes:
            if cleaned.upper().startswith(prefix):
                cleaned = cleaned[len(prefix) :].strip()
                changed = True

    if not cleaned or not (cleaned.isascii() and cleaned.isdigit()):
        return None

    val = int(cleaned)
    if val <= 0 or val > _PG_INT32_MAX:
        return None
    return val


def normalize_stock_status(value: Any) -> Any:
    """Normaliza el filtro de stock físico ('in_stock' | 'out_of_stock')."""
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned or None
    return value


StockStatusFilter = Annotated[
    Literal["in_stock", "out_of_stock"] | None,
    BeforeValidator(normalize_stock_status),
]
