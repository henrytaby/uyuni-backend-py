from typing import Any, Mapping, Sequence
from uuid import UUID

from sqlmodel import Session, col, func, select

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.filters import BaseFilterParams
from app.core.storage.asset_deletion import AssetDeletionService
from app.core.transactions import atomic
from app.modules.commerce.product_masters.models import (
    ProductMaster,
    ProductMasterImage,
)
from app.modules.commerce.products.models import Product
from app.modules.commerce.products.repository import ProductRepository

_PRORATED_COSTING_METHODS = ("WEIGHTED_RETAIL", "FLAT_AVERAGE")
_DIRECT_PURCHASE_FIELDS = ("purchase_date", "supplier_name", "supplier_phone")


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class ProductService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = ProductRepository(session)

    def _is_prorated_batch(self, batch_id: UUID | None) -> bool:
        if not batch_id:
            return False
        from app.modules.commerce.batches.models import Batch

        batch = self.session.get(Batch, batch_id)
        return batch is not None and batch.costing_method in _PRORATED_COSTING_METHODS

    @staticmethod
    def _clear_direct_purchase_fields(product: Product) -> None:
        product.purchase_date = None
        product.supplier_name = None
        product.supplier_phone = None

    def create(self, data: Product) -> Product:
        data.supplier_name = _clean_optional_text(data.supplier_name)
        data.supplier_phone = _clean_optional_text(data.supplier_phone)
        if self._is_prorated_batch(data.batch_id):
            self._clear_direct_purchase_fields(data)

        # Heredar precios de la Ficha Maestra si no se enviaron
        if data.master_product_id:
            master = self.session.get(ProductMaster, data.master_product_id)
            if master:
                if data.published_price is None or data.published_price <= 0:
                    data.published_price = master.published_price
                if data.minimum_price is None or data.minimum_price <= 0:
                    data.minimum_price = master.minimum_price

        # Calculate available quantity and commercial status automatically
        data.recompute_stock_and_status()

        with atomic(
            self.session,
            "No se pudo crear el producto por un conflicto de datos.",
        ):
            created = self.repository.create(data, commit=False)
            if created.batch_id:
                from app.modules.commerce.batches.service import BatchService

                BatchService(self.session).recalculate_from_products(
                    created.batch_id, commit=False
                )

        return created

    def _resolve_filters_and_extra(
        self,
        filters: BaseFilterParams | Mapping[str, Any] | None,
        batch_id: UUID | None,
        master_product_id: UUID | None,
        status: str | None,
    ) -> tuple[dict[str, Any], list[Any] | None]:
        merged: dict[str, Any] = (
            filters.to_filter_dict()
            if isinstance(filters, BaseFilterParams)
            else dict(filters or {})
        )
        if batch_id is not None:
            merged.setdefault("batch_id", batch_id)
        if master_product_id is not None:
            merged.setdefault("master_product_id", master_product_id)
        if status is not None:
            merged.setdefault("status", status)

        extra_filters = self.repository.build_extra_filters(
            category_id=merged.get("category_id"),
            category_ids=merged.get("category_ids"),
            storage_location_id=merged.get("storage_location_id"),
            storage_location_ids=merged.get("storage_location_ids"),
            stock_status=merged.get("stock_status"),
            min_price=merged.get("min_price"),
            max_price=merged.get("max_price"),
        )
        return merged, extra_filters

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
        batch_id: UUID | None = None,
        master_product_id: UUID | None = None,
        status: str | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> Sequence[Product]:
        resolved_filters, extra_filters = self._resolve_filters_and_extra(
            filters, batch_id, master_product_id, status
        )

        return self.repository.get_all(
            offset,
            limit,
            sort_by,
            sort_order,
            search,
            extra_filters=extra_filters,
            filters=resolved_filters,
        )

    def get_by_id(self, id: UUID) -> Product | None:
        return self.repository.get_by_id(id)

    def get_by_sku(self, sku: str) -> Product | None:
        stmt = (
            select(Product)
            .join(ProductMaster)
            .where(ProductMaster.code == sku)
            .limit(1)
        )
        return self.session.exec(stmt).first()

    def _batch_counts_synced_with_products(self, batch_id: UUID | None) -> bool:
        """Indica si el conteo del lote coincide con los productos registrados."""
        if not batch_id:
            return False
        from app.modules.commerce.batches.models import Batch

        batch = self.session.get(Batch, batch_id)
        if not batch:
            return False
        total_initial = self.session.exec(
            select(func.coalesce(func.sum(Product.initial_quantity), 0)).where(
                Product.batch_id == batch_id
            )
        ).one()
        return batch.initial_items_count <= int(total_initial)

    def update(self, id: UUID, data: dict) -> Product | None:
        product = self.repository.get_by_id(id)
        if not product:
            return None

        old_batch_id = product.batch_id
        force_old_batch = self._batch_counts_synced_with_products(old_batch_id)

        # Proteger campos derivados contra manipulaciones manuales en payload
        data.pop("sold_quantity", None)
        data.pop("available_quantity", None)
        data.pop("status", None)

        # Si el lote destino es de prorrateo (ej. Amazon WEIGHTED_RETAIL),
        # cost_price y procedencia directa por ítem no son editables a mano
        target_batch_id = data.get("batch_id", old_batch_id)
        target_is_prorated = self._is_prorated_batch(target_batch_id)
        if target_is_prorated:
            data.pop("cost_price", None)
            for field in _DIRECT_PURCHASE_FIELDS:
                data.pop(field, None)

        for field in ("supplier_name", "supplier_phone"):
            if field in data:
                data[field] = _clean_optional_text(data[field])

        for key, value in data.items():
            setattr(product, key, value)

        if old_batch_id != product.batch_id:
            if target_is_prorated:
                self._clear_direct_purchase_fields(product)
            if "cost_price" not in data and (
                product.batch_id is None or target_is_prorated
            ):
                product.cost_price = None

        # Recalculate available stock and status
        product.recompute_stock_and_status()

        from app.modules.commerce.batches.service import BatchService

        batch_service = BatchService(self.session)
        with atomic(
            self.session,
            "No se pudo actualizar el producto por un conflicto de datos.",
        ):
            self.session.add(product)
            if product.batch_id:
                same_batch = product.batch_id == old_batch_id
                batch_service.recalculate_from_products(
                    product.batch_id,
                    force_product_counts=(force_old_batch if same_batch else False),
                    commit=False,
                )
            if old_batch_id and old_batch_id != product.batch_id:
                batch_service.recalculate_from_products(
                    old_batch_id,
                    force_product_counts=force_old_batch,
                    commit=False,
                )

        self.session.refresh(product)
        return product

    def delete(self, id: UUID) -> bool:
        product = self.repository.get_by_id_for_update(id)
        if not product:
            return False

        from app.modules.commerce.sales.models import SaleItem

        sales_count = self.session.exec(
            select(func.count(col(SaleItem.id))).where(SaleItem.product_id == id)
        ).one()

        if sales_count > 0:
            raise BadRequestException(
                detail=(
                    f"No se puede eliminar el producto porque tiene "
                    f"{sales_count} venta(s) registrada(s). "
                    "Elimine las ventas asociadas primero."
                )
            )
        if product.sold_quantity > 0:
            raise BadRequestException(
                detail=(
                    "No se puede eliminar el producto porque registra "
                    f"{product.sold_quantity} unidad(es) vendida(s)."
                )
            )

        images = self.session.exec(
            select(ProductMasterImage).where(ProductMasterImage.product_id == id)
        ).all()
        public_ids = [img.public_id for img in images if img.public_id]

        batch_id = product.batch_id
        force_batch_counts = self._batch_counts_synced_with_products(batch_id)
        with atomic(
            self.session,
            "No se puede eliminar el producto porque tiene registros "
            "dependientes asociados.",
        ):
            success = self.repository.delete(id, commit=False)
            if success and batch_id:
                from app.modules.commerce.batches.service import BatchService

                BatchService(self.session).recalculate_from_products(
                    batch_id,
                    force_product_counts=force_batch_counts,
                    commit=False,
                )
            if success:
                AssetDeletionService(self.session).enqueue(
                    public_ids, reason="product_deleted"
                )

        return success

    def count(
        self,
        search: str | None = None,
        batch_id: UUID | None = None,
        master_product_id: UUID | None = None,
        status: str | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> int:
        resolved_filters, extra_filters = self._resolve_filters_and_extra(
            filters, batch_id, master_product_id, status
        )

        return self.repository.count(
            search=search, extra_filters=extra_filters, filters=resolved_filters
        )

    def get_images(self, product_id: UUID) -> list[ProductMasterImage]:
        prod = self.get_by_id(product_id)
        if not prod:
            raise NotFoundException(f"Producto físico {product_id} no encontrado")

        stmt = (
            select(ProductMasterImage)
            .where(ProductMasterImage.product_id == product_id)
            .order_by(
                col(ProductMasterImage.sort_order).asc(),
                col(ProductMasterImage.created_at).asc(),
            )
        )
        return list(self.session.exec(stmt).all())

    def add_images(
        self,
        product_id: UUID,
        files_data: list[dict[str, Any]],
        is_public: bool = False,
    ) -> list[ProductMasterImage]:
        prod = self.get_by_id(product_id)
        if not prod:
            raise NotFoundException(f"Producto físico {product_id} no encontrado")

        from app.modules.commerce.product_masters.service import (
            ProductMasterService,
        )

        master_service = ProductMasterService(self.session)
        return master_service.add_images(
            master_id=prod.master_product_id,
            files_data=files_data,
            image_type="REAL",
            is_cover=False,
            product_id=prod.id,
            is_public=is_public,
        )

    def update_image(
        self, product_id: UUID, image_id: UUID, data: Any
    ) -> ProductMasterImage:
        prod = self.get_by_id(product_id)
        if not prod:
            raise NotFoundException(f"Producto físico {product_id} no encontrado")

        img = self.session.get(ProductMasterImage, image_id)
        if not img or img.product_id != product_id:
            raise NotFoundException(
                "Fotografía no encontrada para este producto físico"
            )

        from app.modules.commerce.product_masters.service import (
            ProductMasterService,
        )

        master_service = ProductMasterService(self.session)
        return master_service.update_image(prod.master_product_id, image_id, data)

    def delete_image(self, product_id: UUID, image_id: UUID) -> bool:
        prod = self.get_by_id(product_id)
        if not prod:
            raise NotFoundException(f"Producto físico {product_id} no encontrado")

        img = self.session.get(ProductMasterImage, image_id)
        if not img or img.product_id != product_id:
            raise NotFoundException(
                "Fotografía no encontrada para este producto físico"
            )

        from app.modules.commerce.product_masters.service import (
            ProductMasterService,
        )

        master_service = ProductMasterService(self.session)
        return master_service.delete_image(prod.master_product_id, image_id)

    def delete_images_bulk(self, product_id: UUID, image_ids: list[UUID]) -> int:
        prod = self.get_by_id(product_id)
        if not prod:
            raise NotFoundException(f"Producto físico {product_id} no encontrado")

        imgs = self.session.exec(
            select(ProductMasterImage).where(
                ProductMasterImage.product_id == product_id,
                col(ProductMasterImage.id).in_(image_ids),
            )
        ).all()

        deleted_count = 0
        public_ids: list[str] = []
        for img in imgs:
            if img.public_id:
                public_ids.append(img.public_id)
            self.session.delete(img)
            deleted_count += 1

        AssetDeletionService(self.session).enqueue(
            public_ids, reason="product_image_deleted"
        )
        self.session.commit()
        return deleted_count

    def reorder_images(
        self, product_id: UUID, items: Sequence[Any]
    ) -> list[ProductMasterImage]:
        prod = self.get_by_id(product_id)
        if not prod:
            raise NotFoundException(f"Producto físico {product_id} no encontrado")

        for item in items:
            img = self.session.get(ProductMasterImage, item.id)
            if img and img.product_id == product_id:
                img.sort_order = item.sort_order
                self.session.add(img)

        self.session.commit()
        return self.get_images(product_id)
