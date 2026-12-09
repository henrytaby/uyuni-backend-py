from datetime import datetime
from typing import Any, Mapping, Sequence
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, or_, select

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.filters import BaseFilterParams, accent_insensitive_ilike
from app.core.transactions import atomic
from app.modules.commerce.constants import parse_search_int
from app.modules.commerce.product_masters.models import ProductMaster
from app.modules.commerce.product_masters.repository import (
    build_product_master_id_subquery,
)
from app.modules.commerce.products.models import Product
from app.modules.commerce.sales.models import Sale, SaleItem
from app.modules.commerce.sales.repository import SaleItemRepository, SaleRepository
from app.modules.commerce.sales.sale_number import SaleNumberGenerator
from app.modules.commerce.sales.schemas import (
    AvailableProductForSale,
    SaleCreate,
    SaleItemCreate,
)
from app.util.datetime import _tz_offset, get_current_time


class SaleService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = SaleRepository(session)
        self.item_repository = SaleItemRepository(session)
        self.sale_number_generator = SaleNumberGenerator(session)

    def get_next_sale_number(self) -> int:
        """Obtiene el siguiente folio de venta de forma atómica."""
        return self.sale_number_generator.next()

    @staticmethod
    def _to_naive_local(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt
        return dt.astimezone(_tz_offset).replace(tzinfo=None)

    @staticmethod
    def _resolve_cash_handling(
        payment_method: str,
        total_collected: float,
        amount_tendered: float | None,
    ) -> tuple[float, float]:
        """Calcula autoritativamente amount_tendered y change_given en el backend."""
        total = round(total_collected, 2)
        if payment_method != "CASH" or amount_tendered is None:
            return total, 0.0

        tendered = round(amount_tendered, 2)
        change = round(tendered - total, 2) if tendered >= total else 0.0
        return tendered, change

    def _prepare_sale_items(
        self,
        items_data: list[SaleItemCreate],
        allow_below_minimum: bool,
    ) -> tuple[list[dict[str, Any]], float, float]:
        """Valida stock, mínimos y costos unitarios para una lista de ítems."""
        if not items_data:
            raise BadRequestException(
                detail="Una venta debe contener al menos un producto."
            )

        products = self._load_products_by_ids(
            {item_data.product_id for item_data in items_data}
        )
        prepared_items: list[dict[str, Any]] = []
        total_items_price = 0.0
        total_cost = 0.0
        requested_by_product: dict[UUID, int] = {}

        for item_data in items_data:
            product = products.get(item_data.product_id)
            if not product:
                raise NotFoundException(
                    detail=f"Producto con ID '{item_data.product_id}' no encontrado"
                )

            cumulative_qty = (
                requested_by_product.get(product.id, 0) + item_data.quantity
            )
            if product.available_quantity < cumulative_qty:
                msg = (
                    f"Stock insuficiente para '{product.name}'. "
                    f"Disponible: {product.available_quantity}, "
                    f"Solicitado: {cumulative_qty}"
                )
                raise BadRequestException(detail=msg)
            requested_by_product[product.id] = cumulative_qty

            effective_min = product.effective_minimum_price
            if (
                effective_min > 0
                and item_data.unit_price < effective_min
                and not allow_below_minimum
            ):
                msg = (
                    f"Precio pactado ({item_data.unit_price}) menor al mínimo "
                    f"({effective_min}) para '{product.name}'. "
                    "Requiere autorización (allow_below_minimum=True)."
                )
                raise BadRequestException(detail=msg)

            if product.cost_price is not None:
                unit_cost = product.cost_price
            else:
                unit_cost = product.batch.unit_cost if product.batch else 0.0

            item_total_price = round(item_data.unit_price * item_data.quantity, 2)
            item_total_cost = round(unit_cost * item_data.quantity, 2)
            item_net_margin = round(item_total_price - item_total_cost, 2)

            total_items_price += item_total_price
            total_cost += item_total_cost

            prepared_items.append(
                {
                    "product": product,
                    "quantity": item_data.quantity,
                    "unit_price": item_data.unit_price,
                    "unit_cost": unit_cost,
                    "total_price": item_total_price,
                    "net_margin": item_net_margin,
                }
            )

        return prepared_items, total_items_price, total_cost

    @staticmethod
    def _recompute_product_stock(product: Product) -> None:
        """Recalcula available_quantity y status físico tras modificar sold_quantity."""
        product.recompute_stock_and_status()

    @staticmethod
    def _product_load_options(*, with_images: bool = False) -> list[Any]:
        """Opciones de eager-load de Product compartidas por los paths de venta."""
        master_option: Any = selectinload(Product.master_product)  # type: ignore[arg-type]
        if with_images:
            master_option = master_option.selectinload(
                ProductMaster.images  # type: ignore[arg-type]
            )
        return [master_option, selectinload(Product.batch)]  # type: ignore[arg-type]

    def _load_products_by_ids(self, ids: set[UUID]) -> dict[UUID, Product]:
        """Carga productos con ficha maestra y lote en 3 queries fijas (sin N+1)."""
        if not ids:
            return {}
        stmt = (
            select(Product)
            .where(col(Product.id).in_(ids))
            .options(*self._product_load_options())
        )
        return {product.id: product for product in self.session.exec(stmt).all()}

    @staticmethod
    def _register_affected(
        product: Product, batch_ids: set[UUID], round_ids: set[UUID]
    ) -> None:
        """Acumula lote y ronda afectados usando el lote ya precargado."""
        if product.batch_id:
            batch_ids.add(product.batch_id)
            if product.batch and product.batch.investment_round_id:
                round_ids.add(product.batch.investment_round_id)

    def _restore_items_stock(
        self, sale_items: Sequence[SaleItem]
    ) -> tuple[set[UUID], set[UUID]]:
        """Devuelve al almacén las unidades vendidas de los ítems indicados."""
        batch_ids: set[UUID] = set()
        round_ids: set[UUID] = set()
        products = self._load_products_by_ids({item.product_id for item in sale_items})
        for item in sale_items:
            product = products.get(item.product_id)
            if product:
                product.sold_quantity = max(0, product.sold_quantity - item.quantity)
                self._recompute_product_stock(product)
                self.session.add(product)
                self._register_affected(product, batch_ids, round_ids)
        return batch_ids, round_ids

    def _apply_prepared_items(
        self, sale_id: UUID, prepared_items: list[dict[str, Any]]
    ) -> tuple[set[UUID], set[UUID]]:
        """Persiste los SaleItem y descuenta el inventario atómicamente."""
        batch_ids: set[UUID] = set()
        round_ids: set[UUID] = set()
        for p_item in prepared_items:
            product: Product = p_item["product"]
            sale_item = SaleItem(
                sale_id=sale_id,
                product_id=product.id,
                quantity=p_item["quantity"],
                unit_price=p_item["unit_price"],
                unit_cost=p_item["unit_cost"],
                total_price=p_item["total_price"],
                net_margin=p_item["net_margin"],
            )
            self.session.add(sale_item)

            product.sold_quantity += p_item["quantity"]
            self._recompute_product_stock(product)
            self.session.add(product)
            self._register_affected(product, batch_ids, round_ids)
        return batch_ids, round_ids

    def _sync_affected_batches_and_rounds(
        self, batch_ids: set[UUID], round_ids: set[UUID], *, commit: bool = True
    ) -> None:
        if batch_ids:
            from app.modules.commerce.batches.service import BatchService

            batch_service = BatchService(self.session)
            for b_id in batch_ids:
                batch_service.sync_financial_status(b_id, commit=commit)

        if round_ids:
            from app.modules.commerce.rounds.service import InvestmentRoundService

            round_service = InvestmentRoundService(self.session)
            for r_id in round_ids:
                round_service.recalculate_round(r_id, commit=commit)

    _SALE_NUMBER_MAX_ATTEMPTS = 3

    @staticmethod
    def _is_sale_number_conflict(exc: BadRequestException) -> bool:
        """Detecta si el fallo atómico provino del UNIQUE de sale_number."""
        cause = exc.__cause__
        if not isinstance(cause, IntegrityError):
            return False
        return "sale_number" in str(cause.orig).lower()

    def create(self, data: SaleCreate) -> Sale:
        """Registra una venta de forma atómica y reintenta ante colisión de folio.

        El número de venta lo asigna siempre el backend, nunca el cliente.
        """
        for attempt in range(self._SALE_NUMBER_MAX_ATTEMPTS):
            try:
                return self._create_once(data)
            except BadRequestException as exc:
                if not self._is_sale_number_conflict(exc):
                    raise
                if attempt == self._SALE_NUMBER_MAX_ATTEMPTS - 1:
                    raise
        raise BadRequestException(detail="No se pudo asignar un número de venta único.")

    def _create_once(self, data: SaleCreate) -> Sale:
        with atomic(
            self.session,
            "No se pudo registrar la venta por un conflicto de datos.",
        ):
            # 1. Validation & Pre-computation phase
            prepared_items, total_items_price, total_cost = self._prepare_sale_items(
                data.items, data.allow_below_minimum
            )

            # 2. Determine final financial totals
            final_collected = (
                data.total_collected
                if data.total_collected is not None
                else round(total_items_price, 2)
            )
            store_delivery = (
                data.delivery_cost if data.delivery_cost_paid_by == "STORE" else 0.0
            )
            net_profit = round(final_collected - total_cost - store_delivery, 2)

            # 3. Atomic sale_number assignment (server-side only)
            sale_number = self.get_next_sale_number()

            # 4. Handle cash tendered and change given (siempre calculado en backend)
            amount_tendered, change_given = self._resolve_cash_handling(
                data.payment_method,
                final_collected,
                data.amount_tendered,
            )

            sale_date = (
                self._to_naive_local(data.sale_date)
                if data.sale_date
                else get_current_time()
            )

            # 5. Sincronizar nombre del canal si se especificó channel_id
            channel = data.channel
            if data.channel_id:
                from app.modules.commerce.channels.models import SalesChannel

                ch = self.session.get(SalesChannel, data.channel_id)
                if ch and ch.name:
                    channel = ch.name

            # 6. Persist sale, items, stock and financial rollups atomically
            sale = Sale(
                sale_number=sale_number,
                sheet_sale_id=data.sheet_sale_id,
                sale_date=sale_date,
                customer_name=data.customer_name,
                customer_phone=data.customer_phone,
                channel_id=data.channel_id,
                channel=channel,
                payment_method=data.payment_method,
                payment_status=data.payment_status,
                delivery_modality=data.delivery_modality,
                delivery_address=data.delivery_address,
                delivery_cost=data.delivery_cost,
                delivery_cost_paid_by=data.delivery_cost_paid_by,
                delivery_status=data.delivery_status,
                amount_tendered=amount_tendered,
                change_given=change_given,
                total_collected=final_collected,
                total_cost=round(total_cost, 2),
                net_profit=net_profit,
                currency=data.currency or "BOB",
                observations=data.observations,
            )
            self.session.add(sale)
            self.session.flush()  # Generate sale.id

            affected_batch_ids, affected_round_ids = self._apply_prepared_items(
                sale.id, prepared_items
            )
            self._sync_affected_batches_and_rounds(
                affected_batch_ids, affected_round_ids, commit=False
            )

        return self._reload_sale(sale)

    @staticmethod
    def _parse_optional_uuid(value: str) -> UUID | None:
        try:
            return UUID(value.strip())
        except ValueError:
            return None

    @classmethod
    def _resolve_filters_and_extra(
        cls,
        filters: BaseFilterParams | Mapping[str, Any] | None,
        channel: str | None,
        payment_status: str | None,
        delivery_status: str | None,
    ) -> tuple[dict[str, Any], list[Any] | None]:
        merged: dict[str, Any] = (
            filters.to_filter_dict()
            if isinstance(filters, BaseFilterParams)
            else dict(filters or {})
        )
        if channel is not None:
            merged.setdefault("channel", channel)
        if payment_status is not None:
            merged.setdefault("payment_status", payment_status)
        if delivery_status is not None:
            merged.setdefault("delivery_status", delivery_status)

        extra_filters: list[Any] = []
        raw_channel = merged.get("channel")
        if isinstance(raw_channel, str):
            ch_uuid = cls._parse_optional_uuid(raw_channel)
            if ch_uuid is not None:
                merged.pop("channel", None)
                extra_filters.append(
                    or_(
                        col(Sale.channel_id) == ch_uuid,
                        col(Sale.channel) == raw_channel,
                    )
                )

        raw_channels = merged.get("channels")
        if isinstance(raw_channels, list) and raw_channels:
            uuid_vals = [
                u for item in raw_channels if (u := cls._parse_optional_uuid(str(item)))
            ]
            if uuid_vals:
                merged.pop("channels", None)
                str_vals = [str(item) for item in raw_channels]
                extra_filters.append(
                    or_(
                        col(Sale.channel_id).in_(uuid_vals),
                        col(Sale.channel).in_(str_vals),
                    )
                )

        batch_id = merged.pop("batch_id", None)
        costing_method = merged.pop("costing_method", None)
        master_product_id = merged.pop("master_product_id", None)
        product_id = merged.pop("product_id", None)
        item_rel_filter = SaleRepository.build_item_relation_filter(
            batch_id=batch_id,
            costing_method=costing_method,
            master_product_id=master_product_id,
            product_id=product_id,
        )
        if item_rel_filter is not None:
            extra_filters.append(item_rel_filter)

        return merged, (extra_filters or None)

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "desc",
        search: str | None = None,
        channel: str | None = None,
        payment_status: str | None = None,
        delivery_status: str | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> Sequence[Sale]:
        resolved_filters, extra_filters = self._resolve_filters_and_extra(
            filters, channel, payment_status, delivery_status
        )

        # Default sort by sale_number desc (latest sale first) if not specified
        if not sort_by:
            sort_by = "sale_number"
            sort_order = "desc"

        return self.repository.get_all(
            offset,
            limit,
            sort_by,
            sort_order,
            search,
            extra_filters=extra_filters,
            filters=resolved_filters,
        )

    def get_by_id(self, id: UUID) -> Sale | None:
        return self.repository.get_with_details(id)

    def _reload_sale(self, sale: Sale) -> Sale:
        """Recarga la venta con relaciones precargadas para serializar sin N+1."""
        return self.get_by_id(sale.id) or sale

    def update(self, id: UUID, data: dict) -> Sale | None:
        sale = self.repository.get_by_id_for_update(id)
        if not sale:
            return None

        self._normalize_sale_update(data)
        new_items_raw = data.pop("items", None)
        allow_below_minimum = bool(data.pop("allow_below_minimum", False))

        with atomic(
            self.session,
            "No se pudo actualizar la venta por un conflicto de datos.",
        ):
            affected_batch_ids, affected_round_ids = self._mutate_sale_items(
                sale, new_items_raw, allow_below_minimum, data
            )
            self._resolve_sale_financials(sale, data)
            for key, value in data.items():
                setattr(sale, key, value)
            self.session.add(sale)
            self._sync_affected_batches_and_rounds(
                affected_batch_ids, affected_round_ids, commit=False
            )

        return self._reload_sale(sale)

    def _normalize_sale_update(self, data: dict) -> None:
        """Normaliza fecha y canal antes de persistir la actualización."""
        if "sale_date" in data:
            if data["sale_date"] is None:
                data.pop("sale_date")
            else:
                data["sale_date"] = self._to_naive_local(data["sale_date"])

        if data.get("channel_id"):
            from app.modules.commerce.channels.models import SalesChannel

            channel = self.session.get(SalesChannel, data["channel_id"])
            if channel and channel.name:
                data["channel"] = channel.name

    @staticmethod
    def _status_or_method_changed(sale: Sale, data: dict) -> bool:
        for field in ("payment_status", "payment_method"):
            value = data.get(field)
            if value is not None and value != getattr(sale, field):
                return True
        return False

    def _mutate_sale_items(
        self,
        sale: Sale,
        new_items_raw: list[Any] | None,
        allow_below_minimum: bool,
        data: dict,
    ) -> tuple[set[UUID], set[UUID]]:
        """Reemplaza ítems/stock y devuelve lotes y rondas afectados."""
        if new_items_raw is not None:
            parsed_items = [
                item if isinstance(item, SaleItemCreate) else SaleItemCreate(**item)
                for item in new_items_raw
            ]
            if not parsed_items:
                raise BadRequestException(
                    detail="Una venta debe contener al menos un producto."
                )

            existing_items = list(sale.items)
            old_batch_ids, old_round_ids = self._restore_items_stock(existing_items)
            for old_item in existing_items:
                self.session.delete(old_item)
            self.session.flush()
            self.session.expire(sale, ["items"])

            prepared_items, total_items_price, total_cost = self._prepare_sale_items(
                parsed_items, allow_below_minimum
            )
            new_batch_ids, new_round_ids = self._apply_prepared_items(
                sale.id, prepared_items
            )

            data["total_collected"] = round(total_items_price, 2)
            data["total_cost"] = round(total_cost, 2)
            return old_batch_ids | new_batch_ids, old_round_ids | new_round_ids

        affected_batch_ids: set[UUID] = set()
        affected_round_ids: set[UUID] = set()
        if self._status_or_method_changed(sale, data):
            items = list(sale.items)
            products = self._load_products_by_ids({item.product_id for item in items})
            for item in items:
                product = products.get(item.product_id)
                if product:
                    self._register_affected(
                        product, affected_batch_ids, affected_round_ids
                    )
        return affected_batch_ids, affected_round_ids

    def _resolve_sale_financials(self, sale: Sale, data: dict) -> None:
        """Recalcula efectivo, vuelto y utilidad neta de forma autoritativa."""
        total_collected = data.get("total_collected", sale.total_collected)
        total_cost = data.get("total_cost", sale.total_cost)

        payment_method = data.get("payment_method", sale.payment_method)
        if "amount_tendered" in data:
            incoming_tendered = data["amount_tendered"]
        elif payment_method == "CASH":
            incoming_tendered = sale.amount_tendered
        else:
            incoming_tendered = None

        amount_tendered, change_given = self._resolve_cash_handling(
            payment_method, total_collected, incoming_tendered
        )
        data["amount_tendered"] = amount_tendered
        data["change_given"] = change_given

        delivery_cost = (
            data["delivery_cost"]
            if "delivery_cost" in data and data["delivery_cost"] is not None
            else sale.delivery_cost
        )
        paid_by = data.get("delivery_cost_paid_by", sale.delivery_cost_paid_by)
        store_delivery = delivery_cost if paid_by == "STORE" else 0.0
        data["net_profit"] = round(total_collected - total_cost - store_delivery, 2)

    def delete(self, id: UUID) -> bool:
        sale = self.repository.get_by_id_for_update(id)
        if not sale:
            return False

        with atomic(
            self.session,
            "No se puede eliminar la venta porque tiene registros dependientes "
            "asociados.",
        ):
            existing_items = list(sale.items)
            affected_batch_ids, affected_round_ids = self._restore_items_stock(
                existing_items
            )
            for item in existing_items:
                self.session.delete(item)
            self.session.flush()
            self.session.expire(sale, ["items"])

            self.session.delete(sale)
            self._sync_affected_batches_and_rounds(
                affected_batch_ids, affected_round_ids, commit=False
            )
        return True

    def count(
        self,
        search: str | None = None,
        channel: str | None = None,
        payment_status: str | None = None,
        delivery_status: str | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> int:
        resolved_filters, extra_filters = self._resolve_filters_and_extra(
            filters, channel, payment_status, delivery_status
        )
        return self.repository.count(
            search=search, extra_filters=extra_filters, filters=resolved_filters
        )

    def get_available_products(
        self,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AvailableProductForSale]:
        """Obtiene productos físicos para venta (stock > 0 y status=AVAILABLE).

        Permite búsqueda por nombre, código, marca, modelo o #item_number (#54).
        """
        stmt = (
            select(Product)
            .join(ProductMaster)
            .options(*self._product_load_options(with_images=True))
            .where(
                Product.status == "AVAILABLE",
                Product.available_quantity > 0,
            )
        )
        if search:
            cleaned = search.strip()
            if cleaned:
                search_filters: list[Any] = [
                    col(Product.master_product_id).in_(
                        build_product_master_id_subquery(cleaned)
                    ),
                    accent_insensitive_ilike(col(Product.variant_name), cleaned),
                ]
                num = parse_search_int(cleaned, prefixes=("#", "NOV-"))
                if num is not None:
                    search_filters.append(col(Product.sheet_row_id) == num)
                stmt = stmt.where(or_(*search_filters))

        stmt = (
            stmt.order_by(
                col(ProductMaster.item_number).asc(), col(Product.created_at).desc()
            )
            .offset(offset)
            .limit(limit)
        )
        products = self.session.exec(stmt).all()
        result: list[AvailableProductForSale] = []
        for p in products:
            item_prefix = f"#{p.item_number} · " if p.item_number else ""
            variant_str = f" ({p.variant_name})" if p.variant_name else ""
            display_name = f"{item_prefix}{p.name}{variant_str}"
            result.append(
                AvailableProductForSale(
                    id=p.id,
                    master_product_id=p.master_product_id,
                    item_number=p.item_number,
                    code=p.master_code,
                    name=p.name,
                    display_name=display_name,
                    variant_name=p.variant_name,
                    batch_code=p.batch_code,
                    batch_name=p.batch_name,
                    available_quantity=p.available_quantity,
                    published_price=p.effective_published_price,
                    minimum_price=p.effective_minimum_price,
                    official_price=p.official_price,
                    discount_margin=p.discount_margin,
                    currency=p.currency,
                    image_url=p.image_url,
                )
            )
        return result
