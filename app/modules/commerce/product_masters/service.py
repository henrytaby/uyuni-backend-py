import urllib.parse
import urllib.request
from typing import Any, Mapping, Sequence
from uuid import UUID

import structlog
from sqlalchemy import text
from sqlalchemy.orm.exc import StaleDataError
from sqlmodel import Session, col, func, or_, select

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.filters import BaseFilterParams
from app.core.storage.asset_deletion import AssetDeletionService
from app.core.storage.cloudinary_service import cloudinary_service
from app.core.transactions import atomic
from app.modules.commerce.product_masters.link_utils import (
    detect_portal,
    resolve_video_embed,
)
from app.modules.commerce.product_masters.models import (
    ProductImage,
    ProductMaster,
    ProductMasterExternalLink,
)
from app.modules.commerce.product_masters.repository import ProductMasterRepository
from app.modules.commerce.product_masters.schemas import (
    ProductImageReorderItem,
    ProductImageUpdate,
    ProductMasterExternalLinkReorderItem,
    ProductMasterExternalLinkUpdate,
)
from app.modules.commerce.products.models import Product

logger = structlog.get_logger(__name__)

ALLOWED_IMAGE_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "image/avif",
}
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "avif"}
MAX_IMAGE_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
VALID_IMAGE_TYPES = {"CATALOG", "REAL", "MARKETING", "BANNER"}
VALID_LINK_TYPES = ("REFERENCE", "MARKETPLACE", "VIDEO")

__all__ = ["ProductMasterService", "detect_portal", "resolve_video_embed"]


class ProductMasterService:
    def __init__(self, session: Session):
        self.session = session
        self.repository = ProductMasterRepository(session)

    def get_next_item_number(self) -> int:
        """Obtiene el siguiente número de catálogo de forma atómica.

        En PostgreSQL consume la secuencia nativa en memoria (cero riesgo de
        condición de carrera).
        En SQLite (entorno de pruebas) utiliza COALESCE(MAX, 0) + 1.
        """
        bind = self.session.get_bind()
        if bind and bind.dialect.name == "postgresql":
            res = self.session.execute(
                text("SELECT nextval('commerce_product_master_item_number_seq')")
            ).scalar_one()
            return int(res)

        # Fallback seguro para SQLite (test suite)
        max_num = (
            self.session.exec(select(func.max(ProductMaster.item_number))).one() or 0
        )
        return int(max_num) + 1

    def create(
        self,
        data: ProductMaster,
        initial_external_url: str | None = None,
        initial_marketplace_url: str | None = None,
    ) -> ProductMaster:
        # Banderas de evidencia multimedia/marketplace derivadas únicamente de links
        data.has_video = False
        data.is_published_marketplace = False

        # 1. Asignación atómica de item_number por el backend si no viene especificado
        if data.item_number is None or data.item_number <= 0:
            data.item_number = self.get_next_item_number()
        else:
            existing_num = self.repository.get_by_item_number(data.item_number)
            if existing_num:
                raise BadRequestException(
                    f"Ya existe una ficha maestra con el número #{data.item_number} "
                    f"({existing_num.name})"
                )

        # 2. Normalizar code: opcional (código de barras de fábrica o SKU)
        if data.code is not None:
            cleaned_code = data.code.strip()
            data.code = cleaned_code if cleaned_code else None

        if data.code:
            existing_code = self.repository.get_by_code(data.code)
            if existing_code:
                raise BadRequestException(
                    f"El código o código de barras '{data.code}' ya existe "
                    f"({existing_code.name})"
                )

        with atomic(
            self.session,
            "No se pudo crear la ficha maestra por un conflicto de datos.",
        ):
            created = self.repository.create(data, commit=False)

            # Registrar enlace primario de referencia inicial si vino en creación
            if initial_external_url and initial_external_url.strip():
                url_clean = initial_external_url.strip()
                portal, label = detect_portal(url_clean)
                link = ProductMasterExternalLink(
                    product_master_id=created.id,
                    url=url_clean,
                    portal=portal,
                    label=label,
                    link_type="REFERENCE",
                    is_primary=True,
                    is_public=True,
                    sort_order=1,
                )
                self.session.add(link)

            # Si se especificó initial_marketplace_url, registrar enlace marketplace
            if initial_marketplace_url and initial_marketplace_url.strip():
                mkt_clean = initial_marketplace_url.strip()
                portal, label = detect_portal(mkt_clean)
                mkt_label = (
                    label if label != "Sitio Oficial" else "Facebook Marketplace"
                )
                mkt_link = ProductMasterExternalLink(
                    product_master_id=created.id,
                    url=mkt_clean,
                    portal=portal,
                    label=mkt_label,
                    link_type="MARKETPLACE",
                    is_primary=True,
                    is_public=True,
                    sort_order=1,
                )
                self.session.add(mkt_link)
                if not created.is_published_marketplace:
                    created.is_published_marketplace = True
                    self.session.add(created)

        return created

    def get_by_id(self, id: UUID) -> ProductMaster | None:
        return self.repository.get_by_id(id)

    def get_by_item_number(self, item_number: int) -> ProductMaster | None:
        return self.repository.get_by_item_number(item_number)

    def get_by_code(self, code: str) -> ProductMaster | None:
        return self.repository.get_by_code(code)

    def resolve_by_identifier(self, identifier: str | int) -> ProductMaster | None:
        if isinstance(identifier, int):
            return self.get_by_item_number(identifier)

        raw = str(identifier).strip()
        found = self.get_by_code(raw)
        if found:
            return found

        # Tratar de interpretar como número ("53", "053", "NOV-053", "#53")
        cleaned = raw.upper()
        if cleaned.startswith("NOV-"):
            cleaned = cleaned.replace("NOV-", "")
        elif cleaned.startswith("#"):
            cleaned = cleaned.replace("#", "")

        try:
            num = int(cleaned)
            return self.get_by_item_number(num)
        except ValueError:
            return None

    @staticmethod
    def _merge_legacy_filters(
        filters: BaseFilterParams | Mapping[str, Any] | None,
        category_id: UUID | None,
        storage_location_id: UUID | None,
        is_active: bool | None,
    ) -> dict[str, Any]:
        merged: dict[str, Any] = (
            filters.to_filter_dict()
            if isinstance(filters, BaseFilterParams)
            else dict(filters or {})
        )
        if category_id is not None:
            merged.setdefault("category_id", category_id)
        if storage_location_id is not None:
            merged.setdefault("storage_location_id", storage_location_id)
        if is_active is not None:
            merged.setdefault("is_active", is_active)
        return merged

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
        category_id: UUID | None = None,
        storage_location_id: UUID | None = None,
        is_active: bool | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> Sequence[ProductMaster]:
        resolved_filters = self._merge_legacy_filters(
            filters, category_id, storage_location_id, is_active
        )

        return self.repository.get_all(
            offset=offset,
            limit=limit,
            sort_by=sort_by or "item_number",
            sort_order=sort_order,
            search=search,
            filters=resolved_filters,
        )

    def count(
        self,
        search: str | None = None,
        category_id: UUID | None = None,
        storage_location_id: UUID | None = None,
        is_active: bool | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> int:
        resolved_filters = self._merge_legacy_filters(
            filters, category_id, storage_location_id, is_active
        )

        return self.repository.count(search=search, filters=resolved_filters)

    def update(self, id: UUID, data: dict) -> ProductMaster | None:
        # item_number, cover_image_url, has_video e is_published_marketplace
        # son derivados/solo lectura en este endpoint:
        # - item_number es inmutable y autogenerado por secuencia
        # - cover_image_url se sincroniza automáticamente desde /images
        # - has_video e is_published_marketplace se sincronizan desde /links
        initial_url = data.pop("external_info_url", None)
        initial_mkt_url = data.pop("marketplace_url", None)
        data.pop("item_number", None)
        data.pop("cover_image_url", None)
        data.pop("has_video", None)
        data.pop("is_published_marketplace", None)

        if "code" in data:
            raw_code = data["code"]
            data["code"] = raw_code.strip() if raw_code and raw_code.strip() else None
            if data["code"]:
                existing_c = self.repository.get_by_code(data["code"])
                if existing_c and existing_c.id != id:
                    raise BadRequestException(
                        f"El código o código de barras '{data['code']}' ya está "
                        f"asignado a otra ficha maestra ({existing_c.name})"
                    )

        with atomic(
            self.session,
            "No se pudo actualizar la ficha maestra por un conflicto de datos.",
        ):
            updated = self.repository.update(id, data, commit=False)
            if updated and initial_url and initial_url.strip():
                self._sync_legacy_external_link(
                    id,
                    url=initial_url.strip(),
                    link_type="REFERENCE",
                )
            if updated and initial_mkt_url and initial_mkt_url.strip():
                self._sync_legacy_external_link(
                    id,
                    url=initial_mkt_url.strip(),
                    link_type="MARKETPLACE",
                )
        return updated

    def _sync_legacy_external_link(
        self,
        master_id: UUID,
        url: str,
        link_type: str,
    ) -> None:
        """Sincroniza enlaces heredados en PUT sin duplicar URLs existentes."""
        clean_url = url.strip()
        existing_links = self.get_external_links(master_id, link_type=link_type)
        matching_link = next(
            (lnk for lnk in existing_links if lnk.url.strip() == clean_url),
            None,
        )
        if matching_link is None:
            self.add_external_link(
                master_id,
                url=clean_url,
                link_type=link_type,
                is_primary=True,
                commit=False,
            )
            return

        if not matching_link.is_primary:
            for lnk in existing_links:
                should_be_primary = lnk.id == matching_link.id
                if lnk.is_primary != should_be_primary:
                    lnk.is_primary = should_be_primary
                    self.session.add(lnk)
            self.session.flush()

    def delete(self, id: UUID) -> bool:
        master = self.repository.get_by_id_for_update(id)
        if not master:
            return False

        prods_count = self.session.exec(
            select(func.count(col(Product.id))).where(Product.master_product_id == id)
        ).one()

        if prods_count > 0:
            raise BadRequestException(
                detail=(
                    f"No se puede eliminar la ficha maestra "
                    f"'#{master.item_number} - {master.name}' "
                    f"porque tiene {prods_count} producto(s) asociado(s). "
                    "Desvincule o elimine los productos primero."
                )
            )

        master_label = f"#{master.item_number} - {master.name}"
        public_ids = [
            img.public_id
            for img in self.get_images(id, include_all=True)
            if img.public_id
        ]

        with atomic(
            self.session,
            f"No se puede eliminar la ficha maestra '{master_label}' porque "
            "tiene registros dependientes asociados.",
        ):
            deleted = self.repository.delete(id, commit=False)
            if deleted:
                AssetDeletionService(self.session).enqueue(
                    public_ids, reason="product_master_deleted"
                )

        return deleted

    def get_stock_summary(self, master_id: UUID) -> dict[str, int]:
        statement = select(
            func.coalesce(func.sum(Product.available_quantity), 0),
            func.coalesce(func.sum(Product.sold_quantity), 0),
            func.coalesce(func.sum(Product.merma_quantity), 0),
        ).where(Product.master_product_id == master_id)

        result = self.session.exec(statement).first()
        if result:
            avail, sold, merma = result
            return {
                "available": int(avail),
                "sold": int(sold),
                "merma": int(merma),
            }
        return {"available": 0, "sold": 0, "merma": 0}

    # =========================================================================
    # MULTI-FOTOGRAFÍAS Y GESTIÓN MULTIMEDIA (CLOUDINARY)
    # =========================================================================

    def get_images(
        self,
        master_id: UUID,
        image_type: str | None = None,
        product_id: UUID | None = None,
        include_all: bool = False,
    ) -> Sequence[ProductImage]:
        statement = (
            select(ProductImage)
            .where(ProductImage.product_master_id == master_id)
            .order_by(
                col(ProductImage.sort_order).asc(),
                col(ProductImage.created_at).asc(),
            )
        )
        if image_type:
            statement = statement.where(ProductImage.image_type == image_type.upper())
        if product_id is not None:
            statement = statement.where(ProductImage.product_id == product_id)
        if not include_all and image_type is None and product_id is None:
            statement = statement.where(
                or_(
                    col(ProductImage.product_id).is_(None),
                    ProductImage.image_type == "CATALOG",
                )
            )
        return self.session.exec(statement).all()

    def add_images(
        self,
        master_id: UUID,
        files_data: list[dict[str, Any]],
        image_type: str = "CATALOG",
        is_cover: bool = False,
        product_id: UUID | None = None,
        is_public: bool | None = None,
    ) -> list[ProductImage]:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        norm_type = (image_type or "CATALOG").strip().upper()
        if norm_type not in VALID_IMAGE_TYPES:
            raise BadRequestException(
                f"Tipo de imagen '{image_type}' inválido. "
                f"Valores permitidos: {', '.join(sorted(VALID_IMAGE_TYPES))}"
            )

        if is_public is not None:
            img_is_public = is_public
        else:
            img_is_public = True if norm_type == "CATALOG" else False

        if product_id:
            prod = self.session.get(Product, product_id)
            if not prod or prod.master_product_id != master_id:
                raise BadRequestException(
                    f"El producto físico {product_id} no pertenece a esta ficha maestra"
                )

        if not files_data:
            raise BadRequestException(
                "No se proporcionaron archivos de imagen para subir"
            )

        # 1. Validación previa de cada archivo
        for f in files_data:
            content = f.get("content", b"")
            content_type = f.get("content_type", "")
            filename = f.get("filename", "")

            if len(content) == 0:
                raise BadRequestException(f"El archivo '{filename}' está vacío")

            if len(content) > MAX_IMAGE_FILE_SIZE_BYTES:
                raise BadRequestException(
                    f"El archivo '{filename}' supera el límite máximo de 10 MB"
                )

            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if (
                content_type not in ALLOWED_IMAGE_MIME_TYPES
                and ext not in ALLOWED_IMAGE_EXTENSIONS
            ):
                raise BadRequestException(
                    f"Formato no permitido para '{filename}': {content_type}. "
                    "Formatos aceptados: JPG, PNG, WEBP, GIF, AVIF"
                )

        # 2. Subida a Cloudinary bajo jerarquía: products/{item_number}/{image_type}
        item_folder = (
            str(master.item_number) if master.item_number is not None else "general"
        )
        target_folder = f"products/{item_folder}/{norm_type.lower()}"

        max_order = (
            self.session.exec(
                select(func.max(ProductImage.sort_order)).where(
                    ProductImage.product_master_id == master_id
                )
            ).one()
            or 0
        )
        current_order = int(max_order)

        existing_cover = self.session.exec(
            select(ProductImage).where(
                ProductImage.product_master_id == master_id,
                ProductImage.is_cover == True,  # noqa: E712
            )
        ).first()
        has_cover = bool(existing_cover or master.cover_image_url)

        created_images: list[ProductImage] = []
        uploaded_public_ids: list[str] = []
        uploaded_results: list[dict[str, Any]] = []

        # 2.a Subida a Cloudinary fuera de la transacción de BD: las llamadas de
        # red no deben mantener abierta la conexión ni bloqueos de fila.
        try:
            for f in files_data:
                upload_res = cloudinary_service.upload_image(
                    file_bytes=f["content"],
                    filename=f["filename"],
                    folder=target_folder,
                )
                uploaded_results.append(upload_res)
                if upload_res.get("public_id"):
                    uploaded_public_ids.append(upload_res["public_id"])
        except Exception:
            self._discard_uploaded_assets(uploaded_public_ids)
            raise

        # 2.b Persistencia atómica de los registros ya subidos.
        try:
            with atomic(
                self.session,
                "No se pudieron registrar las imágenes por un conflicto de datos.",
            ):
                for idx, (f, upload_res) in enumerate(
                    zip(files_data, uploaded_results, strict=True)
                ):
                    current_order += 1
                    make_cover = False
                    if is_cover and idx == 0 and norm_type == "CATALOG":
                        make_cover = True
                    elif not has_cover and idx == 0 and norm_type == "CATALOG":
                        make_cover = True

                    if make_cover:
                        all_current_covers = self.session.exec(
                            select(ProductImage).where(
                                ProductImage.product_master_id == master_id,
                                ProductImage.is_cover == True,  # noqa: E712
                            )
                        ).all()
                        for c in all_current_covers:
                            c.is_cover = False
                            self.session.add(c)

                        master.cover_image_url = upload_res["url"]
                        self.session.add(master)
                        has_cover = True

                    img = ProductImage(
                        product_master_id=master.id,
                        product_id=product_id,
                        url=upload_res["url"],
                        public_id=upload_res["public_id"],
                        image_type=norm_type,
                        title=f.get("title") or f["filename"],
                        original_filename=f["filename"],
                        file_size_bytes=upload_res.get("bytes"),
                        width=upload_res.get("width"),
                        height=upload_res.get("height"),
                        format=upload_res.get("format"),
                        is_cover=make_cover,
                        is_public=img_is_public,
                        sort_order=current_order,
                    )
                    self.session.add(img)
                    created_images.append(img)
        except Exception:
            self._discard_uploaded_assets(uploaded_public_ids)
            raise

        for img in created_images:
            self.session.refresh(img)

        return created_images

    def _discard_uploaded_assets(self, public_ids: list[str]) -> None:
        """Encola y confirma el borrado de assets subidos sin registro en BD.

        Debe confirmarse: el `atomic` que falló ya revirtió la sesión y
        `get_session` no hace commit al cerrar, así que sin este commit las
        filas del outbox se perderían y los assets quedarían huérfanos.
        """
        if not public_ids:
            return
        AssetDeletionService(self.session).enqueue(
            public_ids, reason="product_master_image_orphan"
        )
        self.session.commit()

    def set_cover_image(self, master_id: UUID, image_id: UUID) -> ProductImage:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        target_img = self.session.get(ProductImage, image_id)
        if not target_img or target_img.product_master_id != master_id:
            raise NotFoundException("Fotografía no encontrada para esta ficha maestra")

        with atomic(
            self.session,
            "No se pudo actualizar la portada por un conflicto de datos.",
        ):
            self._apply_cover_selection(master, image_id, target_img.url)

        self.session.refresh(target_img)
        return target_img

    def _apply_cover_selection(
        self, master: ProductMaster, image_id: UUID, cover_url: str
    ) -> None:
        """Marca `image_id` como portada y sincroniza `cover_image_url`.

        No confirma la transacción: debe invocarse dentro de un bloque `atomic`.
        """
        all_images = self.session.exec(
            select(ProductImage).where(ProductImage.product_master_id == master.id)
        ).all()
        for image in all_images:
            image.is_cover = image.id == image_id
            self.session.add(image)
        master.cover_image_url = cover_url
        self.session.add(master)

    def delete_image(self, master_id: UUID, image_id: UUID) -> bool:
        stmt_master = select(ProductMaster).where(ProductMaster.id == master_id)
        if self.session.bind and self.session.bind.dialect.name == "postgresql":
            stmt_master = stmt_master.with_for_update()
        master = self.session.exec(stmt_master).first()
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        target_img = self.session.get(ProductImage, image_id)
        if not target_img:
            # Idempotencia: si ya fue eliminada concurrentemente, retornar éxito
            return True
        if target_img.product_master_id != master_id:
            raise NotFoundException("Fotografía no encontrada para esta ficha maestra")

        public_id = target_img.public_id
        if public_id:
            AssetDeletionService(self.session).enqueue(
                [public_id], reason="product_master_image_deleted"
            )

        self.session.delete(target_img)
        self.session.flush()

        # Sincronizar portada oficial de la Ficha Maestra
        # Regla: Solo fotos de CATALOG pueden ser portada oficial del maestro
        catalog_cover = self.session.exec(
            select(ProductImage).where(
                ProductImage.product_master_id == master_id,
                ProductImage.image_type == "CATALOG",
                ProductImage.is_cover == True,  # noqa: E712
                ProductImage.id != image_id,
            )
        ).first()

        if not catalog_cover:
            # Si no hay portada activa de catálogo, promover la siguiente disponible
            next_catalog_img = self.session.exec(
                select(ProductImage)
                .where(
                    ProductImage.product_master_id == master_id,
                    ProductImage.image_type == "CATALOG",
                    ProductImage.id != image_id,
                )
                .order_by(
                    col(ProductImage.sort_order).asc(),
                    col(ProductImage.created_at).asc(),
                )
            ).first()
            if next_catalog_img:
                next_catalog_img.is_cover = True
                master.cover_image_url = next_catalog_img.url
                self.session.add(next_catalog_img)
            else:
                # Ya no queda ninguna foto de catálogo: limpiar cover_image_url a None
                master.cover_image_url = None
            self.session.add(master)

        try:
            self.session.commit()
        except StaleDataError:
            self.session.rollback()
            self._sync_cover_after_delete(master_id)
            if public_id:
                AssetDeletionService(self.session).enqueue(
                    [public_id], reason="product_master_image_deleted"
                )
                self.session.commit()

        return True

    def _sync_cover_after_delete(self, master_id: UUID) -> None:
        try:
            stmt_master = select(ProductMaster).where(ProductMaster.id == master_id)
            if self.session.bind and self.session.bind.dialect.name == "postgresql":
                stmt_master = stmt_master.with_for_update()
            master = self.session.exec(stmt_master).first()
            if not master:
                return
            cover = self.session.exec(
                select(ProductImage).where(
                    ProductImage.product_master_id == master_id,
                    ProductImage.image_type == "CATALOG",
                    ProductImage.is_cover == True,  # noqa: E712
                )
            ).first()
            if not cover:
                next_img = self.session.exec(
                    select(ProductImage)
                    .where(
                        ProductImage.product_master_id == master_id,
                        ProductImage.image_type == "CATALOG",
                    )
                    .order_by(
                        col(ProductImage.sort_order).asc(),
                        col(ProductImage.created_at).asc(),
                    )
                ).first()
                if next_img:
                    next_img.is_cover = True
                    master.cover_image_url = next_img.url
                    self.session.add(next_img)
                else:
                    master.cover_image_url = None
                self.session.add(master)
            self.session.commit()
        except Exception:
            self.session.rollback()

    def delete_images_bulk(self, master_id: UUID, image_ids: list[UUID]) -> int:
        stmt_master = select(ProductMaster).where(ProductMaster.id == master_id)
        if self.session.bind and self.session.bind.dialect.name == "postgresql":
            stmt_master = stmt_master.with_for_update()
        master = self.session.exec(stmt_master).first()
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        imgs = self.session.exec(
            select(ProductImage).where(
                ProductImage.product_master_id == master_id,
                col(ProductImage.id).in_(image_ids),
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
            public_ids, reason="product_master_image_deleted"
        )
        self.session.flush()

        # Sincronizar portada oficial de la Ficha Maestra
        catalog_cover = self.session.exec(
            select(ProductImage).where(
                ProductImage.product_master_id == master_id,
                ProductImage.image_type == "CATALOG",
                ProductImage.is_cover == True,  # noqa: E712
            )
        ).first()

        if not catalog_cover:
            next_catalog_img = self.session.exec(
                select(ProductImage)
                .where(
                    ProductImage.product_master_id == master_id,
                    ProductImage.image_type == "CATALOG",
                )
                .order_by(
                    col(ProductImage.sort_order).asc(),
                    col(ProductImage.created_at).asc(),
                )
            ).first()
            if next_catalog_img:
                next_catalog_img.is_cover = True
                master.cover_image_url = next_catalog_img.url
                self.session.add(next_catalog_img)
            else:
                master.cover_image_url = None
            self.session.add(master)

        self.session.commit()
        return deleted_count

    def reorder_images(
        self, master_id: UUID, items: list[ProductImageReorderItem]
    ) -> Sequence[ProductImage]:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        with atomic(
            self.session,
            "No se pudo reordenar la galería por un conflicto de datos.",
        ):
            for item in items:
                img = self.session.get(ProductImage, item.id)
                if img and img.product_master_id == master_id:
                    img.sort_order = item.sort_order
                    self.session.add(img)

        return self.get_images(master_id)

    def update_image(
        self, master_id: UUID, image_id: UUID, data: ProductImageUpdate
    ) -> ProductImage:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        img = self.session.get(ProductImage, image_id)
        if not img or img.product_master_id != master_id:
            raise NotFoundException("Fotografía no encontrada para esta ficha maestra")

        norm_type: str | None = None
        if data.image_type is not None:
            norm_type = data.image_type.strip().upper()
            if norm_type not in VALID_IMAGE_TYPES:
                raise BadRequestException(
                    f"Tipo de imagen '{data.image_type}' inválido. "
                    f"Valores permitidos: {', '.join(sorted(VALID_IMAGE_TYPES))}"
                )

        with atomic(
            self.session,
            "No se pudo actualizar la imagen por un conflicto de datos.",
        ):
            if data.title is not None:
                img.title = data.title.strip() if data.title else None
            if norm_type is not None:
                img.image_type = norm_type
            if data.sort_order is not None:
                img.sort_order = data.sort_order
            if data.is_public is not None:
                img.is_public = data.is_public

            if data.is_cover is True:
                self._apply_cover_selection(master, image_id, img.url)
            else:
                self.session.add(img)

        self.session.refresh(img)
        return img

    def import_external_images(
        self,
        master_id: UUID,
        image_urls: list[str],
        image_type: str = "CATALOG",
        set_first_as_cover: bool = True,
    ) -> list[ProductImage]:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        clean_urls = [
            u.strip()
            for u in image_urls
            if (u or "").strip().startswith(("http://", "https://"))
        ]
        if not clean_urls:
            raise BadRequestException(
                "No se proporcionaron URLs válidas de imágenes para importar"
            )

        if len(clean_urls) > 20:
            raise BadRequestException(
                "No se pueden importar más de 20 imágenes por lote"
            )

        files_data: list[dict[str, Any]] = []
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        }

        for idx, img_url in enumerate(clean_urls):
            try:
                req = urllib.request.Request(img_url, headers=headers)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = resp.read()
                    content_type = resp.headers.get("Content-Type", "")
                    parsed_path = urllib.parse.urlparse(img_url).path
                    if "/" in parsed_path:
                        base_filename = parsed_path.rsplit("/", 1)[-1]
                    else:
                        base_filename = f"image_{idx + 1}.jpg"

                    if not base_filename or "." not in base_filename:
                        ext = "jpg"
                        if "png" in content_type:
                            ext = "png"
                        elif "webp" in content_type:
                            ext = "webp"
                        base_filename = f"image_{idx + 1}.{ext}"

                    files_data.append(
                        {
                            "content": data,
                            "filename": base_filename,
                            "content_type": content_type or "image/jpeg",
                            "title": f"{master.name} - Foto {idx + 1}",
                        }
                    )
            except Exception as exc:
                logger.warning(
                    "download_external_image_failed",
                    url=img_url,
                    error=str(exc),
                )

        if not files_data:
            raise BadRequestException(
                "No se pudo descargar ninguna de las imágenes proporcionadas. "
                "Verifica que los enlaces sean accesibles o arrastra las fotos "
                "directamente a la galería."
            )

        return self.add_images(
            master_id=master_id,
            files_data=files_data,
            image_type=image_type,
            is_cover=set_first_as_cover,
        )

    # =========================================================================
    # ENLACES EXTERNOS MULTI-PORTAL (AMAZON, EBAY, ALIBABA, ETC.)
    # =========================================================================

    def get_external_links(
        self,
        master_id: UUID,
        only_public: bool = False,
        link_type: str | None = None,
    ) -> Sequence[ProductMasterExternalLink]:
        stmt = select(ProductMasterExternalLink).where(
            ProductMasterExternalLink.product_master_id == master_id
        )
        if only_public:
            stmt = stmt.where(ProductMasterExternalLink.is_public == True)  # noqa: E712
        if link_type:
            stmt = stmt.where(
                ProductMasterExternalLink.link_type == link_type.strip().upper()
            )
        stmt = stmt.order_by(
            col(ProductMasterExternalLink.sort_order).asc(),
            col(ProductMasterExternalLink.created_at).asc(),
        )
        return self.session.exec(stmt).all()

    def add_external_link(
        self,
        master_id: UUID,
        url: str,
        link_type: str = "REFERENCE",
        label: str | None = None,
        is_primary: bool = False,
        is_public: bool = True,
        *,
        commit: bool = True,
    ) -> ProductMasterExternalLink:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        cleaned_url = (url or "").strip()
        if not cleaned_url or not (
            cleaned_url.startswith("http://") or cleaned_url.startswith("https://")
        ):
            raise BadRequestException(
                "La URL debe ser válida y comenzar con http:// o https://"
            )

        norm_type = (link_type or "REFERENCE").strip().upper()
        if norm_type not in VALID_LINK_TYPES:
            norm_type = "REFERENCE"

        auto_portal, auto_label = detect_portal(cleaned_url)
        assigned_label = label.strip() if label and label.strip() else auto_label

        existing_links = self.get_external_links(master_id, link_type=norm_type)
        make_primary = is_primary or (len(existing_links) == 0)

        # Determinar siguiente sort_order dentro del mismo tipo
        max_order = max([lnk.sort_order for lnk in existing_links], default=0)

        if make_primary:
            for lnk in existing_links:
                if lnk.is_primary:
                    lnk.is_primary = False
                    self.session.add(lnk)

        new_link = ProductMasterExternalLink(
            product_master_id=master.id,
            url=cleaned_url,
            portal=auto_portal,
            link_type=norm_type,
            label=assigned_label,
            is_primary=make_primary,
            is_public=is_public,
            sort_order=max_order + 1,
        )
        self.session.add(new_link)

        # Sincronizar flags booleanos en la ficha maestra
        if norm_type == "MARKETPLACE" and not master.is_published_marketplace:
            master.is_published_marketplace = True
            self.session.add(master)
        elif norm_type == "VIDEO" and not master.has_video:
            master.has_video = True
            self.session.add(master)

        if commit:
            self.session.commit()
            self.session.refresh(new_link)
        else:
            self.session.flush()
        return new_link

    def _sync_link_flags(self, master: ProductMaster) -> None:
        """Sincroniza has_video e is_published_marketplace según enlaces reales."""
        link_types = set(
            self.session.exec(
                select(ProductMasterExternalLink.link_type).where(
                    ProductMasterExternalLink.product_master_id == master.id
                )
            ).all()
        )
        has_any_video = "VIDEO" in link_types
        has_any_marketplace = "MARKETPLACE" in link_types

        changed = False
        if master.has_video != has_any_video:
            master.has_video = has_any_video
            changed = True
        if master.is_published_marketplace != has_any_marketplace:
            master.is_published_marketplace = has_any_marketplace
            changed = True
        if changed:
            self.session.add(master)

    def update_external_link(
        self,
        master_id: UUID,
        link_id: UUID,
        data: ProductMasterExternalLinkUpdate,
    ) -> ProductMasterExternalLink:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        link = self.session.get(ProductMasterExternalLink, link_id)
        if not link or link.product_master_id != master_id:
            raise NotFoundException(
                "Enlace externo no encontrado para esta ficha maestra"
            )

        prev_type = link.link_type
        if data.link_type is not None:
            norm_type = data.link_type.strip().upper()
            if norm_type in VALID_LINK_TYPES:
                link.link_type = norm_type

        if data.url is not None:
            cleaned_url = data.url.strip()
            if not cleaned_url or not (
                cleaned_url.startswith("http://") or cleaned_url.startswith("https://")
            ):
                raise BadRequestException(
                    "La URL debe ser válida y comenzar con http:// o https://"
                )
            link.url = cleaned_url
            auto_portal, auto_label = detect_portal(cleaned_url)
            link.portal = auto_portal
            if data.label is None:
                link.label = auto_label

        if data.label is not None:
            link.label = data.label.strip() if data.label else None

        if data.is_public is not None:
            link.is_public = data.is_public

        if data.sort_order is not None:
            link.sort_order = data.sort_order

        if data.is_primary is True:
            updated = self.set_primary_external_link(master_id, link_id)
            if prev_type != updated.link_type:
                self._sync_link_flags(master)
                self.session.commit()
                self.session.refresh(updated)
            return updated

        self.session.add(link)
        self.session.flush()
        if prev_type != link.link_type:
            self._sync_link_flags(master)
        self.session.commit()
        self.session.refresh(link)
        return link

    def set_primary_external_link(
        self, master_id: UUID, link_id: UUID
    ) -> ProductMasterExternalLink:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        target_link = self.session.get(ProductMasterExternalLink, link_id)
        if not target_link or target_link.product_master_id != master_id:
            raise NotFoundException(
                "Enlace externo no encontrado para esta ficha maestra"
            )

        # Desactivar is_primary solo para los enlaces del MISMO link_type
        all_links = self.session.exec(
            select(ProductMasterExternalLink).where(
                ProductMasterExternalLink.product_master_id == master_id,
                ProductMasterExternalLink.link_type == target_link.link_type,
            )
        ).all()

        for lnk in all_links:
            lnk.is_primary = lnk.id == link_id
            self.session.add(lnk)

        self.session.commit()
        self.session.refresh(target_link)
        return target_link

    def delete_external_link(self, master_id: UUID, link_id: UUID) -> bool:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        target_link = self.session.get(ProductMasterExternalLink, link_id)
        if not target_link or target_link.product_master_id != master_id:
            raise NotFoundException(
                "Enlace externo no encontrado para esta ficha maestra"
            )

        was_primary = target_link.is_primary
        link_type = target_link.link_type

        self.session.delete(target_link)
        self.session.flush()

        if was_primary:
            next_link = self.session.exec(
                select(ProductMasterExternalLink)
                .where(
                    ProductMasterExternalLink.product_master_id == master_id,
                    ProductMasterExternalLink.link_type == link_type,
                )
                .order_by(
                    col(ProductMasterExternalLink.sort_order).asc(),
                    col(ProductMasterExternalLink.created_at).asc(),
                )
            ).first()
            if next_link:
                next_link.is_primary = True
                self.session.add(next_link)

        if link_type in ("VIDEO", "MARKETPLACE"):
            self._sync_link_flags(master)

        self.session.commit()
        return True

    def reorder_external_links(
        self, master_id: UUID, items: list[ProductMasterExternalLinkReorderItem]
    ) -> Sequence[ProductMasterExternalLink]:
        master = self.get_by_id(master_id)
        if not master:
            raise NotFoundException(f"Ficha maestra {master_id} no encontrada")

        for item in items:
            link = self.session.get(ProductMasterExternalLink, item.id)
            if link and link.product_master_id == master_id:
                link.sort_order = item.sort_order
                self.session.add(link)

        self.session.commit()
        return self.get_external_links(master_id)
