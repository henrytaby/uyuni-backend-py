from datetime import datetime
from typing import TYPE_CHECKING, List, Optional
from uuid import UUID

from sqlmodel import DateTime, Field, Relationship, SQLModel

from app.core.tenancy.constants import DEFAULT_TENANT_ID
from app.models.base_model import BaseModel
from app.models.mixins import AuditMixin, TenantScopedMixin
from app.util.datetime import get_current_time

if TYPE_CHECKING:
    from app.modules.commerce.channels.models import SalesChannel
    from app.modules.commerce.products.models import Product


class SaleNumberSequence(SQLModel, table=True):
    """Contador atómico de folios por tenant (PK compuesta ``tenant_id, name``)."""

    __tablename__ = "commerce_sale_number_sequence"

    tenant_id: UUID = Field(
        default_factory=lambda: DEFAULT_TENANT_ID,
        foreign_key="tenant.id",
        primary_key=True,
        description="Tenant propietario del contador de folios",
    )
    name: str = Field(primary_key=True, max_length=50)
    last_value: int = Field(default=0)


class Sale(BaseModel, AuditMixin, TenantScopedMixin, table=True):
    __tablename__ = "commerce_sale"

    sale_number: int = Field(
        default=None,
        index=True,
        unique=True,
        description="Número de venta secuencial único (#1, #2, #29...)",
    )
    sheet_sale_id: int | None = Field(
        default=None, index=True, description="ID Venta de origen en Google Sheets"
    )
    sale_date: datetime = Field(
        default_factory=get_current_time,
        sa_type=DateTime(timezone=False),  # type: ignore
        index=True,
        description="Fecha y hora de la transacción",
    )

    # Datos del cliente
    customer_name: str = Field(default="Cliente Casual", max_length=150)
    customer_phone: str | None = Field(default=None, max_length=50)

    # Canal y Medio de Pago
    channel_id: UUID | None = Field(
        default=None, foreign_key="commerce_channel.id", index=True
    )
    channel: str = Field(
        default="Marketplace",
        max_length=50,
        description="Marketplace, WhatsApp, TikTok Live, Local",
    )
    payment_method: str = Field(
        default="QR", max_length=50, description="QR, CASH, TRANSFER, COURTESY"
    )
    payment_status: str = Field(
        default="COLLECTED",
        max_length=50,
        description="COLLECTED, PENDING, COURTESY, REFUNDED",
    )

    # Logística y entrega
    delivery_modality: str = Field(
        default="FREE_MEETING_POINT",
        max_length=100,
        description="FREE_MEETING_POINT, HOME_DELIVERY, TERMINAL_BUS, etc.",
    )
    delivery_address: str | None = Field(
        default=None, max_length=255, description="Dirección o punto de entrega"
    )
    delivery_cost: float = Field(default=0.0, description="Costo de transporte")
    delivery_cost_paid_by: str = Field(
        default="FREE",
        max_length=50,
        description="FREE, CUSTOMER, STORE",
    )
    delivery_status: str = Field(
        default="DELIVERED",
        max_length=50,
        description="DELIVERED, PENDING",
    )

    # Consolidado Financiero
    amount_tendered: float | None = Field(
        default=None,
        description="Monto entregado por el cliente en efectivo (ej: 100 Bs)",
    )
    change_given: float | None = Field(
        default=None,
        description="Cambio o vuelto devuelto al cliente (ej: 15 Bs)",
    )
    total_collected: float = Field(
        default=0.0, description="Monto final efectivamente cobrado al cliente"
    )
    total_cost: float = Field(
        default=0.0,
        description="Costo agregado de los productos vendidos según el lote",
    )
    net_profit: float = Field(
        default=0.0, description="Ganancia neta real (total_collected - total_cost)"
    )
    currency: str = Field(
        default="BOB", max_length=3, description="Código ISO 4217 (BOB, USD, etc.)"
    )

    observations: str | None = Field(default=None, max_length=1000)

    # Relationships
    items: List["SaleItem"] = Relationship(back_populates="sale")
    sales_channel: Optional["SalesChannel"] = Relationship(back_populates="sales")

    @property
    def channel_name(self) -> str:
        if self.sales_channel and self.sales_channel.name:
            return self.sales_channel.name
        return self.channel or ""


class SaleItem(BaseModel, AuditMixin, TenantScopedMixin, table=True):
    __tablename__ = "commerce_sale_item"

    sale_id: UUID = Field(foreign_key="commerce_sale.id", index=True)
    product_id: UUID = Field(foreign_key="commerce_product.id", index=True)

    quantity: int = Field(default=1, description="Cantidad vendida")
    unit_price: float = Field(
        default=0.0, description="Precio unitario acordado en la venta"
    )
    unit_cost: float = Field(
        default=0.0, description="Costo unitario del producto al momento de la venta"
    )
    total_price: float = Field(
        default=0.0, description="Precio total acordado (unit_price * quantity)"
    )
    net_margin: float = Field(
        default=0.0,
        description="Margen neto del ítem (total_price - (unit_cost * quantity))",
    )

    # Relationships
    sale: Optional["Sale"] = Relationship(back_populates="items")
    product: Optional["Product"] = Relationship(back_populates="sale_items")

    @property
    def product_name(self) -> str:
        return self.product.name if self.product else ""

    @property
    def item_number(self) -> int | None:
        return self.product.item_number if self.product else None

    @property
    def code(self) -> str | None:
        return self.product.master_code if self.product else None

    @property
    def variant_name(self) -> str | None:
        return self.product.variant_name if self.product else None

    @property
    def batch_id(self) -> UUID | None:
        return self.product.batch_id if self.product else None

    @property
    def batch_code(self) -> str | None:
        return self.product.batch_code if self.product else None

    @property
    def batch_name(self) -> str | None:
        return self.product.batch_name if self.product else None

    @property
    def batch_costing_method(self) -> str | None:
        return (
            self.product.batch.costing_method
            if (self.product and self.product.batch)
            else None
        )
