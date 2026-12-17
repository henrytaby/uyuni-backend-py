import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, select

from app.core.catalogs.registry import global_registry
from app.core.exceptions import BadRequestException
from app.modules.commerce.batches.models import Batch
from app.modules.commerce.batches.service import BatchService
from app.modules.commerce.categories.models import Category
from app.modules.commerce.categories.service import CategoryService
from app.modules.commerce.channels.models import SalesChannel
from app.modules.commerce.channels.service import SalesChannelService
from app.modules.commerce.product_masters.models import (
    ProductImage,
    ProductMaster,
)
from app.modules.commerce.product_masters.service import (
    ProductMasterService,
    detect_portal,
    resolve_video_embed,
)
from app.modules.commerce.products.models import Product
from app.modules.commerce.products.service import ProductService
from app.modules.commerce.rounds.models import InvestmentRound
from app.modules.commerce.rounds.service import InvestmentRoundService
from app.modules.commerce.sales.models import Sale
from app.modules.commerce.sales.schemas import (
    SaleCreate,
    SaleItemCreate,
    SaleUpdate,
)
from app.modules.commerce.sales.service import SaleService
from app.modules.commerce.storage_locations.models import StorageLocation
from app.modules.commerce.storage_locations.service import StorageLocationService


def make_round(session: Session) -> InvestmentRound:
    return InvestmentRoundService(session).create(
        InvestmentRound(
            code=f"RND-AUX-{uuid.uuid4().hex[:8].upper()}",
            name="Ronda Auxiliar Test",
        )
    )


def make_master(
    session: Session,
    item_number: int = 1,
    name: str = "Producto Test",
    official_price: float = 100.0,
    minimum_price: float = 80.0,
    published_price: float = 0.0,
) -> ProductMaster:
    service = ProductMasterService(session)
    existing = service.get_by_item_number(item_number)
    if existing:
        return existing
    return service.create(
        ProductMaster(
            item_number=item_number,
            name=name,
            official_price=official_price,
            minimum_price=minimum_price,
            published_price=published_price,
        )
    )


def test_batch_cost_recalculation(session: Session):
    round_service = InvestmentRoundService(session)
    round_obj = round_service.create(
        InvestmentRound(
            code="RONDA-TEST-01",
            name="Ronda Piloto Test",
            capital_invested=5000.0,
        )
    )

    batch_service = BatchService(session)
    batch = batch_service.create(
        Batch(
            code="ATAUD-TEST",
            name="Caja Ataúd Test",
            investment_round_id=round_obj.id,
            purchase_price=4000.0,
            freight_cost=200.0,
            initial_items_count=50,
            merma_items_count=2,
        )
    )

    # 4000 + 200 = 4200. Sellable: 50 - 2 = 48. Unit cost: 4200 / 48 = 87.5
    assert batch.total_cost == 4200.0
    assert batch.sellable_items_count == 48
    assert batch.unit_cost == 87.5


def test_product_stock_and_status(session: Session):
    batch_service = BatchService(session)
    batch = batch_service.create(
        Batch(
            code="BATCH-PROD-TEST",
            name="Lote Test",
            investment_round_id=make_round(session).id,
            purchase_price=1000.0,
            initial_items_count=10,
        )
    )

    master = make_master(
        session, 1, "Proyector Smart Test", official_price=500.0, minimum_price=400.0
    )
    product_service = ProductService(session)
    product = product_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=1,
        )
    )

    assert product.available_quantity == 1
    assert product.status == "AVAILABLE"


def test_sale_atomic_transaction_success(session: Session):
    batch_service = BatchService(session)
    batch = batch_service.create(
        Batch(
            code="BATCH-SALE-01",
            name="Lote Para Ventas",
            investment_round_id=make_round(session).id,
            purchase_price=1000.0,
            freight_cost=0.0,
            initial_items_count=10,
            merma_items_count=0,
        )
    )
    # Unit cost = 1000 / 10 = 100.0 Bs

    master = make_master(
        session, 2, "Cámara 4G Solar Test", official_price=350.0, minimum_price=280.0
    )
    product_service = ProductService(session)
    product = product_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=1,
        )
    )

    sale_service = SaleService(session)
    sale_data = SaleCreate(
        customer_name="Juan Perez",
        channel="TikTok Live",
        payment_method="QR",
        payment_status="COLLECTED",
        delivery_modality="FREE_MEETING_POINT",
        items=[
            SaleItemCreate(
                product_id=product.id,
                quantity=1,
                unit_price=300.0,
            )
        ],
    )

    sale = sale_service.create(sale_data)

    assert sale.id is not None
    assert sale.total_collected == 300.0
    assert sale.total_cost == 100.0
    assert sale.net_profit == 200.0  # 300 - 100

    # Verify product stock updated in DB
    updated_product = product_service.get_by_id(product.id)
    assert updated_product is not None
    assert updated_product.available_quantity == 0
    assert updated_product.sold_quantity == 1
    assert updated_product.status == "SOLD_OUT"


def test_sale_stock_validation(session: Session):
    master = make_master(
        session, 3, "Ítem Agotado", official_price=100.0, minimum_price=80.0
    )
    product_service = ProductService(session)
    product = product_service.create(
        Product(
            master_product_id=master.id,
            initial_quantity=1,
            sold_quantity=1,
            available_quantity=0,
            status="SOLD_OUT",
        )
    )

    sale_service = SaleService(session)
    sale_data = SaleCreate(
        customer_name="Cliente Despistado",
        items=[
            SaleItemCreate(
                product_id=product.id,
                quantity=1,
                unit_price=100.0,
            )
        ],
    )

    with pytest.raises(BadRequestException) as exc_info:
        sale_service.create(sale_data)

    assert "Stock insuficiente" in str(exc_info.value.detail)


def test_sale_minimum_price_violation(session: Session):
    master = make_master(
        session, 4, "Dron Pro 4K", official_price=800.0, minimum_price=650.0
    )
    product_service = ProductService(session)
    product = product_service.create(
        Product(
            master_product_id=master.id,
            initial_quantity=1,
        )
    )

    sale_service = SaleService(session)
    # Attempt to sell at 500 Bs (below 650 Bs minimum) without authorization
    sale_data = SaleCreate(
        customer_name="Regateador Extremo",
        allow_below_minimum=False,
        items=[
            SaleItemCreate(
                product_id=product.id,
                quantity=1,
                unit_price=500.0,
            )
        ],
    )

    with pytest.raises(BadRequestException) as exc_info:
        sale_service.create(sale_data)

    assert "menor al mínimo" in str(exc_info.value.detail)


def test_sale_minimum_price_override_authorized(session: Session):
    master = make_master(
        session,
        5,
        "Herramienta Multifunción",
        official_price=200.0,
        minimum_price=150.0,
    )
    product_service = ProductService(session)
    product = product_service.create(
        Product(
            master_product_id=master.id,
            initial_quantity=1,
        )
    )

    sale_service = SaleService(session)
    # Sell at 120 Bs (below 150 Bs) WITH allow_below_minimum=True
    sale_data = SaleCreate(
        customer_name="Amigo de la Casa",
        allow_below_minimum=True,
        observations="Autorizado remate por falla estética menor",
        items=[
            SaleItemCreate(
                product_id=product.id,
                quantity=1,
                unit_price=120.0,
            )
        ],
    )

    sale = sale_service.create(sale_data)
    assert sale.id is not None
    assert sale.total_collected == 120.0


def test_commerce_catalog_providers(session: Session):
    category_service = CategoryService(session)
    category_service.create(
        Category(
            code="CAT-01",
            name="Hogar & Iluminación",
        )
    )

    storage_location_service = StorageLocationService(session)
    storage_location_service.create(
        StorageLocation(
            code="C1",
            name="Taller & Auto",
            is_active=True,
        )
    )
    storage_location_service.create(
        StorageLocation(
            code="EST-OLD",
            name="Estante Inactivo",
            is_active=False,
        )
    )

    # Test dynamic registration
    categories_provider = global_registry.get_provider("commerce_categories")
    cat_items = categories_provider.get_items(session)
    assert len(cat_items) >= 1
    assert any("Hogar & Iluminación" in item.label for item in cat_items)

    locations_provider = global_registry.get_provider("commerce_storage_locations")
    location_items = locations_provider.get_items(session)
    assert len(location_items) >= 1
    assert any("Taller & Auto (C1)" in item.label for item in location_items)
    assert not any("Estante Inactivo" in item.label for item in location_items)

    channel_service = SalesChannelService(session)
    channel_service.create(
        SalesChannel(
            code="TEST-CH-01",
            name="Canal de Prueba",
            is_active=True,
        )
    )

    channels_provider = global_registry.get_provider("commerce_sales_channels")
    channel_items = channels_provider.get_items(session)
    assert len(channel_items) >= 1
    assert any("Canal de Prueba" in item.label for item in channel_items)

    pay_status_provider = global_registry.get_provider("commerce_payment_statuses")
    pay_items = pay_status_provider.get_items(session)
    assert any(item.value == "COLLECTED" for item in pay_items)

    del_mod_provider = global_registry.get_provider("commerce_delivery_modalities")
    del_items = del_mod_provider.get_items(session)
    assert any(item.value == "FREE_MEETING_POINT" for item in del_items)

    del_paid_provider = global_registry.get_provider("commerce_delivery_paid_by")
    paid_items = del_paid_provider.get_items(session)
    assert any(item.value == "CUSTOMER" for item in paid_items)


def test_api_commerce_endpoints(client: TestClient, superuser_token_headers: dict):
    # 1. Create Round via API
    res_round = client.post(
        "/api/commerce/rounds/",
        headers=superuser_token_headers,
        json={"code": "API-R-01", "name": "Ronda API", "capital_invested": 3000.0},
    )
    assert res_round.status_code == 200
    round_id = res_round.json()["id"]

    # 2. Create Batch via API
    res_batch = client.post(
        "/api/commerce/batches/",
        headers=superuser_token_headers,
        json={
            "code": "API-B-01",
            "name": "Caja API",
            "investment_round_id": round_id,
            "purchase_price": 2500.0,
            "freight_cost": 100.0,
            "initial_items_count": 20,
            "merma_items_count": 0,
        },
    )
    assert res_batch.status_code == 200
    batch_data = res_batch.json()
    assert batch_data["unit_cost"] == 130.0  # 2600 / 20
    batch_id = batch_data["id"]

    # 3. Create Product Master via API (item_number es autogenerado por el backend)
    res_master = client.post(
        "/api/commerce/product-masters/",
        headers=superuser_token_headers,
        json={
            "name": "Almohadilla Térmica API",
            "official_price": 250.0,
            "minimum_price": 200.0,
        },
    )
    assert res_master.status_code == 200
    master_data = res_master.json()
    master_id = master_data["id"]
    assigned_num = master_data["item_number"]
    assert assigned_num > 0

    res_master_num = client.get(
        f"/api/commerce/product-masters/by-number/{assigned_num}",
        headers=superuser_token_headers,
    )
    assert res_master_num.status_code == 200
    assert res_master_num.json()["id"] == master_id

    res_master_res = client.get(
        f"/api/commerce/product-masters/resolve/{assigned_num}",
        headers=superuser_token_headers,
    )
    assert res_master_res.status_code == 200
    assert res_master_res.json()["item_number"] == assigned_num

    # 3.1. Create Product Inventory Item via API
    res_product = client.post(
        "/api/commerce/products/",
        headers=superuser_token_headers,
        json={
            "master_product_id": master_id,
            "batch_id": batch_id,
            "initial_quantity": 1,
        },
    )
    assert res_product.status_code == 200
    product_id = res_product.json()["id"]
    assert res_product.json()["name"] == "Almohadilla Térmica API"
    assert res_product.json()["official_price"] == 250.0

    # 4. List Products via API
    res_list = client.get("/api/commerce/products/", headers=superuser_token_headers)
    assert res_list.status_code == 200
    assert any(p["id"] == product_id for p in res_list.json())

    # 5. Create Channel and Sale via API
    res_ch = client.post(
        "/api/commerce/channels/",
        headers=superuser_token_headers,
        json={"code": "API-CH-01", "name": "WhatsApp Directo", "is_active": True},
    )
    assert res_ch.status_code == 200
    ch_id = res_ch.json()["id"]

    res_sale = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente API",
            "channel_id": ch_id,
            "channel": "WHATSAPP",
            "payment_method": "QR",
            "payment_status": "COLLECTED",
            "items": [
                {
                    "product_id": product_id,
                    "quantity": 1,
                    "unit_price": 220.0,
                }
            ],
        },
    )
    assert res_sale.status_code == 200
    sale_data = res_sale.json()
    assert sale_data["channel_id"] == ch_id
    assert sale_data["total_collected"] == 220.0
    assert sale_data["net_profit"] == 90.0  # 220 - 130 unit cost

    # 6. Verify Product is now "SOLD_OUT"
    res_get_prod = client.get(
        f"/api/commerce/products/{product_id}", headers=superuser_token_headers
    )
    assert res_get_prod.status_code == 200
    assert res_get_prod.json()["status"] == "SOLD_OUT"
    assert res_get_prod.json()["available_quantity"] == 0

    # 7. Test Batch Recalculate Endpoint
    res_recalc = client.post(
        f"/api/commerce/batches/{batch_id}/recalculate",
        headers=superuser_token_headers,
    )
    assert res_recalc.status_code == 200
    assert res_recalc.json()["id"] == batch_id

    # 8. Test Allocate Relative Costs Endpoint
    res_alloc = client.post(
        f"/api/commerce/batches/{batch_id}/allocate-relative-costs?basis=official_price",
        headers=superuser_token_headers,
    )
    assert res_alloc.status_code == 200
    assert res_alloc.json()["id"] == batch_id


def test_batch_recalculation_and_sales_revaluation(session: Session):
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # 1. Crear lote con costo de 1000 Bs
    batch = batch_service.create(
        Batch(
            code="LOT-TEST-DYN",
            name="Caja Dinámica",
            investment_round_id=make_round(session).id,
            purchase_price=900.0,
            freight_cost=100.0,
            initial_items_count=0,
            merma_items_count=0,
        )
    )
    assert batch.total_cost == 1000.0
    assert batch.unit_cost == 0.0

    # 2. Agregar dos productos (5 unidades cada uno = 10 unidades vendibles)
    m1 = make_master(
        session, 10, "Audífonos Bluetooth", official_price=200.0, minimum_price=150.0
    )
    m2 = make_master(
        session, 11, "Cargador Rápido", official_price=80.0, minimum_price=50.0
    )
    p1 = product_service.create(
        Product(
            master_product_id=m1.id,
            batch_id=batch.id,
            initial_quantity=5,
        )
    )
    p2 = product_service.create(
        Product(
            master_product_id=m2.id,
            batch_id=batch.id,
            initial_quantity=5,
        )
    )

    # El lote debe haberse recalculado automáticamente: 1000 / 10 = 100.0 Bs
    updated_batch = batch_service.get_by_id(batch.id)
    assert updated_batch is not None
    assert updated_batch.initial_items_count == 10
    assert updated_batch.sellable_items_count == 10
    assert updated_batch.unit_cost == 100.0

    # 3. Registrar una venta de 2 audífonos a 180 Bs c/u
    sale = sale_service.create(
        SaleCreate(
            customer_name="Comprador Temprano",
            channel="Marketplace",
            payment_method="QR",
            payment_status="COLLECTED",
            items=[
                SaleItemCreate(
                    product_id=p1.id,
                    quantity=2,
                    unit_price=180.0,
                )
            ],
        )
    )
    assert sale.total_collected == 360.0
    assert sale.total_cost == 200.0  # 2 * 100.0
    assert sale.net_profit == 160.0  # 360 - 200

    # 4. Desempacar más productos en la misma caja: agregar Producto 3 con 10 unidades
    # Ahora la caja tiene 20 unidades vendibles en total (5 + 5 + 10)
    # Nuevo costo unitario esperado: 1000 / 20 = 50.0 Bs
    m3 = make_master(
        session, 12, "Smartwatch Fit", official_price=300.0, minimum_price=200.0
    )
    product_service.create(
        Product(
            master_product_id=m3.id,
            batch_id=batch.id,
            initial_quantity=10,
        )
    )

    # El lote se actualiza automáticamente a 50.0 Bs
    batch_after_p3 = batch_service.get_by_id(batch.id)
    assert batch_after_p3 is not None
    assert batch_after_p3.initial_items_count == 20
    assert batch_after_p3.sellable_items_count == 20
    assert batch_after_p3.unit_cost == 50.0

    # ¡Y la venta previa debe haberse revaluado automáticamente!
    revalued_sale = sale_service.get_by_id(sale.id)
    assert revalued_sale is not None
    assert revalued_sale.total_collected == 360.0
    assert revalued_sale.total_cost == 100.0  # 2 * 50.0
    assert revalued_sale.net_profit == 260.0  # 360 - 100
    assert revalued_sale.items[0].unit_cost == 50.0
    assert revalued_sale.items[0].net_margin == 260.0

    # 5. Descubrir merma: marcar los 5 cargadores (p2) como dañados (merma)
    # Vendibles pasan de 20 a 15 (20 iniciales - 5 merma)
    # Nuevo costo esperado: 1000 / 15 = 66.67 Bs
    product_service.update(p2.id, {"merma_quantity": 5})

    batch_after_merma = batch_service.get_by_id(batch.id)
    assert batch_after_merma is not None
    assert batch_after_merma.initial_items_count == 20
    assert batch_after_merma.merma_items_count == 5
    assert batch_after_merma.sellable_items_count == 15
    assert batch_after_merma.unit_cost == 66.67

    # La venta previa debe ajustarse al nuevo costo post-merma
    sale_after_merma = sale_service.get_by_id(sale.id)
    assert sale_after_merma is not None
    assert sale_after_merma.total_collected == 360.0
    assert sale_after_merma.total_cost == 133.34  # 2 * 66.67
    assert sale_after_merma.net_profit == 226.66  # 360 - 133.34


def test_product_custom_cost_price_sale_without_batch(session: Session):
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # Producto comprado a pedido / reventa directa local sin pertenecer a ninguna caja
    m = make_master(
        session,
        13,
        "Taladro Inalámbrico 20V",
        official_price=500.0,
        minimum_price=450.0,
    )
    product = product_service.create(
        Product(
            master_product_id=m.id,
            batch_id=None,
            cost_price=350.0,
            initial_quantity=1,
        )
    )

    sale = sale_service.create(
        SaleCreate(
            customer_name="Cliente Directo",
            channel="WhatsApp",
            payment_method="QR",
            payment_status="COLLECTED",
            items=[
                SaleItemCreate(
                    product_id=product.id,
                    quantity=1,
                    unit_price=500.0,
                )
            ],
        )
    )

    assert sale.total_collected == 500.0
    assert sale.total_cost == 350.0
    assert sale.net_profit == 150.0
    assert sale.items[0].unit_cost == 350.0
    assert sale.items[0].net_margin == 150.0


def test_allocate_relative_costs_penny_exact_and_positive_margins(
    session: Session,
):
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # 1. Caja de liquidación con costo de 1000 Bs
    batch = batch_service.create(
        Batch(
            code="LOT-ALLOC-01",
            name="Caja de Prueba Ponderación",
            investment_round_id=make_round(session).id,
            purchase_price=900.0,
            freight_cost=100.0,
            initial_items_count=13,
            merma_items_count=0,
        )
    )

    # 2. Productos de valores muy dispares:
    # 10 cables pequeños de 50 Bs (Valor = 500 Bs)
    # 3 proyectores de 500 Bs (Valor = 1500 Bs)
    # Valor total esperado: 2000 Bs. Factor de costo: 1000 / 2000 = 50%
    m_small = make_master(
        session, 14, "Cable USB-C Rápido", official_price=50.0, minimum_price=35.0
    )
    m_large = make_master(
        session, 15, "Proyector HD Smart", official_price=500.0, minimum_price=400.0
    )
    p_small = product_service.create(
        Product(
            master_product_id=m_small.id,
            batch_id=batch.id,
            initial_quantity=10,
        )
    )
    p_large = product_service.create(
        Product(
            master_product_id=m_large.id,
            batch_id=batch.id,
            initial_quantity=3,
        )
    )

    # 3. Venta previa del producto pequeño al precio de regateo (40 Bs)
    sale = sale_service.create(
        SaleCreate(
            customer_name="Cliente Gadgets",
            channel="Marketplace",
            payment_method="QR",
            payment_status="COLLECTED",
            items=[
                SaleItemCreate(
                    product_id=p_small.id,
                    quantity=1,
                    unit_price=40.0,
                )
            ],
        )
    )

    # 4. Ejecutar la distribución ponderada de costos (Retail Inventory Method)
    batch_service.allocate_relative_costs(batch.id, basis="official_price")

    # 5. Verificar costos asignados
    updated_small = product_service.get_by_id(p_small.id)
    updated_large = product_service.get_by_id(p_large.id)
    assert updated_small is not None and updated_large is not None

    # Cable de 50 Bs -> 50% de costo = 25.0 Bs
    assert updated_small.cost_price == 25.0
    # Proyector de 500 Bs -> 50% de costo = 250.0 Bs
    assert updated_large.cost_price == 250.0

    # 6. VERIFICACIÓN CRÍTICA: La suma exacta de los costos es IGUAL al costo de la caja
    total_allocated = round(
        (updated_small.cost_price * 10) + (updated_large.cost_price * 3), 2
    )
    assert total_allocated == batch.total_cost  # 250 + 750 = 1000.00 Bs EXACTOS

    # 7. VERIFICACIÓN DE RENTABILIDAD POSITIVA:
    # La venta previa del cable a 40 Bs ahora tiene costo de 25 Bs -> GANANCIA de +15 Bs
    # ¡Se eliminó el falso margen negativo!
    revalued_sale = sale_service.get_by_id(sale.id)
    assert revalued_sale is not None
    assert revalued_sale.total_collected == 40.0
    assert revalued_sale.total_cost == 25.0
    assert revalued_sale.net_profit == 15.0  # 40 - 25 = +15 Bs (Positivo!)


def test_product_master_crud_and_resolution(session: Session):
    service = ProductMasterService(session)

    # 1. Crear Ficha Maestra con item_number limpio y marketing
    master = service.create(
        ProductMaster(
            item_number=53,
            name="Almohadilla Eléctrica Térmica 30x60 cm",
            official_price=180.0,
            minimum_price=130.0,
            is_published_marketplace=True,
            is_whatsapp_published=True,
            is_fb_verified=True,
        ),
        initial_marketplace_url="https://facebook.com/marketplace/item/123",
    )
    assert master.id is not None
    assert master.item_number == 53
    assert master.code is None
    assert master.is_published_marketplace is True
    assert master.is_whatsapp_published is True
    assert master.is_fb_verified is True
    assert master.marketplace_url == "https://facebook.com/marketplace/item/123"

    # 2. Búsqueda y resolución flexible
    # Por número entero
    by_num = service.get_by_item_number(53)
    assert by_num is not None and by_num.id == master.id

    # Por string "53"
    by_str = service.resolve_by_identifier("53")
    assert by_str is not None and by_str.id == master.id

    # Por formato legacy "NOV-053"
    by_nov = service.resolve_by_identifier("NOV-053")
    assert by_nov is not None and by_nov.id == master.id

    # Por formato almohadilla "#53"
    by_hash = service.resolve_by_identifier("#53")
    assert by_hash is not None and by_hash.id == master.id

    # 3. Validación de unicidad
    with pytest.raises(BadRequestException):
        service.create(
            ProductMaster(
                item_number=53,
                name="Duplicado",
            )
        )


def test_product_master_inventory_unification_and_stock_aggregation(session: Session):
    master_service = ProductMasterService(session)
    product_service = ProductService(session)
    batch_service = BatchService(session)
    sale_service = SaleService(session)

    # 1. Ficha Maestra #53
    master = master_service.create(
        ProductMaster(
            item_number=53,
            name="Almohadilla Térmica Eléctrica 30x60 cm",
            official_price=180.0,
            minimum_price=130.0,
        )
    )

    # 2. Dos cajas / lotes diferentes
    batch1 = batch_service.create(
        Batch(
            code="BOX-1",
            name="Ataúd 1",
            investment_round_id=make_round(session).id,
            purchase_price=1000.0,
            initial_items_count=10,
        )
    )
    batch2 = batch_service.create(
        Batch(
            code="BOX-2",
            name="Ataúd 2",
            investment_round_id=make_round(session).id,
            purchase_price=2000.0,
            initial_items_count=10,
        )
    )

    # 3. Registro de productos físicos en cada lote unificados bajo Master #53
    p1 = product_service.create(
        Product(
            sheet_row_id=53,
            batch_id=batch1.id,
            master_product_id=master.id,
            variant_name="Calor Seco y Húmedo",
            cost_price=100.0,
            initial_quantity=1,
            available_quantity=1,
        )
    )

    p2 = product_service.create(
        Product(
            sheet_row_id=165,
            batch_id=batch2.id,
            master_product_id=master.id,
            variant_name="Modelo TK-HP2412",
            cost_price=80.0,
            initial_quantity=1,
            available_quantity=1,
        )
    )

    # 4. Verificar agregación de existencias a nivel catálogo maestro (1 + 1 = 2)
    stock = master_service.get_stock_summary(master.id)
    assert stock["available"] == 2
    assert stock["sold"] == 0
    assert stock["merma"] == 0

    # 5. Filtrar inventario por master_product_id
    items = product_service.get_all(master_product_id=master.id)
    assert len(items) == 2
    item_rows = {it.sheet_row_id for it in items}
    assert 53 in item_rows
    assert 165 in item_rows

    # 6. Realizar venta del producto de la caja 2 (p2 / NOV-165)
    sale = sale_service.create(
        SaleCreate(
            customer_name="Comprador Fisioterapia",
            channel="Marketplace",
            payment_method="QR",
            payment_status="COLLECTED",
            items=[
                SaleItemCreate(
                    product_id=p2.id,
                    quantity=1,
                    unit_price=150.0,
                )
            ],
        )
    )
    assert sale.id is not None

    # 7. Verificar existencias consolidadas tras la venta
    # Master #53 ahora tiene 1 disponible y 1 vendido
    updated_stock = master_service.get_stock_summary(master.id)
    assert updated_stock["available"] == 1
    assert updated_stock["sold"] == 1
    assert updated_stock["merma"] == 0

    # Y cada lote mantiene su contabilidad física y costo exacto
    refreshed_p1 = product_service.get_by_id(p1.id)
    refreshed_p2 = product_service.get_by_id(p2.id)
    assert refreshed_p1 is not None and refreshed_p1.available_quantity == 1
    assert refreshed_p2 is not None and refreshed_p2.available_quantity == 0
    assert refreshed_p2.status == "SOLD_OUT"


def test_commerce_catalogs_and_search(
    client: TestClient, superuser_token_headers: dict, session: Session
):
    # 1. Crear producto maestro
    master_service = ProductMasterService(session)
    master = master_service.create(
        ProductMaster(
            item_number=999,
            code="NOV-999",
            name="Teclado Mecánico RGB Test",
            official_price=350.0,
            minimum_price=300.0,
            cover_image_url="https://res.cloudinary.com/demo/image/upload/kb999.jpg",
            is_active=True,
        )
    )

    product_service = ProductService(session)
    prod = product_service.create(
        Product(
            master_product_id=master.id,
            variant_name="Switch Azul",
            initial_quantity=5,
            available_quantity=5,
        )
    )

    # 2. Verificar que el provider de catálogos liste el nuevo master
    provider = global_registry.get_provider("commerce_product_masters")
    assert provider is not None
    items = provider.get_items(session)
    labels = [it.label for it in items]
    assert any("#999 - Teclado Mecánico RGB Test" in lbl for lbl in labels)

    # 3. Probar endpoint individual GET /api/catalogs/commerce_product_masters
    res = client.get(
        "/api/catalogs/commerce_product_masters", headers=superuser_token_headers
    )
    assert res.status_code == 200
    catalog_data = res.json()
    target_label = "#999 - Teclado Mecánico RGB Test"
    matched_catalog = next(
        (it for it in catalog_data if it["label"] == target_label),
        None,
    )
    assert matched_catalog is not None
    assert matched_catalog["extra"] == {
        "cover_image_url": "https://res.cloudinary.com/demo/image/upload/kb999.jpg"
    }

    # 4. Probar endpoint masivo POST /api/catalogs/bulk
    bulk_payload = {
        "commerce_product_masters": {},
        "commerce_categories": {},
        "commerce_batches": {},
    }
    res_bulk = client.post(
        "/api/catalogs/bulk", json=bulk_payload, headers=superuser_token_headers
    )
    assert res_bulk.status_code == 200
    bulk_data = res_bulk.json()
    assert "commerce_product_masters" in bulk_data
    assert "commerce_categories" in bulk_data
    assert "commerce_batches" in bulk_data

    # 5. Probar búsqueda en /api/commerce/products/ por nombre del master
    res_search_name = client.get(
        "/api/commerce/products/?search=Teclado", headers=superuser_token_headers
    )
    assert res_search_name.status_code == 200
    matched_prods = res_search_name.json()
    assert len(matched_prods) >= 1
    assert any(p["id"] == str(prod.id) for p in matched_prods)

    # 6. Probar búsqueda en /api/commerce/product-masters/ por item_number ("#999")
    res_search_num = client.get(
        "/api/commerce/product-masters/?search=%23999", headers=superuser_token_headers
    )
    assert res_search_num.status_code == 200
    matched_masters = res_search_num.json()
    assert len(matched_masters) == 1
    assert matched_masters[0]["item_number"] == 999


def test_product_master_images_service(session: Session):
    from unittest.mock import patch

    from app.modules.commerce.product_masters.schemas import (
        ProductImageReorderItem,
        ProductImageUpdate,
    )

    master = make_master(session, 1050, "Cámara Solar Test")
    service = ProductMasterService(session)

    mock_upload_responses = [
        {
            "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1050/catalog/pic1.webp",
            "public_id": "uyuni/products/1050/catalog/pic1",
            "format": "webp",
            "bytes": 54321,
            "width": 1080,
            "height": 1080,
        },
        {
            "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1050/catalog/pic2.webp",
            "public_id": "uyuni/products/1050/catalog/pic2",
            "format": "webp",
            "bytes": 65432,
            "width": 1080,
            "height": 1080,
        },
        {
            "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1050/real/pic3.webp",
            "public_id": "uyuni/products/1050/real/pic3",
            "format": "webp",
            "bytes": 76543,
            "width": 800,
            "height": 600,
        },
    ]

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_upload,
        patch(
            "app.core.storage.asset_deletion.cloudinary_service.delete_image"
        ) as mock_delete,
    ):
        mock_upload.side_effect = mock_upload_responses
        mock_delete.return_value = True

        files_data = [
            {
                "content": b"fake-jpeg-bytes-1",
                "filename": "foto_frontal.jpg",
                "content_type": "image/jpeg",
            },
            {
                "content": b"fake-png-bytes-2",
                "filename": "foto_trasera.png",
                "content_type": "image/png",
            },
        ]

        # 1. Subida batch de 2 imágenes CATALOG
        created = service.add_images(
            master_id=master.id,
            files_data=files_data,
            image_type="CATALOG",
            is_cover=False,
        )
        assert len(created) == 2
        # La primera imagen se convierte automáticamente en portada
        assert created[0].is_cover is True
        assert created[0].sort_order == 1
        assert created[0].original_filename == "foto_frontal.jpg"
        assert created[1].is_cover is False
        assert created[1].sort_order == 2

        # Portada sincronizada en ProductMaster
        session.refresh(master)
        assert master.cover_image_url == mock_upload_responses[0]["url"]

        # 2. Subida de una 3ra imagen tipo REAL
        files_real = [
            {
                "content": b"fake-real-bytes-3",
                "filename": "unboxing_real.jpg",
                "content_type": "image/jpeg",
            }
        ]
        created_real = service.add_images(
            master_id=master.id,
            files_data=files_real,
            image_type="REAL",
            is_cover=False,
        )
        assert len(created_real) == 1
        assert created_real[0].image_type == "REAL"
        assert created_real[0].sort_order == 3
        assert created_real[0].is_cover is False

        # 3. Listar imágenes y filtrar por tipo
        all_imgs = service.get_images(master.id)
        assert len(all_imgs) == 3

        cat_imgs = service.get_images(master.id, image_type="CATALOG")
        assert len(cat_imgs) == 2

        real_imgs = service.get_images(master.id, image_type="REAL")
        assert len(real_imgs) == 1

        # 4. Cambiar portada a la segunda imagen
        img2_id = created[1].id
        updated_cover = service.set_cover_image(master.id, img2_id)
        assert updated_cover.is_cover is True
        session.refresh(master)
        assert master.cover_image_url == mock_upload_responses[1]["url"]

        # 5. Reordenar imágenes
        reorder_items = [
            ProductImageReorderItem(id=created_real[0].id, sort_order=1),
            ProductImageReorderItem(id=created[0].id, sort_order=2),
            ProductImageReorderItem(id=created[1].id, sort_order=3),
        ]
        reordered = service.reorder_images(master.id, reorder_items)
        assert reordered[0].id == created_real[0].id
        assert reordered[0].sort_order == 1

        # 6. Actualizar metadatos de una imagen
        service.update_image(
            master.id,
            created[0].id,
            ProductImageUpdate(title="Foto Frontal con Caja"),
        )
        updated_img0 = service.session.get(ProductImage, created[0].id)
        assert updated_img0 is not None
        assert updated_img0.title == "Foto Frontal con Caja"

        # 7. Eliminar imagen de portada: debe reasignar la siguiente disponible
        service.delete_image(master.id, img2_id)
        # El borrado en Cloudinary es diferido (outbox): drenar antes de verificar.
        from app.core.storage.asset_deletion import AssetDeletionService

        AssetDeletionService(session).process_pending()
        mock_delete.assert_called_with(mock_upload_responses[1]["public_id"])
        session.refresh(master)
        assert master.cover_image_url is not None

        # 8. Eliminar las restantes
        service.delete_image(master.id, created[0].id)
        service.delete_image(master.id, created_real[0].id)
        session.refresh(master)
        assert master.cover_image_url is None
        assert len(service.get_images(master.id)) == 0


def test_add_images_persists_orphan_cleanup_when_db_fails(session: Session):
    """Si falla el registro en BD, el asset subido debe quedar en el outbox.

    Regresión: antes se encolaba sin commit y, al revertir el `atomic`, la fila
    se perdía y la imagen quedaba huérfana en Cloudinary.
    """
    from contextlib import contextmanager
    from unittest.mock import patch

    from app.models.pending_asset_deletion import PendingAssetDeletion
    from app.modules.commerce.product_masters.models import ProductImage

    master = make_master(session, 1181, "Ficha con fallo de BD")
    service = ProductMasterService(session)
    upload = {
        "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/1181/pic1.webp",
        "public_id": "uyuni/1181/catalog/pic1",
        "format": "webp",
        "bytes": 10,
        "width": 10,
        "height": 10,
    }

    @contextmanager
    def failing_atomic(session: Session, *_args, **_kwargs):
        yield
        session.rollback()
        raise RuntimeError("fallo de BD simulado")

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image",
            return_value=upload,
        ),
        patch(
            "app.modules.commerce.product_masters.service.atomic",
            failing_atomic,
        ),
    ):
        with pytest.raises(RuntimeError):
            service.add_images(
                master_id=master.id,
                files_data=[
                    {
                        "content": b"fake-jpeg-bytes",
                        "filename": "pic1.jpg",
                        "content_type": "image/jpeg",
                    }
                ],
                image_type="CATALOG",
                is_cover=True,
            )

    session.expire_all()
    pending = session.exec(select(PendingAssetDeletion)).all()
    assert [row.public_id for row in pending] == [upload["public_id"]]
    image_rows = session.exec(
        select(ProductImage).where(ProductImage.product_master_id == master.id)
    ).all()
    assert image_rows == []


def test_product_master_images_api(
    client: TestClient, session: Session, superuser_token_headers: dict[str, str]
):
    from unittest.mock import patch

    master = make_master(session, 1051, "Audífonos Bluetooth Test")

    mock_resp = {
        "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1051/catalog/aud.webp",
        "public_id": "uyuni/products/1051/catalog/aud",
        "format": "webp",
        "bytes": 20480,
        "width": 600,
        "height": 600,
    }

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_up,
        patch(
            "app.core.storage.asset_deletion.cloudinary_service.delete_image"
        ) as mock_del,
    ):
        mock_up.return_value = mock_resp
        mock_del.return_value = True

        # 1. POST /api/commerce/product-masters/{id}/images
        files = [
            (
                "files",
                ("audifonos.jpg", b"fake-jpg-binary-stream", "image/jpeg"),
            )
        ]
        res = client.post(
            f"/api/commerce/product-masters/{master.id}/images",
            files=files,
            data={"image_type": "CATALOG", "is_cover": "true"},
            headers=superuser_token_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 1
        img_id = data[0]["id"]
        assert data[0]["is_cover"] is True
        assert data[0]["url"] == mock_resp["url"]
        assert data[0]["image_type"] == "CATALOG"

        # 2. GET /api/commerce/product-masters/{id} debe incluir images e images_count
        res_master = client.get(
            f"/api/commerce/product-masters/{master.id}",
            headers=superuser_token_headers,
        )
        assert res_master.status_code == 200
        master_data = res_master.json()
        assert master_data["images_count"] == 1
        assert len(master_data["images"]) == 1
        assert master_data["cover_image_url"] == mock_resp["url"]

        # 3. GET /api/commerce/product-masters/{id}/images
        res_imgs = client.get(
            f"/api/commerce/product-masters/{master.id}/images",
            headers=superuser_token_headers,
        )
        assert res_imgs.status_code == 200
        assert len(res_imgs.json()) == 1

        # 4. PATCH /api/commerce/product-masters/{id}/images/{image_id}
        res_patch = client.patch(
            f"/api/commerce/product-masters/{master.id}/images/{img_id}",
            json={"title": "Audífonos In-Ear"},
            headers=superuser_token_headers,
        )
        assert res_patch.status_code == 200
        assert res_patch.json()["title"] == "Audífonos In-Ear"

        # 4.b Verificar que PUT proteja cover_image_url y descarte manipulaciones
        res_put = client.put(
            f"/api/commerce/product-masters/{master.id}",
            json={
                "name": "Audífonos Bluetooth Pro",
                "cover_image_url": "https://fake-link.com/invalido.png",
            },
            headers=superuser_token_headers,
        )
        assert res_put.status_code == 200
        assert res_put.json()["name"] == "Audífonos Bluetooth Pro"
        assert res_put.json()["cover_image_url"] == mock_resp["url"]

        # 5. DELETE /api/commerce/product-masters/{id}/images/{image_id}
        res_del = client.delete(
            f"/api/commerce/product-masters/{master.id}/images/{img_id}",
            headers=superuser_token_headers,
        )
        assert res_del.status_code == 200
        assert res_del.json()["message"] == "Fotografía eliminada exitosamente"

        # Verificar que ya no hay imágenes
        res_empty = client.get(
            f"/api/commerce/product-masters/{master.id}/images",
            headers=superuser_token_headers,
        )
        assert res_empty.status_code == 200
        assert len(res_empty.json()) == 0

        # 6. Test Bulk Delete /api/commerce/product-masters/{id}/images/bulk-delete
        mock_up.side_effect = [mock_resp, mock_resp]
        res_upload_2 = client.post(
            f"/api/commerce/product-masters/{master.id}/images",
            files=[
                ("files", ("pic1.jpg", b"fake1", "image/jpeg")),
                ("files", ("pic2.jpg", b"fake2", "image/jpeg")),
            ],
            headers=superuser_token_headers,
        )
        assert res_upload_2.status_code == 200
        ids_to_del = [img["id"] for img in res_upload_2.json()]
        res_bulk_del = client.post(
            f"/api/commerce/product-masters/{master.id}/images/bulk-delete",
            json={"image_ids": ids_to_del},
            headers=superuser_token_headers,
        )
        assert res_bulk_del.status_code == 200
        assert res_bulk_del.json()["deleted_count"] == 2


def test_detect_portal_classification():
    portal, label = detect_portal(
        "https://www.amazon.co.uk/Fitabok-Electric-Heater-Portable-Protection/dp/B0FJ8GPS3J"
    )
    assert portal == "AMAZON"
    assert label == "Amazon UK"

    portal, label = detect_portal("https://www.amazon.es/dp/B08XJ8P9W9")
    assert portal == "AMAZON"
    assert label == "Amazon España"

    portal, label = detect_portal("https://www.ebay.com/itm/123456789")
    assert portal == "EBAY"
    assert label == "eBay"

    portal, label = detect_portal("https://es.aliexpress.com/item/100500123.html")
    assert portal == "ALIEXPRESS"
    assert label == "AliExpress"

    portal, label = detect_portal("https://spanish.alibaba.com/p-detail/sample.html")
    assert portal == "ALIBABA"
    assert label == "Alibaba"

    portal, label = detect_portal("https://www.walmart.com/ip/seort/123456")
    assert portal == "WALMART"
    assert label == "Walmart"

    portal, label = detect_portal("https://articulo.mercadolibre.com.bo/MLC-123")
    assert portal == "MERCADOLIBRE"
    assert label == "MercadoLibre"

    portal, label = detect_portal("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert portal == "YOUTUBE"
    assert label == "YouTube"

    portal, label = detect_portal("https://www.tiktok.com/@user/video/12345")
    assert portal == "TIKTOK"
    assert label == "TikTok"

    portal, label = detect_portal("https://sifsof.com/product/sphygmomanometer")
    assert portal == "OTHER"
    assert label == "Sifsof"


def test_product_master_external_links_service(session: Session):
    service = ProductMasterService(session)

    # 1. Crear ficha con initial_external_url -> crea enlace automáticamente
    master = service.create(
        ProductMaster(
            name="Calefactor Fitabok",
            official_price=250.0,
            minimum_price=200.0,
        ),
        initial_external_url="https://www.amazon.co.uk/dp/B0FJ8GPS3J",
    )

    links = service.get_external_links(master.id)
    assert len(links) == 1
    assert links[0].portal == "AMAZON"
    assert links[0].label == "Amazon UK"
    assert links[0].is_primary is True
    assert links[0].is_public is True
    assert links[0].sort_order == 1

    # 2. Agregar segundo enlace privado (Alibaba)
    alibaba_link = service.add_external_link(
        master_id=master.id,
        url="https://spanish.alibaba.com/p-detail/12345.html",
        label=None,  # auto-detect
        is_public=False,
    )
    assert alibaba_link.portal == "ALIBABA"
    assert alibaba_link.label == "Alibaba"
    assert alibaba_link.is_primary is False
    assert alibaba_link.is_public is False
    assert alibaba_link.sort_order == 2

    # Verificar filtro only_public
    public_links = service.get_external_links(master.id, only_public=True)
    assert len(public_links) == 1
    assert public_links[0].portal == "AMAZON"

    # 3. Cambiar Alibaba como enlace principal
    service.set_primary_external_link(master.id, alibaba_link.id)
    links_after_primary = service.get_external_links(master.id)
    primary_link = next(lnk for lnk in links_after_primary if lnk.is_primary)
    assert primary_link.id == alibaba_link.id

    # 4. Eliminar el enlace primario (Alibaba) -> promueve el siguiente (Amazon)
    service.delete_external_link(master.id, alibaba_link.id)
    remaining_links = service.get_external_links(master.id)
    assert len(remaining_links) == 1
    assert remaining_links[0].is_primary is True
    assert remaining_links[0].portal == "AMAZON"

    # 5. Eliminar último enlace -> sin enlaces
    service.delete_external_link(master.id, remaining_links[0].id)
    assert len(service.get_external_links(master.id)) == 0


def test_product_master_external_links_api(
    client: TestClient, superuser_token_headers: dict, session: Session
):
    service = ProductMasterService(session)
    master = service.create(
        ProductMaster(
            name="Proyector TP360",
            official_price=450.0,
            minimum_price=380.0,
        )
    )

    # 1. POST /api/commerce/product-masters/{id}/links (Amazon)
    res_add1 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={
            "url": "https://www.amazon.es/dp/B00123456",
            "label": "Ficha Amazon España",
        },
        headers=superuser_token_headers,
    )
    assert res_add1.status_code == 200
    link1 = res_add1.json()
    assert link1["portal"] == "AMAZON"
    assert link1["label"] == "Ficha Amazon España"
    assert link1["is_primary"] is True
    link1_id = link1["id"]

    # 2. POST /api/commerce/product-masters/{id}/links (Alibaba sin label -> auto)
    res_add2 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={"url": "https://spanish.alibaba.com/p-detail/projector-tp360.html"},
        headers=superuser_token_headers,
    )
    assert res_add2.status_code == 200
    link2 = res_add2.json()
    assert link2["portal"] == "ALIBABA"
    assert link2["label"] == "Alibaba"
    assert link2["is_primary"] is False
    link2_id = link2["id"]

    # 3. GET /api/commerce/product-masters/{id} verifica external_links y count
    res_master = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    assert res_master.status_code == 200
    master_data = res_master.json()
    assert master_data["external_links_count"] == 2
    assert len(master_data["external_links"]) == 2
    assert master_data["external_info_url"] == "https://www.amazon.es/dp/B00123456"

    # 4. PATCH /api/commerce/product-masters/{id}/links/{link_id}/primary
    res_primary = client.patch(
        f"/api/commerce/product-masters/{master.id}/links/{link2_id}/primary",
        headers=superuser_token_headers,
    )
    assert res_primary.status_code == 200
    assert res_primary.json()["is_primary"] is True

    # 4.b Verificar que external_info_url ahora refleje el nuevo enlace primario
    res_master2 = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    assert res_master2.status_code == 200
    assert res_master2.json()["external_info_url"] == link2["url"]

    # 4.c Modificar is_public a false vía PATCH
    res_patch_priv = client.patch(
        f"/api/commerce/product-masters/{master.id}/links/{link2_id}",
        json={"is_public": False},
        headers=superuser_token_headers,
    )
    assert res_patch_priv.status_code == 200
    assert res_patch_priv.json()["is_public"] is False

    # 4.d GET con ?only_public=true
    res_pub_only = client.get(
        f"/api/commerce/product-masters/{master.id}/links?only_public=true",
        headers=superuser_token_headers,
    )
    assert res_pub_only.status_code == 200
    pub_links = res_pub_only.json()
    assert len(pub_links) == 1
    assert pub_links[0]["id"] == link1_id

    # 5. PUT /api/commerce/product-masters/{id}/links/reorder
    res_reorder = client.put(
        f"/api/commerce/product-masters/{master.id}/links/reorder",
        json=[{"id": link2_id, "sort_order": 1}, {"id": link1_id, "sort_order": 2}],
        headers=superuser_token_headers,
    )
    assert res_reorder.status_code == 200
    reordered = res_reorder.json()
    assert reordered[0]["id"] == link2_id

    # 6. DELETE /api/commerce/product-masters/{id}/links/{link_id}
    res_del = client.delete(
        f"/api/commerce/product-masters/{master.id}/links/{link2_id}",
        headers=superuser_token_headers,
    )
    assert res_del.status_code == 200
    assert res_del.json()["message"] == "Enlace externo eliminado exitosamente"

    # 7. MARKETPLACE Links: Múltiples publicaciones ("Liz y Henry")
    # 7.a Añadir publicación de Marketplace de Liz
    res_mkt1 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={
            "url": "https://www.facebook.com/marketplace/item/999111/",
            "link_type": "MARKETPLACE",
            "label": "Marketplace - Liz (La Paz)",
        },
        headers=superuser_token_headers,
    )
    assert res_mkt1.status_code == 200
    mkt1 = res_mkt1.json()
    assert mkt1["link_type"] == "MARKETPLACE"
    assert mkt1["portal"] == "FACEBOOK"
    assert mkt1["label"] == "Marketplace - Liz (La Paz)"
    assert mkt1["is_primary"] is True

    # 7.b Añadir publicación de Marketplace de Henry
    res_mkt2 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={
            "url": "https://www.facebook.com/marketplace/item/888222/",
            "link_type": "MARKETPLACE",
            "label": "Marketplace - Henry (Central)",
        },
        headers=superuser_token_headers,
    )
    assert res_mkt2.status_code == 200
    mkt2 = res_mkt2.json()
    assert mkt2["link_type"] == "MARKETPLACE"
    assert mkt2["is_primary"] is False

    # 7.c Verificar que la ficha maestra refleja marketplace y reference links
    res_master3 = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    assert res_master3.status_code == 200
    m_data3 = res_master3.json()
    assert m_data3["is_published_marketplace"] is True
    assert (
        m_data3["marketplace_url"]
        == "https://www.facebook.com/marketplace/item/999111/"
    )
    assert m_data3["external_info_url"] == "https://www.amazon.es/dp/B00123456"
    assert m_data3["reference_links_count"] == 1
    assert m_data3["marketplace_links_count"] == 2
    assert len(m_data3["marketplace_links"]) == 2

    # 7.d Filtrar links por link_type=MARKETPLACE
    res_filter_mkt = client.get(
        f"/api/commerce/product-masters/{master.id}/links?link_type=MARKETPLACE",
        headers=superuser_token_headers,
    )
    assert res_filter_mkt.status_code == 200
    mkt_only = res_filter_mkt.json()
    assert len(mkt_only) == 2
    assert all(lnk["link_type"] == "MARKETPLACE" for lnk in mkt_only)

    # 7.e Fijar mkt2 como primario no debe desmarcar el primario de REFERENCE
    res_mkt2_pri = client.patch(
        f"/api/commerce/product-masters/{master.id}/links/{mkt2['id']}/primary",
        headers=superuser_token_headers,
    )
    assert res_mkt2_pri.status_code == 200
    assert res_mkt2_pri.json()["is_primary"] is True

    res_master4 = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    m_data4 = res_master4.json()
    assert (
        m_data4["marketplace_url"]
        == "https://www.facebook.com/marketplace/item/888222/"
    )
    assert m_data4["external_info_url"] == "https://www.amazon.es/dp/B00123456"

    # 7.f PUT stale con is_published_marketplace=False no sobrescribe la evidencia real
    res_stale_put = client.put(
        f"/api/commerce/product-masters/{master.id}",
        json={"is_published_marketplace": False},
        headers=superuser_token_headers,
    )
    assert res_stale_put.status_code == 200
    assert res_stale_put.json()["is_published_marketplace"] is True

    # 7.g Al eliminar todos los links MARKETPLACE -> is_published_marketplace = False
    for mkt_id in (mkt1["id"], mkt2["id"]):
        r_del_mkt = client.delete(
            f"/api/commerce/product-masters/{master.id}/links/{mkt_id}",
            headers=superuser_token_headers,
        )
        assert r_del_mkt.status_code == 200

    res_master5 = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    assert res_master5.status_code == 200
    assert res_master5.json()["is_published_marketplace"] is False
    assert res_master5.json()["marketplace_links_count"] == 0


def test_update_product_master_does_not_duplicate_existing_links(
    client: TestClient, superuser_token_headers: dict
):
    ref_url = "https://www.amazon.co.uk/Compatible-Control-Schedule-Function-Required/dp/B07QWKDT96"
    mkt_url = "https://www.facebook.com/marketplace/item/123456/"
    payload = {
        "name": "Set de 2 Enchufes",
        "description": "s",
        "official_price": 10.0,
        "minimum_price": 10.0,
        "published_price": 10.0,
        "currency": "BOB",
        "external_info_url": ref_url,
        "marketplace_url": mkt_url,
        "features": "• test",
        "is_active": True,
    }

    res_create = client.post(
        "/api/commerce/product-masters/",
        json=payload,
        headers=superuser_token_headers,
    )
    assert res_create.status_code == 200
    created = res_create.json()
    master_id = created["id"]
    assert created["reference_links_count"] == 1
    assert created["marketplace_links_count"] == 1

    # PUT inmediato con el mismo payload (como ocurre al guardar en el formulario)
    res_update = client.put(
        f"/api/commerce/product-masters/{master_id}",
        json=payload,
        headers=superuser_token_headers,
    )
    assert res_update.status_code == 200
    updated = res_update.json()
    assert updated["reference_links_count"] == 1
    assert len(updated["reference_links"]) == 1
    assert updated["reference_links"][0]["url"] == ref_url
    assert updated["reference_links"][0]["is_primary"] is True
    assert updated["marketplace_links_count"] == 1
    assert len(updated["marketplace_links"]) == 1
    assert updated["marketplace_links"][0]["url"] == mkt_url
    assert updated["marketplace_links"][0]["is_primary"] is True

    # Un enlace secundario enviado en PUT debe promoverse a primario sin duplicarse
    second_ref = "https://spanish.alibaba.com/p-detail/enchufes-999.html"
    res_add = client.post(
        f"/api/commerce/product-masters/{master_id}/links",
        json={"url": second_ref, "link_type": "REFERENCE"},
        headers=superuser_token_headers,
    )
    assert res_add.status_code == 200
    assert res_add.json()["is_primary"] is False

    res_promote = client.put(
        f"/api/commerce/product-masters/{master_id}",
        json={"external_info_url": second_ref},
        headers=superuser_token_headers,
    )
    assert res_promote.status_code == 200
    promoted = res_promote.json()
    assert promoted["reference_links_count"] == 2
    assert promoted["external_info_url"] == second_ref
    primaries = [lnk for lnk in promoted["reference_links"] if lnk["is_primary"]]
    assert len(primaries) == 1
    assert primaries[0]["url"] == second_ref


def test_video_embed_resolution_and_multi_video_links_api(
    client: TestClient, superuser_token_headers: dict, session: Session
):
    # 1. Validar parser seguro de embed_url y player_type
    embed, mode = resolve_video_embed("https://www.youtube.com/shorts/dQw4w9WgXcQ")
    assert embed == "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"
    assert mode == "EMBED_IFRAME"

    embed_yt, mode_yt = resolve_video_embed("https://youtu.be/abc123XYZ_-")
    assert embed_yt == "https://www.youtube-nocookie.com/embed/abc123XYZ_-"
    assert mode_yt == "EMBED_IFRAME"

    embed_tt, mode_tt = resolve_video_embed(
        "https://www.tiktok.com/@novabox/video/7399123456789012345"
    )
    assert embed_tt == "https://www.tiktok.com/embed/v2/7399123456789012345"
    assert mode_tt == "EMBED_IFRAME"

    embed_tt_short, mode_tt_short = resolve_video_embed(
        "https://vm.tiktok.com/ZMjShortCode/"
    )
    assert embed_tt_short is None
    assert mode_tt_short == "EXTERNAL_ONLY"

    embed_ig, mode_ig = resolve_video_embed("https://www.instagram.com/reel/Cx123AbC/")
    assert embed_ig == "https://www.instagram.com/reel/Cx123AbC/embed"
    assert mode_ig == "EMBED_IFRAME"

    embed_fb, mode_fb = resolve_video_embed("https://www.facebook.com/reel/987654321")
    assert embed_fb is not None and embed_fb.startswith(
        "https://www.facebook.com/plugins/video.php?href="
    )
    assert mode_fb == "EMBED_IFRAME"

    embed_vm, mode_vm = resolve_video_embed("https://vimeo.com/123456789")
    assert embed_vm == "https://player.vimeo.com/video/123456789"
    assert mode_vm == "EMBED_IFRAME"

    embed_mp4, mode_mp4 = resolve_video_embed(
        "https://res.cloudinary.com/demo/video/upload/v1/uyuni/capibara.mp4"
    )
    assert (
        embed_mp4
        == "https://res.cloudinary.com/demo/video/upload/v1/uyuni/capibara.mp4"
    )
    assert mode_mp4 == "HTML5_VIDEO"

    embed_unsafe, mode_unsafe = resolve_video_embed("https://evil.example.com/x")
    assert embed_unsafe is None
    assert mode_unsafe == "EXTERNAL_ONLY"

    # 2. API multi-video en ProductMaster
    service = ProductMasterService(session)
    master = service.create(
        ProductMaster(
            name="Lámpara Capibara Video Test",
            official_price=120.0,
            minimum_price=95.0,
            published_price=110.0,
        )
    )
    assert master.has_video is False

    # 2.a Agregar YouTube Shorts (VIDEO #1 -> marca has_video=True)
    res_v1 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={
            "url": "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            "link_type": "VIDEO",
            "label": "Unboxing YouTube Shorts",
            "is_public": True,
        },
        headers=superuser_token_headers,
    )
    assert res_v1.status_code == 200
    v1 = res_v1.json()
    assert v1["link_type"] == "VIDEO"
    assert v1["portal"] == "YOUTUBE"
    assert v1["is_primary"] is True
    assert v1["embed_url"] == "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"
    assert v1["player_type"] == "EMBED_IFRAME"

    # 2.b Agregar TikTok + video interno MP4 (is_public=False)
    res_v2 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={
            "url": "https://www.tiktok.com/@novabox/video/7399123456789012345",
            "link_type": "VIDEO",
            "label": "Demo TikTok Live",
            "is_public": True,
        },
        headers=superuser_token_headers,
    )
    assert res_v2.status_code == 200
    v2 = res_v2.json()
    assert v2["is_primary"] is False
    assert v2["player_type"] == "EMBED_IFRAME"

    res_v3 = client.post(
        f"/api/commerce/product-masters/{master.id}/links",
        json={
            "url": "https://res.cloudinary.com/demo/video/upload/v1/test.mp4",
            "link_type": "VIDEO",
            "label": "Video Interno Prueba",
            "is_public": False,
        },
        headers=superuser_token_headers,
    )
    assert res_v3.status_code == 200
    v3 = res_v3.json()
    assert v3["portal"] == "CLOUDINARY"
    assert v3["player_type"] == "HTML5_VIDEO"

    # 2.c GET ficha maestra debe traer video_links, video_links_count y has_video=True
    res_pm = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    assert res_pm.status_code == 200
    pm_data = res_pm.json()
    assert pm_data["has_video"] is True
    assert pm_data["video_links_count"] == 3
    assert len(pm_data["video_links"]) == 3

    # 2.d Filtrar listado maestro por has_video=true
    res_has_vid = client.get(
        "/api/commerce/product-masters/",
        params={"has_video": "true"},
        headers=superuser_token_headers,
    )
    assert res_has_vid.status_code == 200
    assert any(m["id"] == str(master.id) for m in res_has_vid.json())

    # 2.e Filtrar /links por link_type=VIDEO y only_public=true
    res_pub_vids = client.get(
        f"/api/commerce/product-masters/{master.id}/links",
        params={"link_type": "VIDEO", "only_public": "true"},
        headers=superuser_token_headers,
    )
    assert res_pub_vids.status_code == 200
    assert [lnk["id"] for lnk in res_pub_vids.json()] == [v1["id"], v2["id"]]

    # 2.f Eliminar todos los videos -> has_video vuelve a False
    for vid_id in (v1["id"], v2["id"], v3["id"]):
        r_del = client.delete(
            f"/api/commerce/product-masters/{master.id}/links/{vid_id}",
            headers=superuser_token_headers,
        )
        assert r_del.status_code == 200

    res_pm_after = client.get(
        f"/api/commerce/product-masters/{master.id}",
        headers=superuser_token_headers,
    )
    assert res_pm_after.status_code == 200
    assert res_pm_after.json()["has_video"] is False
    assert res_pm_after.json()["video_links_count"] == 0


def test_investment_round_and_batch_costing_modalities(
    client, superuser_token_headers, session: Session
):
    from app.modules.commerce.batches.service import BatchService
    from app.modules.commerce.products.service import ProductService
    from app.modules.commerce.rounds.models import InvestmentRound
    from app.modules.commerce.rounds.service import InvestmentRoundService
    from app.modules.commerce.sales.schemas import SaleCreate, SaleItemCreate
    from app.modules.commerce.sales.service import SaleService

    round_service = InvestmentRoundService(session)
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # 1. Crear Ronda de Inversión 04 con capital inicial 0.0
    ronda = round_service.create(
        InvestmentRound(
            code="RONDA-04-TEST",
            name="Ronda 4 (Campaña Fin de Año)",
            capital_invested=0.0,
            status="ACTIVE",
        )
    )
    assert ronda.capital_invested == 0.0
    assert ronda.status == "ACTIVE"

    # Verificar métricas iniciales
    res_m = client.get(
        f"/api/commerce/rounds/{ronda.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_m.status_code == 200
    metrics = res_m.json()
    assert metrics["capital_invested"] == 0.0
    assert metrics["batches_count"] == 0

    # 2. Opción 1: Caja Amazon Mixta (WEIGHTED_RETAIL)
    # Lote cerrado de 2000 Bs (compra 1800 + flete 200)
    batch_liq = batch_service.create(
        Batch(
            code="AMZ-BOX-2026",
            name="Caja Amazon Liquidación",
            investment_round_id=ronda.id,
            costing_method="WEIGHTED_RETAIL",
            purchase_price=1800.0,
            freight_cost=200.0,
        )
    )
    assert batch_liq.total_cost == 2000.0

    # La ronda debe haber actualizado automáticamente su capital_invested a 2000.0
    ronda_refreshed = round_service.get_by_id(ronda.id)
    assert ronda_refreshed is not None
    assert ronda_refreshed.capital_invested == 2000.0

    # Añadir productos a la caja de liquidación
    m_radio = make_master(
        session,
        301,
        "Radio Pantalla Car",
        published_price=700.0,
        official_price=800.0,
        minimum_price=500.0,
    )
    m_cable = make_master(
        session,
        302,
        "Cable USB C",
        published_price=30.0,
        official_price=35.0,
        minimum_price=20.0,
    )
    m_merma = make_master(
        session,
        303,
        "Foco Roto",
        published_price=50.0,
        official_price=50.0,
        minimum_price=20.0,
    )

    p_radio = product_service.create(
        Product(
            master_product_id=m_radio.id,
            batch_id=batch_liq.id,
            initial_quantity=1,
        )
    )
    p_cable = product_service.create(
        Product(
            master_product_id=m_cable.id,
            batch_id=batch_liq.id,
            initial_quantity=10,
        )
    )
    # Añadir merma física
    product_service.create(
        Product(
            master_product_id=m_merma.id,
            batch_id=batch_liq.id,
            initial_quantity=1,
            merma_quantity=1,
        )
    )

    # Ejecutar prorrateo ponderado por valor comercial (published_price)
    batch_alloc = batch_service.allocate_relative_costs(
        batch_liq.id, basis="published_price"
    )
    assert batch_alloc is not None

    p_radio_up = product_service.get_by_id(p_radio.id)
    p_cable_up = product_service.get_by_id(p_cable.id)
    assert p_radio_up is not None and p_cable_up is not None
    # Valor base: Radio = 700 * 1 = 700; Cable = 30 * 10 = 300. Total = 1000.
    # Factor de costo = 2000 / 1000 = 2.0
    # Costo Radio = 700 * 2.0 = 1400.0
    # Costo Cable unitario = 30 * 2.0 = 60.0
    # Cuadre: 1400.0 * 1 + 60.0 * 10 = 2000.0 (exacto a batch_liq.total_cost)
    assert p_radio_up.cost_price == 1400.0
    assert p_cable_up.cost_price == 60.0

    # 3. Opción 2: Reposición Bajo Demanda (SPECIFIC_ITEM / Bottom-Up)
    batch_spot = batch_service.create(
        Batch(
            code="SPOT-REORDER-01",
            name="Reposición a Pedido",
            investment_round_id=ronda.id,
            costing_method="SPECIFIC_ITEM",
            purchase_price=0.0,
            freight_cost=50.0,
        )
    )
    m_taladro = make_master(
        session,
        304,
        "Taladro Pro",
        published_price=350.0,
        minimum_price=300.0,
    )
    p_taladro = product_service.create(
        Product(
            master_product_id=m_taladro.id,
            batch_id=batch_spot.id,
            initial_quantity=2,
            cost_price=100.0,  # Comprado a 100 Bs c/u
        )
    )
    # Lote de reposición debe calcular automáticamente:
    # purchase_price = 2 * 100 = 200.0
    # total_cost = 200 + 50 (flete) = 250.0
    # unit_cost = 250 / 2 = 125.0
    batch_spot_up = batch_service.get_by_id(batch_spot.id)
    assert batch_spot_up is not None
    assert batch_spot_up.purchase_price == 200.0
    assert batch_spot_up.total_cost == 250.0
    assert batch_spot_up.unit_cost == 125.0

    # Y la ronda debe sumar ambos lotes: 2000 + 250 = 2250.0
    ronda_both = round_service.get_by_id(ronda.id)
    assert ronda_both is not None
    assert ronda_both.capital_invested == 2250.0

    # 4. Registrar Ventas y Verificar Break-Even
    # Venta de Radio a 700 Bs
    sale_service.create(
        SaleCreate(
            customer_name="Cliente A",
            channel="Marketplace",
            payment_method="QR",
            payment_status="COLLECTED",
            items=[SaleItemCreate(product_id=p_radio.id, quantity=1, unit_price=700.0)],
        )
    )
    # Venta de 2 Taladros a 350 Bs c/u (700 Bs)
    sale_service.create(
        SaleCreate(
            customer_name="Cliente B",
            channel="WhatsApp",
            payment_method="CASH",
            payment_status="COLLECTED",
            items=[
                SaleItemCreate(product_id=p_taladro.id, quantity=2, unit_price=350.0)
            ],
        )
    )

    # Métricas de ronda tras 1400 Bs recuperados (1400 / 2250 = ~62.22%)
    res_m2 = client.get(
        f"/api/commerce/rounds/{ronda.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_m2.status_code == 200
    m2 = res_m2.json()
    assert m2["capital_invested"] == 2250.0
    assert m2["capital_recovered"] == 1400.0
    assert m2["is_break_even"] is False
    assert m2["status"] == "IN_RECOVERY"

    # Venta restante de 10 cables a 90 Bs c/u (900 Bs) -> Total = 1400 + 900 = 2300 Bs
    sale_service.create(
        SaleCreate(
            customer_name="Cliente Mayorista",
            channel="Marketplace",
            payment_method="QR",
            payment_status="COLLECTED",
            items=[SaleItemCreate(product_id=p_cable.id, quantity=10, unit_price=90.0)],
        )
    )

    # Ahora capital_recovered (2300) > capital_invested (2250): BREAK-EVEN ALCANZADO
    res_m3 = client.get(
        f"/api/commerce/rounds/{ronda.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_m3.status_code == 200
    m3 = res_m3.json()
    assert m3["capital_recovered"] == 2300.0
    assert m3["net_profit"] == 50.0
    assert m3["is_break_even"] is True
    assert m3["available_items"] == 0  # Todo vendido
    assert m3["status"] == "LIQUIDATED"


def test_personal_used_items_consignment_and_handmade_flow(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    round_service = InvestmentRoundService(session)
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # 1. Crear Ronda de Inversión abierta (Bazar y Artesanías)
    ronda = round_service.create(
        InvestmentRound(
            code="RND-BAZAR",
            name="Ronda Bazar y Manufacturas",
            capital_invested=0.0,
            status="ACTIVE",
        )
    )

    # 2. Crear Lote dinámico sin costo inicial de compra (0 Bs inicial)
    batch = batch_service.create(
        Batch(
            name="Lote Bazar Cosas Usadas y Artesanías",
            code="LOT-BAZAR-01",
            costing_method="SPECIFIC_ITEM",
            purchase_price=0.0,
            freight_cost=0.0,
            initial_items_count=0,
            investment_round_id=ronda.id,
        )
    )
    assert batch.purchase_price == 0.0
    assert batch.total_cost == 0.0
    assert batch.initial_items_count == 0

    # Tanda 1: Cosas Propias de Socios (Costo Cero / Ganancia Pura)
    m_propia = make_master(
        session,
        101,
        "Chaqueta Cuero Usada (Propia)",
        official_price=150.0,
        published_price=120.0,
        minimum_price=100.0,
    )
    p_propia = product_service.create(
        Product(
            master_product_id=m_propia.id,
            batch_id=batch.id,
            cost_price=0.0,
            initial_quantity=1,
        )
    )
    b_step1 = batch_service.get_by_id(batch.id)
    assert b_step1.initial_items_count == 1
    assert b_step1.total_cost == 0.0  # Sin deuda ni capital comprometido

    # Tanda 2: Consignación de Familiar (Pago acordado al vender)
    m_primo = make_master(
        session,
        102,
        "Bicicleta Montaña (Consignación Primo)",
        official_price=400.0,
        published_price=350.0,
        minimum_price=300.0,
    )
    p_primo = product_service.create(
        Product(
            master_product_id=m_primo.id,
            batch_id=batch.id,
            cost_price=200.0,  # Pago comprometido para el familiar
            initial_quantity=1,
        )
    )
    b_step2 = batch_service.get_by_id(batch.id)
    assert b_step2.initial_items_count == 2
    assert b_step2.purchase_price == 200.0  # Sumó la obligación del ítem
    assert b_step2.total_cost == 200.0

    # Tanda 3: Producto Hecho a Mano / Artesanías (Costo de insumos y materiales)
    m_artesania = make_master(
        session,
        103,
        "Arreglo Floral Navideño Hecho a Mano",
        official_price=100.0,
        published_price=90.0,
        minimum_price=75.0,
    )
    p_artesania = product_service.create(
        Product(
            master_product_id=m_artesania.id,
            batch_id=batch.id,
            cost_price=30.0,  # Materiales (flores, cintas, base)
            initial_quantity=1,
        )
    )
    b_step3 = batch_service.get_by_id(batch.id)
    assert b_step3.initial_items_count == 3
    assert b_step3.purchase_price == 230.0  # 200 + 30
    assert b_step3.total_cost == 230.0

    # 3. Venta 1: Chaqueta Propia vendida en 110 Bs
    # Al ser costo 0, la ganancia neta es el 100% del ingreso (110 Bs)
    s1 = sale_service.create(
        SaleCreate(
            customer_name="Cliente Usados 1",
            channel="Marketplace",
            items=[
                SaleItemCreate(product_id=p_propia.id, quantity=1, unit_price=110.0)
            ],
        )
    )
    assert s1.total_collected == 110.0
    assert s1.total_cost == 0.0
    assert s1.net_profit == 110.0

    # 4. Venta 2: Bicicleta en Consignación vendida en 320 Bs
    # Cobrado: 320 Bs, Costo (pago al familiar): 200 Bs, Ganancia Uyuni: 120 Bs
    s2 = sale_service.create(
        SaleCreate(
            customer_name="Cliente Usados 2",
            channel="Facebook",
            items=[SaleItemCreate(product_id=p_primo.id, quantity=1, unit_price=320.0)],
        )
    )
    assert s2.total_collected == 320.0
    assert s2.total_cost == 200.0
    assert s2.net_profit == 120.0

    # 5. Venta 3: Arreglo Hecho a Mano vendido en 85 Bs
    # Cobrado: 85 Bs, Insumos: 30 Bs, Ganancia: 55 Bs
    s3 = sale_service.create(
        SaleCreate(
            customer_name="Cliente Navidad",
            channel="Local",
            items=[
                SaleItemCreate(product_id=p_artesania.id, quantity=1, unit_price=85.0)
            ],
        )
    )
    assert s3.total_collected == 85.0
    assert s3.total_cost == 30.0
    assert s3.net_profit == 55.0

    # 6. Consultar métricas de la Ronda vía API
    res_m = client.get(
        f"/api/commerce/rounds/{ronda.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_m.status_code == 200
    m = res_m.json()
    # Total invertido/comprometido: 230 Bs (0 propia + 200 primo + 30 materiales)
    assert m["capital_invested"] == 230.0
    # Total recaudado: 110 + 320 + 85 = 515 Bs
    assert m["capital_recovered"] == 515.0
    # Ganancia neta: 515 - 230 = 285 Bs
    assert m["net_profit"] == 285.0
    assert m["available_items"] == 0
    assert m["sold_items"] == 3
    assert m["is_break_even"] is True
    assert m["status"] == "LIQUIDATED"


def test_delete_investment_round_integrity(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    round_service = InvestmentRoundService(session)
    batch_service = BatchService(session)

    # 1. Ronda sin lotes asociados: debe permitir eliminar limpiamente
    ronda_vacia = round_service.create(
        InvestmentRound(
            code="RND-EMPTY",
            name="Ronda de Prueba Vacía",
            capital_invested=0.0,
            status="ACTIVE",
        )
    )
    res_del_ok = client.delete(
        f"/api/commerce/rounds/{ronda_vacia.id}",
        headers=superuser_token_headers,
    )
    assert res_del_ok.status_code == 200
    assert "eliminada correctamente" in res_del_ok.json()["message"]
    assert round_service.get_by_id(ronda_vacia.id) is None

    # 2. Ronda con lotes asociados: debe rechazar la eliminación (HTTP 400)
    ronda_con_lote = round_service.create(
        InvestmentRound(
            code="RND-WITH-BATCH",
            name="Ronda con Lotes Asociados",
            capital_invested=500.0,
            status="ACTIVE",
        )
    )
    batch = batch_service.create(
        Batch(
            code="BATCH-RND-TEST",
            name="Lote Asociado a Ronda",
            investment_round_id=ronda_con_lote.id,
            purchase_price=500.0,
        )
    )

    res_del_blocked = client.delete(
        f"/api/commerce/rounds/{ronda_con_lote.id}",
        headers=superuser_token_headers,
    )
    assert res_del_blocked.status_code == 400
    detail = res_del_blocked.json()["detail"]
    assert "No se puede eliminar la ronda" in detail
    assert "1 lote(s) asociado(s)" in detail

    # 3. No se puede desasociar el lote: la ronda sigue bloqueada para borrado
    with pytest.raises(BadRequestException):
        batch_service.update(batch.id, {"investment_round_id": None})

    res_del_still_blocked = client.delete(
        f"/api/commerce/rounds/{ronda_con_lote.id}",
        headers=superuser_token_headers,
    )
    assert res_del_still_blocked.status_code == 400
    assert round_service.get_by_id(ronda_con_lote.id) is not None


def test_investment_round_autogenerate_code_and_field_protection(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    round_service = InvestmentRoundService(session)
    batch_service = BatchService(session)

    # 1. Crear ronda sin código: backend debe autogenerar "RONDA-XX"
    res_create = client.post(
        "/api/commerce/rounds/",
        headers=superuser_token_headers,
        json={"name": "Ronda Sin Código Manual"},
    )
    assert res_create.status_code == 200
    ronda_data = res_create.json()
    assert ronda_data["code"].startswith("RONDA-")

    ronda_id = uuid.UUID(ronda_data["id"])

    # 2. Asociar un lote con costo de 1000 Bs
    batch_service.create(
        Batch(
            code="BATCH-PROT-01",
            name="Caja Protección",
            investment_round_id=ronda_id,
            purchase_price=1000.0,
            freight_cost=0.0,
        )
    )

    ronda_synced = round_service.get_by_id(ronda_id)
    assert ronda_synced.capital_invested == 1000.0

    # 3. Intentar alterar capital_invested y status manualmente mediante PUT
    res_update = client.put(
        f"/api/commerce/rounds/{ronda_id}",
        headers=superuser_token_headers,
        json={
            "name": "Ronda Nombre Actualizado",
            "capital_invested": 99999.0,  # Intento de vulnerar capital
            "status": "LIQUIDATED",  # Intento de alterar estado (protegido)
            "observations": "Acuerdo entre socios",
        },
    )
    assert res_update.status_code == 200
    updated_data = res_update.json()
    assert updated_data["name"] == "Ronda Nombre Actualizado"
    assert updated_data["observations"] == "Acuerdo entre socios"
    # El backend debe haber preservado la verdad matemática de los lotes:
    assert updated_data["capital_invested"] == 1000.0
    assert updated_data["status"] != "LIQUIDATED"

    # 4. Un status fuera del enum financiero es rechazado por validación (422)
    res_invalid = client.put(
        f"/api/commerce/rounds/{ronda_id}",
        headers=superuser_token_headers,
        json={"status": "closed"},
    )
    assert res_invalid.status_code == 422


def test_batch_integrity_and_financial_status_flow(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # 1. Crear lote sin código: backend debe autogenerar "CAJA-XX"
    res_create = client.post(
        "/api/commerce/batches/",
        headers=superuser_token_headers,
        json={
            "name": "Caja Prueba Integridad",
            "investment_round_id": str(make_round(session).id),
            "costing_method": "WEIGHTED_RETAIL",
            "purchase_price": 500.0,
            "freight_cost": 50.0,
        },
    )
    assert res_create.status_code == 200
    b_data = res_create.json()
    assert b_data["code"].startswith("CAJA-")
    assert b_data["total_cost"] == 550.0  # 500 + 50
    assert b_data["financial_status"] == "EN_RECUPERACION"

    batch_id = uuid.UUID(b_data["id"])

    # 2. Agregar productos físicos al lote
    m = make_master(
        session, 991, "Item Lote Test", published_price=300.0, minimum_price=250.0
    )
    p = product_service.create(
        Product(
            master_product_id=m.id,
            batch_id=batch_id,
            initial_quantity=2,
            cost_price=275.0,
        )
    )

    # Verificar que el lote sincronizó conteos
    b_after_p = batch_service.get_by_id(batch_id)
    assert b_after_p.initial_items_count == 2
    assert b_after_p.sellable_items_count == 2

    # 3. Intentar sobreescribir initial_items_count, total_cost a mano vía PUT
    res_put = client.put(
        f"/api/commerce/batches/{batch_id}",
        headers=superuser_token_headers,
        json={
            "name": "Caja Nombre Modificado",
            "initial_items_count": 999,  # Intento de alterar conteo
            "total_cost": 10.0,  # Intento de alterar costo total
            "freight_cost": 100.0,  # Cambio real permitido de flete
        },
    )
    assert res_put.status_code == 200
    b_put_data = res_put.json()
    assert b_put_data["name"] == "Caja Nombre Modificado"
    assert b_put_data["initial_items_count"] == 2  # Protegido por los productos reales
    assert b_put_data["total_cost"] == 600.0  # 500 + 100

    # 4. Proteger eliminación: con productos vinculados, DELETE rechaza (HTTP 400)
    res_del_fail = client.delete(
        f"/api/commerce/batches/{batch_id}",
        headers=superuser_token_headers,
    )
    assert res_del_fail.status_code == 400
    assert "No se puede eliminar la caja/lote" in res_del_fail.json()["detail"]
    assert "producto(s) asociado(s)" in res_del_fail.json()["detail"]

    # 5. Venta parcial: Vender 1 unidad a 500 Bs (Costo caja = 600 Bs -> CASI_TABLAS)
    sale_service.create(
        SaleCreate(
            customer_name="Cliente Parcial",
            channel="Marketplace",
            items=[SaleItemCreate(product_id=p.id, quantity=1, unit_price=500.0)],
        )
    )
    b_step1 = batch_service.get_by_id(batch_id)
    assert b_step1.financial_status == "CASI_TABLAS"

    # 6. Venta final: Vender 2da unidad a 300 Bs (Total 800 >= 600) -> RECUPERADO
    sale_service.create(
        SaleCreate(
            customer_name="Cliente Final",
            channel="Local",
            items=[SaleItemCreate(product_id=p.id, quantity=1, unit_price=300.0)],
        )
    )
    b_step2 = batch_service.get_by_id(batch_id)
    assert b_step2.financial_status == "RECUPERADO"

    # 7. Desvincular productos y ahora sí permitir eliminar la caja
    product_service.update(p.id, {"batch_id": None})
    res_del_ok = client.delete(
        f"/api/commerce/batches/{batch_id}",
        headers=superuser_token_headers,
    )
    assert res_del_ok.status_code == 200
    assert batch_service.get_by_id(batch_id) is None


def test_batch_requires_investment_round(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    rnd = make_round(session)

    # 1. Crear sin ronda -> 422 (campo obligatorio en BatchCreate)
    res_missing = client.post(
        "/api/commerce/batches/",
        headers=superuser_token_headers,
        json={"name": "Caja Sin Ronda", "purchase_price": 100.0},
    )
    assert res_missing.status_code == 422

    # 2. Crear con una ronda inexistente -> 400 controlado
    res_unknown = client.post(
        "/api/commerce/batches/",
        headers=superuser_token_headers,
        json={
            "name": "Caja Ronda Fantasma",
            "investment_round_id": str(uuid.uuid4()),
            "purchase_price": 100.0,
        },
    )
    assert res_unknown.status_code == 400
    assert "no existe" in res_unknown.json()["detail"]

    # 3. Crear con ronda válida
    res_ok = client.post(
        "/api/commerce/batches/",
        headers=superuser_token_headers,
        json={
            "name": "Caja Ronda Válida",
            "investment_round_id": str(rnd.id),
            "purchase_price": 100.0,
        },
    )
    assert res_ok.status_code == 200
    batch_id = res_ok.json()["id"]

    # 4. Intento de limpiar la ronda con null -> 400
    res_null = client.put(
        f"/api/commerce/batches/{batch_id}",
        headers=superuser_token_headers,
        json={"investment_round_id": None},
    )
    assert res_null.status_code == 400
    assert "ronda de inversión" in res_null.json()["detail"]

    # 5. Intento de asignar una ronda inexistente -> 400
    res_put_unknown = client.put(
        f"/api/commerce/batches/{batch_id}",
        headers=superuser_token_headers,
        json={"investment_round_id": str(uuid.uuid4())},
    )
    assert res_put_unknown.status_code == 400
    assert "no existe" in res_put_unknown.json()["detail"]

    # 6. La ronda original permanece intacta
    batch = BatchService(session).get_by_id(uuid.UUID(batch_id))
    assert batch is not None
    assert batch.investment_round_id == rnd.id


def test_product_custom_prices_and_automated_status(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
):
    """
    Verifica las reglas de negocio de commerce_product:
    1. Herencia automática de published_price y minimum_price desde ProductMaster.
    2. Override de published_price y minimum_price para ítems de lote
       (ej. cámara solar incompleta: 150 Bs en vez de 700 Bs,
       min 120 Bs en vez de 550 Bs).
    3. Automatización estricta de status y available_quantity:
       - initial=5, merma=2 -> available=3, status=AVAILABLE
       - merma=initial -> SCRAPPED
    4. Uso del precio custom en allocate_relative_costs.
    5. Venta exitosa a 140 Bs validada contra el mínimo del lote (120 Bs).
    """
    master_service = ProductMasterService(session)
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    # 1. Crear ficha maestra (Cámara Solar de 700 Bs con piso 550 Bs)
    master = master_service.create(
        ProductMaster(
            item_number=501,
            code="CAM-SOLAR-01",
            name="Cámara Solar WiFi 360",
            published_price=700.0,
            minimum_price=550.0,
            official_price=800.0,
            is_active=True,
        )
    )

    # Crear caja de importación
    batch = batch_service.create(
        Batch(
            code="BOX-CUSTOM-PRICE",
            name="Lote Amazon Cámaras",
            investment_round_id=make_round(session).id,
            purchase_price=1000.0,
            freight_cost=0.0,
        )
    )

    # 2. Producto 1: Sin override de precios -> Debe heredar 700.0 y 550.0
    p_standard = product_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=2,
            variant_name="Cámara Completa Nueva",
        )
    )
    assert p_standard.published_price == 700.0
    assert p_standard.minimum_price == 550.0
    assert p_standard.available_quantity == 2
    assert p_standard.status == "AVAILABLE"

    # 3. Producto 2: Cámara incompleta (sin panel solar) -> Override a 150.0 y 120.0
    p_incomplete = product_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=2,
            published_price=150.0,
            minimum_price=120.0,
            defect_detail="Sin panel solar",
            variant_name="Sin Panel Solar",
        )
    )
    assert p_incomplete.published_price == 150.0
    assert p_incomplete.minimum_price == 120.0
    assert p_incomplete.effective_published_price == 150.0
    assert p_incomplete.effective_minimum_price == 120.0

    # 4. Probar API REST GET /products/{id} retorna precios efectivos
    res_get = client.get(
        f"/api/commerce/products/{p_incomplete.id}",
        headers=superuser_token_headers,
    )
    assert res_get.status_code == 200
    p_data = res_get.json()
    assert p_data["published_price"] == 150.0
    assert p_data["minimum_price"] == 120.0

    # 5. Ejecutar distribución relativa de costos (allocate-relative-costs)
    # Total valor base: 2 * 700 (estándar) + 2 * 150 (incompleto) = 1400 + 300 = 1700
    # Costo caja: 1000
    # Costo estándar: round(700 * (1000/1700), 2) = round(411.764, 2) = 411.76
    # Costo incompleto: round(150 * (1000/1700), 2) = round(88.235, 2) = 88.24
    # Si hubiera usado 700 para la incompleta, su costo habría sido 250 Bs!
    batch_service.allocate_relative_costs(batch.id, basis="published_price")

    p_std_updated = product_service.get_by_id(p_standard.id)
    p_inc_updated = product_service.get_by_id(p_incomplete.id)
    assert p_std_updated is not None and p_inc_updated is not None
    assert p_std_updated.cost_price == 411.76
    assert p_inc_updated.cost_price == 88.24

    # 6. Venta a 140 Bs de la cámara incompleta:
    # Si se validara contra el maestro (550 Bs), fallaría.
    # Pero como tiene minimum_price=120 Bs en el lote, ¡la venta pasa exitosamente!
    sale = sale_service.create(
        SaleCreate(
            customer_name="Comprador Cámara Barata",
            channel="Marketplace",
            items=[
                SaleItemCreate(
                    product_id=p_incomplete.id,
                    quantity=1,
                    unit_price=140.0,
                )
            ],
        )
    )
    assert sale.total_collected == 140.0
    # Ganancia neta real: 140 - 88.24 = 51.76 Bs (¡No es pérdida!)
    assert sale.net_profit == 51.76

    # 7. Verificar actualización de existencias y status post-venta
    p_inc_after_sale = product_service.get_by_id(p_incomplete.id)
    assert p_inc_after_sale is not None
    assert p_inc_after_sale.sold_quantity == 1
    assert p_inc_after_sale.available_quantity == 1
    assert p_inc_after_sale.status == "AVAILABLE"

    # 8. Marcar la última unidad restante como merma
    product_service.update(p_incomplete.id, {"merma_quantity": 1})
    p_inc_scrapped = product_service.get_by_id(p_incomplete.id)
    assert p_inc_scrapped is not None
    assert p_inc_scrapped.available_quantity == 0
    # Queda en SOLD_OUT porque ya tuvo 1 venta
    assert p_inc_scrapped.status == "SOLD_OUT"

    # 9. Producto 3: Todo merma desde inicio -> SCRAPPED
    p_all_merma = product_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=3,
            merma_quantity=3,
            variant_name="Llegó Chatarra Rota",
        )
    )
    assert p_all_merma.available_quantity == 0
    assert p_all_merma.status == "SCRAPPED"


def test_product_real_images_service_and_api(
    client: TestClient, session: Session, superuser_token_headers: dict[str, str]
):
    from unittest.mock import patch

    master = make_master(session, 1055, "Panel Solar Portátil")
    batch_service = BatchService(session)
    batch = batch_service.create(
        Batch(
            code="LOTE-SOLAR-01",
            name="Lote Amazon Solar",
            investment_round_id=make_round(session).id,
            purchase_price=1000.0,
            freight_cost=0.0,
        )
    )
    p_service = ProductService(session)
    product = p_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=2,
            published_price=350.0,
            minimum_price=300.0,
        )
    )

    mock_resp_1 = {
        "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1055/real/foto_almacen_1.webp",
        "public_id": "uyuni/products/1055/real/foto_almacen_1",
        "format": "webp",
        "bytes": 45000,
        "width": 1280,
        "height": 720,
    }
    mock_resp_2 = {
        "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1055/real/foto_almacen_2.webp",
        "public_id": "uyuni/products/1055/real/foto_almacen_2",
        "format": "webp",
        "bytes": 55000,
        "width": 1280,
        "height": 720,
    }

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_upload,
        patch(
            "app.core.storage.asset_deletion.cloudinary_service.delete_image"
        ) as mock_delete,
    ):
        mock_upload.side_effect = [mock_resp_1, mock_resp_2]
        mock_delete.return_value = True

        # 1. Verificar lista vacía inicialmente en API
        res_empty = client.get(
            f"/api/commerce/products/{product.id}/images",
            headers=superuser_token_headers,
        )
        assert res_empty.status_code == 200
        assert res_empty.json() == []

        # 2. Subida vía API POST /api/commerce/products/{id}/images
        # Por defecto is_public=False
        files = [
            ("files", ("caja_abierta.jpg", b"fake-real-photo-1", "image/jpeg")),
        ]
        res_post = client.post(
            f"/api/commerce/products/{product.id}/images",
            files=files,
            data={"is_public": "false"},
            headers=superuser_token_headers,
        )
        assert res_post.status_code == 200
        data_post = res_post.json()
        assert len(data_post) == 1
        img1 = data_post[0]
        assert img1["image_type"] == "REAL"
        assert img1["is_public"] is False
        assert img1["product_id"] == str(product.id)
        assert img1["product_master_id"] == str(master.id)
        assert img1["url"] == mock_resp_1["url"]

        img1_id = img1["id"]

        # 3. GET /api/commerce/products/{id}/images
        res_list = client.get(
            f"/api/commerce/products/{product.id}/images",
            headers=superuser_token_headers,
        )
        assert res_list.status_code == 200
        assert len(res_list.json()) == 1

        # 4. PATCH /api/commerce/products/{id}/images/{image_id}
        # Modificar título y activar is_public=True
        res_patch = client.patch(
            f"/api/commerce/products/{product.id}/images/{img1_id}",
            json={"is_public": True, "title": "Foto real de unboxing"},
            headers=superuser_token_headers,
        )
        assert res_patch.status_code == 200
        data_patch = res_patch.json()
        assert data_patch["is_public"] is True
        assert data_patch["title"] == "Foto real de unboxing"

        # 5. Subida directa vía ProductService con is_public=True
        img2_list = p_service.add_images(
            product_id=product.id,
            files_data=[
                {
                    "content": b"fake-real-photo-2",
                    "filename": "unboxing2.png",
                    "content_type": "image/png",
                }
            ],
            is_public=True,
        )
        assert len(img2_list) == 1
        assert img2_list[0].is_public is True
        assert img2_list[0].image_type == "REAL"
        assert img2_list[0].product_id == product.id

        # 5.b Reordenar imágenes (drag & drop)
        res_reorder = client.put(
            f"/api/commerce/products/{product.id}/images/reorder",
            json=[
                {"id": str(img2_list[0].id), "sort_order": 1},
                {"id": str(img1_id), "sort_order": 2},
            ],
            headers=superuser_token_headers,
        )
        assert res_reorder.status_code == 200
        reordered_data = res_reorder.json()
        assert reordered_data[0]["id"] == str(img2_list[0].id)
        assert reordered_data[0]["sort_order"] == 1
        assert reordered_data[1]["id"] == str(img1_id)
        assert reordered_data[1]["sort_order"] == 2

        # 6. DELETE /api/commerce/products/{id}/images/{image_id}
        res_del = client.delete(
            f"/api/commerce/products/{product.id}/images/{img1_id}",
            headers=superuser_token_headers,
        )
        assert res_del.status_code == 200
        assert res_del.json()["message"] == "Fotografía eliminada correctamente"

        # 7. Eliminar la restante vía service
        assert p_service.delete_image(product.id, img2_list[0].id) is True
        assert len(p_service.get_images(product.id)) == 0

        # 8. Test Bulk Delete /api/commerce/products/{id}/images/bulk-delete
        mock_upload.side_effect = [mock_resp_1, mock_resp_2]
        img_bulk_1 = p_service.add_images(
            product_id=product.id,
            files_data=[
                {
                    "content": b"bulk1",
                    "filename": "b1.jpg",
                    "content_type": "image/jpeg",
                }
            ],
        )
        img_bulk_2 = p_service.add_images(
            product_id=product.id,
            files_data=[
                {
                    "content": b"bulk2",
                    "filename": "b2.jpg",
                    "content_type": "image/jpeg",
                }
            ],
        )
        res_bulk_p = client.post(
            f"/api/commerce/products/{product.id}/images/bulk-delete",
            json={"image_ids": [str(img_bulk_1[0].id), str(img_bulk_2[0].id)]},
            headers=superuser_token_headers,
        )
        assert res_bulk_p.status_code == 200
        assert res_bulk_p.json()["deleted_count"] == 2
        assert len(p_service.get_images(product.id)) == 0


def test_product_master_images_filter_warehouse_real(
    client: TestClient, session: Session, superuser_token_headers: dict[str, str]
):
    from unittest.mock import patch

    master = make_master(session, 1056, "Proyector Portátil HD")
    batch_service = BatchService(session)
    batch = batch_service.create(
        Batch(
            code="LOTE-PROY-01",
            name="Lote Proyectores",
            investment_round_id=make_round(session).id,
            purchase_price=500.0,
            freight_cost=0.0,
        )
    )
    p_service = ProductService(session)
    product = p_service.create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=5,
            published_price=350.0,
            minimum_price=300.0,
        )
    )

    mock_catalog = {
        "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1056/catalog/catalogo.webp",
        "public_id": "uyuni/products/1056/catalog/catalogo",
        "format": "webp",
        "bytes": 20480,
        "width": 800,
        "height": 800,
    }
    mock_real = {
        "url": "https://res.cloudinary.com/test/image/upload/v1/uyuni/products/1056/real/almacen_real.webp",
        "public_id": "uyuni/products/1056/real/almacen_real",
        "format": "webp",
        "bytes": 35000,
        "width": 1024,
        "height": 768,
    }

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_upload,
        patch(
            "app.core.storage.asset_deletion.cloudinary_service.delete_image"
        ) as mock_delete,
    ):
        mock_upload.side_effect = [mock_catalog, mock_real]
        mock_delete.return_value = True

        # 1. Subir fotografía de catálogo a la Ficha Maestra
        res_cat = client.post(
            f"/api/commerce/product-masters/{master.id}/images",
            files=[("files", ("catalogo.jpg", b"fake-catalog-bytes", "image/jpeg"))],
            data={"image_type": "CATALOG", "is_cover": "true"},
            headers=superuser_token_headers,
        )
        assert res_cat.status_code == 200
        assert len(res_cat.json()) == 1

        # 2. Subir fotografía real de almacén al producto físico específico
        res_real = client.post(
            f"/api/commerce/products/{product.id}/images",
            files=[("files", ("almacen.jpg", b"fake-real-bytes", "image/jpeg"))],
            data={"is_public": "false"},
            headers=superuser_token_headers,
        )
        assert res_real.status_code == 200
        assert len(res_real.json()) == 1
        assert res_real.json()[0]["image_type"] == "REAL"
        assert res_real.json()[0]["product_id"] == str(product.id)

        # 3. GET /api/commerce/product-masters/{master.id}/images
        # Por defecto debe excluir la foto real de almacén y devolver solo comercial
        res_m_imgs = client.get(
            f"/api/commerce/product-masters/{master.id}/images",
            headers=superuser_token_headers,
        )
        assert res_m_imgs.status_code == 200
        m_imgs = res_m_imgs.json()
        assert len(m_imgs) == 1
        assert m_imgs[0]["url"] == mock_catalog["url"]
        assert m_imgs[0]["image_type"] == "CATALOG"

        # 4. GET /api/commerce/product-masters/{master.id}/images?image_type=CATALOG
        res_cat_filter = client.get(
            f"/api/commerce/product-masters/{master.id}/images?image_type=CATALOG",
            headers=superuser_token_headers,
        )
        assert res_cat_filter.status_code == 200
        assert len(res_cat_filter.json()) == 1
        assert res_cat_filter.json()[0]["url"] == mock_catalog["url"]

        # 5. GET /api/commerce/product-masters/{master.id}/images?image_type=REAL
        # Si se consulta explícitamente con image_type=REAL, respeta el query param
        res_real_filter = client.get(
            f"/api/commerce/product-masters/{master.id}/images?image_type=REAL",
            headers=superuser_token_headers,
        )
        assert res_real_filter.status_code == 200
        assert len(res_real_filter.json()) == 1
        assert res_real_filter.json()[0]["url"] == mock_real["url"]

        # 6. GET /api/commerce/product-masters/{master.id} (detalle de ficha maestra)
        # La relación images y el images_count deben excluir fotos de almacén
        res_detail = client.get(
            f"/api/commerce/product-masters/{master.id}",
            headers=superuser_token_headers,
        )
        assert res_detail.status_code == 200
        detail_data = res_detail.json()
        assert detail_data["images_count"] == 1
        assert len(detail_data["images"]) == 1
        assert detail_data["images"][0]["url"] == mock_catalog["url"]

        # 7. GET /api/commerce/product-masters/ (listado)
        # images_count debe ser 1 (no 2)
        res_list = client.get(
            "/api/commerce/product-masters/?search=1056",
            headers=superuser_token_headers,
        )
        assert res_list.status_code == 200
        list_data = res_list.json()
        target = next(item for item in list_data if item["id"] == str(master.id))
        assert target["images_count"] == 1

        # 8. GET /api/commerce/products/{product.id}/images (producto físico)
        # Debe devolver su fotografía real de almacén
        res_p_imgs = client.get(
            f"/api/commerce/products/{product.id}/images",
            headers=superuser_token_headers,
        )
        assert res_p_imgs.status_code == 200
        assert len(res_p_imgs.json()) == 1
        assert res_p_imgs.json()[0]["url"] == mock_real["url"]


def test_product_search_by_item_number_with_hash(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    master_service = ProductMasterService(session)
    product_service = ProductService(session)

    m54 = master_service.create(
        ProductMaster(
            item_number=54,
            name="Proyector Inteligente Aurzen EAZZE D1",
            brand="Aurzen",
            model="EAZZE D1",
            official_price=1200.0,
            minimum_price=850.0,
            published_price=1000.0,
        )
    )
    p54 = product_service.create(
        Product(
            master_product_id=m54.id,
            initial_quantity=2,
        )
    )

    m99 = master_service.create(
        ProductMaster(
            item_number=99,
            name="Otro Producto Distinto",
            official_price=100.0,
            minimum_price=80.0,
        )
    )
    product_service.create(
        Product(
            master_product_id=m99.id,
            initial_quantity=1,
        )
    )

    # 1. Búsqueda directa en servicio con '#54'
    results_hash = product_service.get_all(search="#54")
    assert any(p.id == p54.id for p in results_hash)
    assert not any(p.master_product_id == m99.id for p in results_hash)

    # 2. Conteo en servicio con '#54'
    count_hash = product_service.count(search="#54")
    assert count_hash >= 1

    # 3. Búsqueda con 'NOV-54'
    results_nov = product_service.get_all(search="NOV-54")
    assert any(p.id == p54.id for p in results_nov)

    # 4. Búsqueda por marca 'Aurzen'
    results_brand = product_service.get_all(search="Aurzen")
    assert any(p.id == p54.id for p in results_brand)

    # 5. Endpoint API GET /api/commerce/products/?search=%2354
    res_api_list = client.get(
        "/api/commerce/products/?search=%2354",
        headers=superuser_token_headers,
    )
    assert res_api_list.status_code == 200
    items = res_api_list.json()
    assert any(i["id"] == str(p54.id) for i in items)
    assert not any(i["master_product_id"] == str(m99.id) for i in items)

    # 6. Endpoint API GET /api/commerce/products/count?search=%2354
    res_api_count = client.get(
        "/api/commerce/products/count?search=%2354",
        headers=superuser_token_headers,
    )
    assert res_api_count.status_code == 200
    assert res_api_count.json()["total"] >= 1


def test_sale_sequential_number_search_and_cash_handling(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    master_service = ProductMasterService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    m = master_service.create(
        ProductMaster(
            item_number=201,
            name="Smart TV Stick 4K",
            official_price=300.0,
            minimum_price=220.0,
        )
    )
    p = product_service.create(
        Product(
            master_product_id=m.id,
            cost_price=150.0,
            initial_quantity=5,
        )
    )

    # 1. Crear venta 1 con cobro en efectivo y vuelto
    # Precio 250 Bs, cliente entrega 300 Bs en efectivo -> vuelto = 50 Bs
    # Delivery tienda (STORE) 15 Bs -> net_profit = 250 - 150 - 15 = 85 Bs
    sale1 = sale_service.create(
        SaleCreate(
            customer_name="Carlos Vendedor",
            payment_method="CASH",
            payment_status="COLLECTED",
            delivery_modality="HOME_DELIVERY",
            delivery_cost=15.0,
            delivery_cost_paid_by="STORE",
            amount_tendered=300.0,
            total_collected=250.0,
            items=[
                SaleItemCreate(
                    product_id=p.id,
                    quantity=1,
                    unit_price=250.0,
                )
            ],
        )
    )

    assert sale1.id is not None
    assert isinstance(sale1.sale_number, int)
    assert sale1.sale_number >= 1
    assert sale1.amount_tendered == 300.0
    assert sale1.change_given == 50.0  # 300 - 250
    # Net profit: 250 - 150 (cost) - 15 (store delivery) = 85 Bs
    assert sale1.net_profit == 85.0

    # 2. Crear venta 2 vinculada a un canal y verificar secuencia incremental
    channel_service = SalesChannelService(session)
    ch = channel_service.create(
        SalesChannel(
            code="TIKTOK_LIVE",
            name="TikTok Live Oficial",
            is_active=True,
        )
    )

    sale2 = sale_service.create(
        SaleCreate(
            customer_name="María Cliente",
            channel_id=ch.id,
            payment_method="QR",
            payment_status="COLLECTED",
            total_collected=250.0,
            items=[
                SaleItemCreate(
                    product_id=p.id,
                    quantity=1,
                    unit_price=250.0,
                )
            ],
        )
    )
    assert sale2.sale_number == sale1.sale_number + 1
    assert sale2.amount_tendered == 250.0
    assert sale2.change_given == 0.0
    assert sale2.channel == "TikTok Live Oficial"
    assert sale2.channel_name == "TikTok Live Oficial"

    # 3. Búsqueda por '#<sale_number>'
    search_hash = f"#{sale1.sale_number}"
    results_hash = sale_service.get_all(search=search_hash)
    assert any(s.id == sale1.id for s in results_hash)
    assert not any(s.id == sale2.id for s in results_hash)

    # 4. Búsqueda por número directo '<sale_number>'
    results_num = sale_service.get_all(search=str(sale1.sale_number))
    assert any(s.id == sale1.id for s in results_num)

    # 5. Endpoint API GET /api/commerce/sales/?search=%23...
    res_api = client.get(
        f"/api/commerce/sales/?search=%23{sale1.sale_number}",
        headers=superuser_token_headers,
    )
    assert res_api.status_code == 200
    sales_data = res_api.json()
    assert any(s["id"] == str(sale1.id) for s in sales_data)
    target = next(s for s in sales_data if s["id"] == str(sale1.id))
    assert target["sale_number"] == sale1.sale_number
    assert target["amount_tendered"] == 300.0
    assert target["change_given"] == 50.0

    # 6. Verificar orden por defecto: sale_number desc (última venta primero)
    res_default = client.get(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
    )
    assert res_default.status_code == 200
    ordered_sales = res_default.json()
    idx_sale1 = next(i for i, s in enumerate(ordered_sales) if s["id"] == str(sale1.id))
    idx_sale2 = next(i for i, s in enumerate(ordered_sales) if s["id"] == str(sale2.id))
    assert idx_sale2 < idx_sale1

    # 7. Verificar GET /api/commerce/sales/{id} incluye item_number y code
    res_detail = client.get(
        f"/api/commerce/sales/{sale1.id}",
        headers=superuser_token_headers,
    )
    assert res_detail.status_code == 200
    detail_data = res_detail.json()
    assert len(detail_data["items"]) == 1
    assert detail_data["items"][0]["item_number"] == m.item_number
    assert detail_data["items"][0]["code"] == m.code


def test_commerce_delivery_statuses_provider_binary_options(session: Session) -> None:
    """Verifica que el catálogo de entrega solo exponga 'DELIVERED' y 'PENDING'."""
    from app.modules.commerce.catalogs.providers import CommerceDeliveryStatusesProvider

    provider = CommerceDeliveryStatusesProvider()
    items = provider.get_items(session)

    assert len(items) == 2
    item_map = {it.value: it.label for it in items}
    assert "DELIVERED" in item_map
    assert item_map["DELIVERED"] == "Entregado"
    assert "PENDING" in item_map
    assert item_map["PENDING"] == "Pendiente de Entrega"
    assert "SHIPPED" not in item_map


def test_sales_available_products_endpoint(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica que el catálogo de venta filtre stock y exponga el tri-precio."""
    from app.modules.commerce.batches.models import Batch
    from app.modules.commerce.batches.service import BatchService

    batch = BatchService(session).create(
        Batch(
            name="Caja POS",
            code="POS-01",
            investment_round_id=make_round(session).id,
            initial_items_count=10,
        )
    )
    product_service = ProductService(session)

    # 1. Producto disponible con stock (item_number 77)
    m1 = make_master(
        session,
        77,
        "Regleta Multitoma Smart",
        official_price=120.0,
        published_price=80.0,
        minimum_price=60.0,
    )
    p1 = product_service.create(
        Product(
            master_product_id=m1.id,
            batch_id=batch.id,
            initial_quantity=5,
            available_quantity=5,
            status="AVAILABLE",
        )
    )

    # 2. Producto agotado (stock 0, SOLD_OUT)
    m2 = make_master(
        session,
        78,
        "Cable HDMI 4K Agotado",
        official_price=50.0,
        published_price=35.0,
        minimum_price=25.0,
    )
    product_service.create(
        Product(
            master_product_id=m2.id,
            batch_id=batch.id,
            initial_quantity=2,
            sold_quantity=2,
        )
    )

    # 3. Consultar endpoint
    res = client.get(
        "/api/commerce/sales/available-products",
        headers=superuser_token_headers,
    )
    assert res.status_code == 200
    items = res.json()
    assert any(it["id"] == str(p1.id) for it in items)
    assert not any(it["item_number"] == 78 for it in items)

    # 4. Verificar datos del producto disponible y el tri-precio comercial
    target = next(it for it in items if it["id"] == str(p1.id))
    assert target["name"] == "Regleta Multitoma Smart"
    assert target["item_number"] == 77
    assert target["display_name"] == "#77 · Regleta Multitoma Smart"
    assert target["published_price"] == 80.0
    assert target["minimum_price"] == 60.0
    assert target["official_price"] == 120.0
    assert target["discount_margin"] == 20.0
    assert target["available_quantity"] == 5

    # 5. Búsqueda por #77
    res_search = client.get(
        "/api/commerce/sales/available-products?search=%2377",
        headers=superuser_token_headers,
    )
    assert res_search.status_code == 200
    found = res_search.json()
    assert len(found) >= 1
    assert any(it["id"] == str(p1.id) for it in found)


def test_sale_rejects_invalid_catalog_enum_values(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica que POST y PUT rechacen valores inválidos como payment_method='QR2'."""
    m = make_master(session, 199, "Producto Enum Check", official_price=100.0)
    p = ProductService(session).create(
        Product(master_product_id=m.id, initial_quantity=5)
    )

    # 1. POST con payment_method inválido ('QR2') debe devolver 422
    res_bad_post = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Test Postman",
            "payment_method": "QR2",
            "items": [{"product_id": str(p.id), "quantity": 1, "unit_price": 100.0}],
        },
    )
    assert res_bad_post.status_code == 422

    # 2. Crear venta válida primero
    res_ok = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Test Válido",
            "payment_method": "QR",
            "payment_status": "COLLECTED",
            "delivery_modality": "FREE_MEETING_POINT",
            "delivery_cost_paid_by": "FREE",
            "delivery_status": "DELIVERED",
            "items": [{"product_id": str(p.id), "quantity": 1, "unit_price": 100.0}],
        },
    )
    assert res_ok.status_code == 200
    sale_id = res_ok.json()["id"]

    # 3. PUT con valores inválidos en cada campo del catálogo debe devolver 422
    invalid_updates = [
        {"payment_method": "QR2"},
        {"payment_status": "PAGADO_NO_VALIDO"},
        {"delivery_modality": "TELEPORT"},
        {"delivery_cost_paid_by": "NADIE"},
        {"delivery_status": "SHIPPED"},
    ]
    for bad_payload in invalid_updates:
        res_bad_put = client.put(
            f"/api/commerce/sales/{sale_id}",
            headers=superuser_token_headers,
            json=bad_payload,
        )
        assert res_bad_put.status_code == 422

    # 4. PUT con valor válido ('CASH') debe funcionar
    res_ok_put = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={"payment_method": "CASH"},
    )
    assert res_ok_put.status_code == 200
    assert res_ok_put.json()["payment_method"] == "CASH"


def test_sale_recalculates_change_given_authoritatively_on_create_and_update(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica recálculo autoritativo de change_given y net_profit en POST/PUT."""
    m = make_master(session, 200, "Producto POS Audit", official_price=490.0)
    p = ProductService(session).create(
        Product(master_product_id=m.id, initial_quantity=5, cost_price=300.0)
    )

    # 1. POST con change_given manipulado (1 Bs) -> backend debe calcular 500 - 490 = 10
    res_post = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente POST",
            "payment_method": "CASH",
            "amount_tendered": 500,
            "change_given": 1,
            "items": [{"product_id": str(p.id), "quantity": 1, "unit_price": 490.0}],
        },
    )
    assert res_post.status_code == 200
    post_data = res_post.json()
    assert post_data["total_collected"] == 490.0
    assert post_data["amount_tendered"] == 500.0
    assert post_data["change_given"] == 10.0
    sale_id = post_data["id"]

    # 2. PUT con total_collected inflado (1490), amount_tendered=600, change_given=10
    # Backend debe ignorar total_collected=1490, mantener 490 y recalcular vuelto=110
    res_put_cash = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={
            "payment_method": "CASH",
            "amount_tendered": 600,
            "change_given": 10,
            "total_collected": 1490,
        },
    )
    assert res_put_cash.status_code == 200
    put_cash = res_put_cash.json()
    assert put_cash["total_collected"] == 490.0
    assert put_cash["amount_tendered"] == 600.0
    assert put_cash["change_given"] == 110.0

    # 3. PUT cambiando a QR -> amount_tendered vuelve a 490 y change_given=0
    res_put_qr = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={"payment_method": "QR"},
    )
    assert res_put_qr.status_code == 200
    put_qr = res_put_qr.json()
    assert put_qr["amount_tendered"] == 490.0
    assert put_qr["change_given"] == 0.0

    # 4. PUT agregando flete asumido por tienda (15 Bs) -> net_profit se recalcula
    res_put_delivery = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={"delivery_cost": 15, "delivery_cost_paid_by": "STORE"},
    )
    assert res_put_delivery.status_code == 200
    put_del = res_put_delivery.json()
    assert put_del["net_profit"] == 175.0  # 490 - 300 - 15


def test_commerce_search_handles_unicode_digits_and_large_barcodes(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Evita ValueError con dígitos Unicode ('³', '²') y overflows int32."""
    endpoints = [
        "/api/commerce/product-masters/",
        "/api/commerce/product-masters/count",
        "/api/commerce/products/",
        "/api/commerce/products/count",
        "/api/commerce/sales/",
        "/api/commerce/sales/count",
        "/api/commerce/sales/available-products",
    ]
    for query in ("³", "#³", "²", "7791234567890"):
        for ep in endpoints:
            res = client.get(
                ep,
                params={"search": query},
                headers=superuser_token_headers,
            )
            assert res.status_code == 200, f"Fallo en {ep} con search={query!r}"


def test_sale_update_items_reconciles_stock_and_delete_restores_stock(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Opción A: PUT con items reconcilia stock/totales y DELETE restaura stock."""
    m_a = make_master(
        session, 210, "Item Swap A", official_price=250.0, minimum_price=150.0
    )
    m_b = make_master(
        session, 211, "Item Swap B", official_price=120.0, minimum_price=80.0
    )
    prod_svc = ProductService(session)
    p_a = prod_svc.create(
        Product(master_product_id=m_a.id, initial_quantity=2, cost_price=100.0)
    )
    p_b = prod_svc.create(
        Product(master_product_id=m_b.id, initial_quantity=3, cost_price=50.0)
    )

    # 1. Crear venta con 2x Producto A -> A queda SOLD_OUT (stock 0)
    res_create = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Edición Ítems",
            "payment_method": "QR",
            "items": [{"product_id": str(p_a.id), "quantity": 2, "unit_price": 200.0}],
        },
    )
    assert res_create.status_code == 200
    sale_id = res_create.json()["id"]

    session.refresh(p_a)
    assert p_a.available_quantity == 0
    assert p_a.status == "SOLD_OUT"

    # 2. PUT con items=[] debe fallar 400 sin tocar stock
    res_empty = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={"items": []},
    )
    assert res_empty.status_code == 400

    # 3. PUT excediendo stock en B (pide 10) debe hacer rollback y dejar A en SOLD_OUT
    res_excess = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={
            "items": [
                {"product_id": str(p_a.id), "quantity": 1, "unit_price": 200.0},
                {"product_id": str(p_b.id), "quantity": 10, "unit_price": 100.0},
            ]
        },
    )
    assert res_excess.status_code == 400
    session.expire_all()
    p_a_after_fail = prod_svc.get_by_id(p_a.id)
    assert p_a_after_fail is not None
    assert p_a_after_fail.available_quantity == 0
    assert p_a_after_fail.status == "SOLD_OUT"

    # 4. PUT válido: baja A a 1 unidad y agrega 2x B, pagado en efectivo con 500 Bs
    res_put = client.put(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
        json={
            "payment_method": "CASH",
            "amount_tendered": 500.0,
            "items": [
                {"product_id": str(p_a.id), "quantity": 1, "unit_price": 220.0},
                {"product_id": str(p_b.id), "quantity": 2, "unit_price": 100.0},
            ],
        },
    )
    assert res_put.status_code == 200
    updated = res_put.json()
    assert updated["total_collected"] == 420.0  # 220 + 200
    assert updated["total_cost"] == 200.0  # 100 + 2*50
    assert updated["net_profit"] == 220.0
    assert updated["amount_tendered"] == 500.0
    assert updated["change_given"] == 80.0
    assert len(updated["items"]) == 2

    session.expire_all()
    p_a_ok = prod_svc.get_by_id(p_a.id)
    p_b_ok = prod_svc.get_by_id(p_b.id)
    assert p_a_ok is not None and p_b_ok is not None
    assert p_a_ok.available_quantity == 1
    assert p_a_ok.sold_quantity == 1
    assert p_a_ok.status == "AVAILABLE"
    assert p_b_ok.available_quantity == 1
    assert p_b_ok.sold_quantity == 2

    # 5. DELETE debe eliminar ítems y devolver todo el stock al almacén
    res_del = client.delete(
        f"/api/commerce/sales/{sale_id}",
        headers=superuser_token_headers,
    )
    assert res_del.status_code == 200

    session.expire_all()
    p_a_del = prod_svc.get_by_id(p_a.id)
    p_b_del = prod_svc.get_by_id(p_b.id)
    assert p_a_del is not None and p_b_del is not None
    assert p_a_del.available_quantity == 2
    assert p_a_del.sold_quantity == 0
    assert p_a_del.status == "AVAILABLE"
    assert p_b_del.available_quantity == 3
    assert p_b_del.sold_quantity == 0
    assert p_b_del.status == "AVAILABLE"


def test_batch_metrics_payment_statuses_and_projections(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica métricas por lote, payment_status y sync al cobrar pendientes."""
    from datetime import timedelta

    from app.util.datetime import get_current_time

    round_svc = InvestmentRoundService(session)
    batch_svc = BatchService(session)
    product_svc = ProductService(session)

    ronda = round_svc.create(InvestmentRound(code="RND-MET-01", name="Ronda Métricas"))
    purchase_dt = get_current_time().date() - timedelta(days=10)
    batch = batch_svc.create(
        Batch(
            code="CAJA-MET-01",
            name="Caja Métricas",
            investment_round_id=ronda.id,
            purchase_date=purchase_dt,
            purchase_price=900.0,
            freight_cost=100.0,
        )
    )

    m1 = make_master(
        session, 951, "Producto Métrica A", published_price=250.0, minimum_price=200.0
    )
    m2 = make_master(
        session, 952, "Producto Métrica B", published_price=200.0, minimum_price=150.0
    )
    p1 = product_svc.create(
        Product(
            master_product_id=m1.id,
            batch_id=batch.id,
            initial_quantity=5,
            merma_quantity=1,
        )
    )
    p2 = product_svc.create(
        Product(
            master_product_id=m2.id,
            batch_id=batch.id,
            initial_quantity=5,
            merma_quantity=0,
        )
    )

    # Venta 1: COLLECTED (2 x 300 = 600 Bs)
    res_s1 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Cobrado",
            "payment_status": "COLLECTED",
            "items": [{"product_id": str(p1.id), "quantity": 2, "unit_price": 300.0}],
        },
    )
    assert res_s1.status_code == 200

    # Venta 2: PENDING (1 x 200 = 200 Bs por cobrar)
    res_s2 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Pendiente",
            "payment_status": "PENDING",
            "items": [{"product_id": str(p2.id), "quantity": 1, "unit_price": 200.0}],
        },
    )
    assert res_s2.status_code == 200
    sale_pending_id = res_s2.json()["id"]

    # Venta 3: COURTESY (1 unidad regalada a 0 Bs)
    res_s3 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Cortesía",
            "payment_method": "COURTESY",
            "payment_status": "COURTESY",
            "allow_below_minimum": True,
            "items": [{"product_id": str(p2.id), "quantity": 1, "unit_price": 0.0}],
        },
    )
    assert res_s3.status_code == 200

    # Venta 4: REFUNDED (excluida de cobrado y pendiente)
    res_s4 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Reembolsado",
            "payment_status": "REFUNDED",
            "items": [{"product_id": str(p1.id), "quantity": 1, "unit_price": 250.0}],
        },
    )
    assert res_s4.status_code == 200

    res_metrics = client.get(
        f"/api/commerce/batches/{batch.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_metrics.status_code == 200
    m = res_metrics.json()

    # 1000 / 9 vendibles = 111.11 Bs
    assert m["round_code"] == "RND-MET-01"
    assert m["days_in_inventory"] == 10
    assert m["total_cost"] == 1000.0
    assert m["unit_cost"] == 111.11
    assert m["collected_amount"] == 600.0
    assert m["pending_amount"] == 200.0
    assert m["committed_sales_amount"] == 800.0
    assert m["cash_balance"] == -400.0
    assert m["committed_balance"] == -200.0
    assert m["courtesy_items"] == 1
    assert m["courtesy_cost"] == 111.11
    assert m["financial_status"] == "EN_RECUPERACION"
    assert m["recovery_progress_percent"] == 60.0
    assert m["remaining_to_breakeven"] == 400.0
    assert m["realized_cogs"] == 222.22
    assert m["realized_gross_profit"] == 377.78
    assert m["realized_gross_margin_percent"] == 62.96

    # Stock disponible: p1=1 (4-2-1), p2=3 (5-1-1) -> 4 unidades
    assert m["available_items"] == 4
    assert m["remaining_stock_min_value"] == 650.0  # 1*200 + 3*150
    assert m["remaining_stock_published_value"] == 850.0  # 1*250 + 3*200
    assert m["projected_total_min_revenue"] == 1450.0  # 800 + 650
    assert m["projected_total_published_revenue"] == 1650.0  # 800 + 850
    assert m["projected_min_net_profit"] == 450.0
    assert m["projected_published_net_profit"] == 650.0
    assert m["projected_min_roi_percent"] == 45.0
    assert m["projected_published_roi_percent"] == 65.0

    # La ronda tampoco debe contar PENDING como recuperado (600 / 1000 = IN_RECOVERY)
    session.expire_all()
    round_before = round_svc.get_by_id(ronda.id)
    assert round_before is not None
    assert round_before.status == "IN_RECOVERY"

    # Al cobrar la venta pendiente vía PUT -> pasa a CASI_TABLAS (800/1000 = 80%)
    res_pay = client.put(
        f"/api/commerce/sales/{sale_pending_id}",
        headers=superuser_token_headers,
        json={"payment_status": "COLLECTED"},
    )
    assert res_pay.status_code == 200

    res_metrics_after = client.get(
        f"/api/commerce/batches/{batch.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_metrics_after.status_code == 200
    m_after = res_metrics_after.json()
    assert m_after["collected_amount"] == 800.0
    assert m_after["pending_amount"] == 0.0
    assert m_after["cash_balance"] == -200.0
    assert m_after["financial_status"] == "CASI_TABLAS"
    assert m_after["recovery_progress_percent"] == 80.0

    session.expire_all()
    batch_after = batch_svc.get_by_id(batch.id)
    round_after = round_svc.get_by_id(ronda.id)
    assert batch_after is not None and batch_after.financial_status == "CASI_TABLAS"
    assert round_after is not None and round_after.status == "NEAR_BREAKEVEN"

    # Batch inexistente -> 404
    res_404 = client.get(
        f"/api/commerce/batches/{uuid.uuid4()}/metrics",
        headers=superuser_token_headers,
    )
    assert res_404.status_code == 404


def test_batch_portfolio_metrics_report_and_filters(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica el reporte consolidado de portafolio y sus filtros."""
    round_svc = InvestmentRoundService(session)
    batch_svc = BatchService(session)
    product_svc = ProductService(session)

    r1 = round_svc.create(InvestmentRound(code="RND-PORT-1", name="Ronda Port 1"))
    r2 = round_svc.create(InvestmentRound(code="RND-PORT-2", name="Ronda Port 2"))

    b1 = batch_svc.create(
        Batch(
            code="PORT-B1",
            name="Lote Portafolio 1",
            investment_round_id=r1.id,
            purchase_price=500.0,
            freight_cost=0.0,
        )
    )
    b2 = batch_svc.create(
        Batch(
            code="PORT-B2",
            name="Lote Portafolio 2",
            investment_round_id=r2.id,
            purchase_price=400.0,
            freight_cost=0.0,
        )
    )

    m1 = make_master(
        session, 953, "Port Item 1", published_price=300.0, minimum_price=250.0
    )
    p1 = product_svc.create(
        Product(master_product_id=m1.id, batch_id=b1.id, initial_quantity=2)
    )
    p2 = product_svc.create(
        Product(master_product_id=m1.id, batch_id=b2.id, initial_quantity=2)
    )

    # Vender 2 de p1 a 300 c/u = 600 Bs (b1 queda RECUPERADO)
    res_sale1 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Port 1",
            "payment_status": "COLLECTED",
            "items": [{"product_id": str(p1.id), "quantity": 2, "unit_price": 300.0}],
        },
    )
    assert res_sale1.status_code == 200

    # Vender 1 de p2 pendiente a 250 Bs (b2 sigue EN_RECUPERACION, 1 en stock)
    res_sale2 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Port 2",
            "payment_status": "PENDING",
            "items": [{"product_id": str(p2.id), "quantity": 1, "unit_price": 250.0}],
        },
    )
    assert res_sale2.status_code == 200

    # Filtrar por ronda r1
    res_r1 = client.get(
        "/api/commerce/batches/portfolio-metrics",
        params={"investment_round_id": str(r1.id)},
        headers=superuser_token_headers,
    )
    assert res_r1.status_code == 200
    data_r1 = res_r1.json()
    assert data_r1["summary"]["total_batches"] == 1
    assert data_r1["summary"]["recovered_batches"] == 1
    assert data_r1["summary"]["collected_amount"] == 600.0
    assert data_r1["summary"]["cash_balance"] == 100.0
    assert len(data_r1["items"]) == 1
    assert data_r1["items"][0]["code"] == "PORT-B1"

    # Filtrar por ronda r2
    res_r2 = client.get(
        "/api/commerce/batches/portfolio-metrics",
        params={"investment_round_id": str(r2.id)},
        headers=superuser_token_headers,
    )
    assert res_r2.status_code == 200
    data_r2 = res_r2.json()
    assert data_r2["summary"]["total_batches"] == 1
    assert data_r2["summary"]["in_recovery_batches"] == 1
    assert data_r2["summary"]["pending_amount"] == 250.0
    assert data_r2["summary"]["remaining_stock_min_value"] == 250.0
    assert data_r2["summary"]["remaining_stock_published_value"] == 300.0

    # Reporte global sin filtros incluye ambos lotes
    res_all = client.get(
        "/api/commerce/batches/portfolio-metrics",
        headers=superuser_token_headers,
    )
    assert res_all.status_code == 200
    data_all = res_all.json()
    codes = {it["code"] for it in data_all["items"]}
    assert {"PORT-B1", "PORT-B2"}.issubset(codes)
    assert data_all["summary"]["total_batches"] >= 2


def test_batches_list_and_count_filters(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica filtros investment_round_id, status y financial_status."""
    round_svc = InvestmentRoundService(session)
    batch_svc = BatchService(session)
    product_svc = ProductService(session)

    r1 = round_svc.create(InvestmentRound(code="RND-FLT-1", name="Ronda Filtro 1"))
    r2 = round_svc.create(InvestmentRound(code="RND-FLT-2", name="Ronda Filtro 2"))

    b1 = batch_svc.create(
        Batch(
            code="FLT-B1",
            name="Lote Filtro 1",
            investment_round_id=r1.id,
            purchase_price=300.0,
            status="active",
        )
    )
    batch_svc.create(
        Batch(
            code="FLT-B2",
            name="Lote Filtro 2",
            investment_round_id=r2.id,
            purchase_price=400.0,
            status="archived",
        )
    )

    m1 = make_master(
        session, 954, "Filtro Item", published_price=350.0, minimum_price=300.0
    )
    p1 = product_svc.create(
        Product(master_product_id=m1.id, batch_id=b1.id, initial_quantity=1)
    )
    res_sale = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Cliente Filtro",
            "payment_status": "COLLECTED",
            "items": [{"product_id": str(p1.id), "quantity": 1, "unit_price": 350.0}],
        },
    )
    assert res_sale.status_code == 200  # b1 queda RECUPERADO

    # 1. Filtrar por investment_round_id
    res_list_r1 = client.get(
        "/api/commerce/batches/",
        params={"investment_round_id": str(r1.id)},
        headers=superuser_token_headers,
    )
    res_count_r1 = client.get(
        "/api/commerce/batches/count",
        params={"investment_round_id": str(r1.id)},
        headers=superuser_token_headers,
    )
    assert res_list_r1.status_code == 200
    assert res_count_r1.status_code == 200
    assert [b["code"] for b in res_list_r1.json()] == ["FLT-B1"]
    assert res_count_r1.json()["total"] == 1

    # 2. Filtrar por status=archived + investment_round_id=r2
    res_list_r2 = client.get(
        "/api/commerce/batches/",
        params={"investment_round_id": str(r2.id), "status": "archived"},
        headers=superuser_token_headers,
    )
    res_count_r2 = client.get(
        "/api/commerce/batches/count",
        params={"investment_round_id": str(r2.id), "status": "archived"},
        headers=superuser_token_headers,
    )
    assert res_list_r2.status_code == 200
    assert res_count_r2.status_code == 200
    assert [b["code"] for b in res_list_r2.json()] == ["FLT-B2"]
    assert res_count_r2.json()["total"] == 1

    # 3. Filtrar por financial_status=RECUPERADO + investment_round_id=r1
    res_fin = client.get(
        "/api/commerce/batches/",
        params={
            "investment_round_id": str(r1.id),
            "financial_status": "RECUPERADO",
        },
        headers=superuser_token_headers,
    )
    res_fin_count = client.get(
        "/api/commerce/batches/count",
        params={
            "investment_round_id": str(r1.id),
            "financial_status": "RECUPERADO",
        },
        headers=superuser_token_headers,
    )
    assert res_fin.status_code == 200
    assert res_fin_count.status_code == 200
    assert [b["code"] for b in res_fin.json()] == ["FLT-B1"]
    assert res_fin_count.json()["total"] == 1

    # 4. Combinación sin resultados (r1 + financial_status=EN_RECUPERACION)
    res_empty = client.get(
        "/api/commerce/batches/",
        params={
            "investment_round_id": str(r1.id),
            "financial_status": "EN_RECUPERACION",
        },
        headers=superuser_token_headers,
    )
    res_empty_count = client.get(
        "/api/commerce/batches/count",
        params={
            "investment_round_id": str(r1.id),
            "financial_status": "EN_RECUPERACION",
        },
        headers=superuser_token_headers,
    )
    assert res_empty.status_code == 200
    assert res_empty_count.status_code == 200
    assert res_empty.json() == []
    assert res_empty_count.json()["total"] == 0


def test_unified_filters_ranges_multiselect_booleans(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Verifica rangos de fechas/precios, multiselección, booleanos e is_null."""
    from datetime import date, datetime

    round_svc = InvestmentRoundService(session)
    batch_svc = BatchService(session)
    product_svc = ProductService(session)
    cat_svc = CategoryService(session)

    cat_a = cat_svc.create(Category(code="FLT-CAT-A", name="Cat Filtro A"))
    cat_b = cat_svc.create(Category(code="FLT-CAT-B", name="Cat Filtro B"))

    r1 = round_svc.create(
        InvestmentRound(
            code="RND-U-1",
            name="Ronda Unif 1",
            disbursement_date=date(2026, 10, 1),
            capital_invested=100.0,
            status="ACTIVE",
        )
    )
    round_svc.create(
        InvestmentRound(
            code="RND-U-2",
            name="Ronda Unif 2",
            disbursement_date=date(2026, 11, 20),
            capital_invested=5000.0,
            status="RECOVERED",
        )
    )

    b1 = batch_svc.create(
        Batch(
            code="UNI-B1",
            name="Lote Uni 1",
            investment_round_id=r1.id,
            purchase_date=date(2026, 10, 5),
            purchase_price=300.0,
            status="active",
        )
    )
    b2 = batch_svc.create(
        Batch(
            code="UNI-B2",
            name="Lote Uni 2",
            investment_round_id=make_round(session).id,
            purchase_date=date(2026, 11, 10),
            purchase_price=1200.0,
            status="archived",
        )
    )
    m_a = ProductMasterService(session).create(
        ProductMaster(
            item_number=960,
            name="Master Barato",
            category_id=cat_a.id,
            published_price=120.0,
            minimum_price=100.0,
            is_active=False,
        )
    )
    m_b = ProductMasterService(session).create(
        ProductMaster(
            item_number=961,
            name="Master Caro",
            category_id=cat_b.id,
            published_price=450.0,
            minimum_price=400.0,
            is_active=True,
        )
    )

    p1 = product_svc.create(
        Product(
            master_product_id=m_a.id,
            batch_id=b1.id,
            initial_quantity=3,
            is_reviewed=False,
        )
    )
    p2 = product_svc.create(
        Product(
            master_product_id=m_b.id,
            batch_id=b2.id,
            published_price=280.0,  # Override dentro de [150, 350]
            initial_quantity=2,
            is_reviewed=True,
        )
    )

    # Ventas con fechas exactas incluyendo tarde en la noche (23:30)
    res_s1 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Venta Noche",
            "sale_date": datetime(2026, 11, 15, 23, 30, 0).isoformat(),
            "payment_status": "COLLECTED",
            "items": [{"product_id": str(p1.id), "quantity": 1, "unit_price": 120.0}],
        },
    )
    res_s2 = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Venta Posterior",
            "sale_date": datetime(2026, 11, 20, 10, 0, 0).isoformat(),
            "payment_status": "PENDING",
            "items": [{"product_id": str(p2.id), "quantity": 1, "unit_price": 420.0}],
        },
    )
    assert res_s1.status_code == 200
    assert res_s2.status_code == 200

    # 1. Batches: rango de fechas, rango numérico, multiselección CSV y without_round
    res_b_range = client.get(
        "/api/commerce/batches/",
        params={
            "purchase_date_from": "2026-10-01",
            "purchase_date_to": "2026-10-31",
            "min_total_cost": "200",
            "max_total_cost": "500",
            "statuses": "active,archived",
        },
        headers=superuser_token_headers,
    )
    assert res_b_range.status_code == 200
    assert [b["code"] for b in res_b_range.json()] == ["UNI-B1"]

    res_b_null = client.get(
        "/api/commerce/batches/",
        params={"without_round": "true", "investment_round_ids": ""},
        headers=superuser_token_headers,
    )
    assert res_b_null.status_code == 200
    # Invariante: toda caja pertenece a una ronda, así que el filtro no devuelve filas.
    assert res_b_null.json() == []

    # 2. Sales: sale_date_to debe incluir las 23:30 del mismo día, más rango de total
    res_s_range = client.get(
        "/api/commerce/sales/",
        params={
            "sale_date_from": "2026-11-15",
            "sale_date_to": "2026-11-15",
            "min_total": "100",
            "max_total": "150",
        },
        headers=superuser_token_headers,
    )
    assert res_s_range.status_code == 200
    assert [s["customer_name"] for s in res_s_range.json()] == ["Venta Noche"]

    res_s_multi = client.get(
        "/api/commerce/sales/count",
        params=[
            ("sale_date_from", "2026-11-15"),
            ("sale_date_to", "2026-11-20"),
            ("payment_statuses", "COLLECTED"),
            ("payment_statuses", "PENDING"),
            ("min_total", "100"),
            ("max_total", "450"),
        ],
        headers=superuser_token_headers,
    )
    assert res_s_multi.status_code == 200
    assert res_s_multi.json()["total"] == 2

    # 3. Products: rango de precio efectivo, booleano False, category_id, batch_ids
    res_p_price = client.get(
        "/api/commerce/products/",
        params={
            "min_price": "200",
            "max_price": "350",
            "batch_ids": f"{b1.id},{b2.id}",
        },
        headers=superuser_token_headers,
    )
    assert res_p_price.status_code == 200
    assert [p["id"] for p in res_p_price.json()] == [str(p2.id)]

    res_p_bool_cat = client.get(
        "/api/commerce/products/",
        params={"is_reviewed": "false", "category_id": str(cat_a.id)},
        headers=superuser_token_headers,
    )
    assert res_p_bool_cat.status_code == 200
    assert [p["id"] for p in res_p_bool_cat.json()] == [str(p1.id)]

    # 4. ProductMasters: is_active=false y rango de precio
    res_pm = client.get(
        "/api/commerce/product-masters/",
        params={
            "is_active": "false",
            "min_price": "100",
            "max_price": "150",
            "category_ids": str(cat_a.id),
        },
        headers=superuser_token_headers,
    )
    assert res_pm.status_code == 200
    assert [m["item_number"] for m in res_pm.json()] == [960]

    # 5. Rounds: rango de fechas de desembolso y capital
    res_rnd = client.get(
        "/api/commerce/rounds/",
        params={
            "disbursement_date_from": "2026-11-01",
            "disbursement_date_to": "2026-11-30",
            "min_capital": "4000",
            "statuses": "ACTIVE,RECOVERED",
        },
        headers=superuser_token_headers,
    )
    assert res_rnd.status_code == 200
    assert [r["code"] for r in res_rnd.json()] == ["RND-U-2"]

    # 6. Sales: filtrar por ?channel=<UUID> o ?channel_id=<UUID>
    ch_svc = SalesChannelService(session)
    ch = ch_svc.create(SalesChannel(code="CH-FLT-1", name="Canal UUID Test"))
    res_s_ch = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "Venta Canal UUID",
            "channel_id": str(ch.id),
            "channel": "CANAL_LEGACY",
            "payment_status": "COLLECTED",
            "items": [{"product_id": str(p1.id), "quantity": 1, "unit_price": 120.0}],
        },
    )
    assert res_s_ch.status_code == 200

    res_by_ch_uuid = client.get(
        "/api/commerce/sales/",
        params={"channel": str(ch.id)},
        headers=superuser_token_headers,
    )
    res_cnt_ch_uuid = client.get(
        "/api/commerce/sales/count",
        params={"channel": str(ch.id)},
        headers=superuser_token_headers,
    )
    assert res_by_ch_uuid.status_code == 200
    assert res_cnt_ch_uuid.status_code == 200
    assert [s["customer_name"] for s in res_by_ch_uuid.json()] == ["Venta Canal UUID"]
    assert res_cnt_ch_uuid.json()["total"] == 1


def test_storage_locations_crud_and_product_master_filtering(
    client: TestClient, superuser_token_headers: dict
):
    # 1. Create storage locations (shelf + basket)
    res_shelf = client.post(
        "/api/commerce/storage-locations/",
        headers=superuser_token_headers,
        json={
            "code": "EST-A",
            "name": "Estante A",
            "description": "Pasillo principal, nivel 1",
            "is_active": True,
        },
    )
    assert res_shelf.status_code == 200
    shelf = res_shelf.json()
    assert shelf["is_active"] is True

    res_basket = client.post(
        "/api/commerce/storage-locations/",
        headers=superuser_token_headers,
        json={
            "code": "C4",
            "name": "Juguetes & Niños",
            "is_active": True,
        },
    )
    assert res_basket.status_code == 200
    basket = res_basket.json()

    # 2. Filter and count storage locations
    res_list = client.get(
        "/api/commerce/storage-locations/",
        params={"search": "Estante", "is_active": "true"},
        headers=superuser_token_headers,
    )
    assert res_list.status_code == 200
    assert [loc["code"] for loc in res_list.json()] == ["EST-A"]

    res_count = client.get(
        "/api/commerce/storage-locations/count",
        params={"is_active": "true"},
        headers=superuser_token_headers,
    )
    assert res_count.status_code == 200
    assert res_count.json()["total"] == 2

    # 3. Link storage_location_id in ProductMaster and filter by it
    res_pm = client.post(
        "/api/commerce/product-masters/",
        headers=superuser_token_headers,
        json={
            "name": "Lámpara Capibara Test",
            "storage_location_id": basket["id"],
            "official_price": 120.0,
            "minimum_price": 90.0,
            "published_price": 100.0,
        },
    )
    assert res_pm.status_code == 200
    pm_data = res_pm.json()
    assert pm_data["storage_location_id"] == basket["id"]

    res_pm_filter = client.get(
        "/api/commerce/product-masters/",
        params={"storage_location_id": basket["id"]},
        headers=superuser_token_headers,
    )
    assert res_pm_filter.status_code == 200
    assert [m["id"] for m in res_pm_filter.json()] == [pm_data["id"]]

    # 4. Update storage location
    res_upd = client.put(
        f"/api/commerce/storage-locations/{shelf['id']}",
        headers=superuser_token_headers,
        json={"is_active": False},
    )
    assert res_upd.status_code == 200
    assert res_upd.json()["is_active"] is False

    # 5. Catalog bulk endpoint reflects only active storage locations
    res_bulk = client.post(
        "/api/catalogs/bulk",
        headers=superuser_token_headers,
        json={
            "commerce_storage_locations": {},
        },
    )
    assert res_bulk.status_code == 200
    bulk_locs = res_bulk.json()["commerce_storage_locations"]
    assert any(it["value"] == basket["id"] for it in bulk_locs)
    assert not any(it["value"] == shelf["id"] for it in bulk_locs)

    # 6. Delete storage location
    res_del = client.delete(
        f"/api/commerce/storage-locations/{shelf['id']}",
        headers=superuser_token_headers,
    )
    assert res_del.status_code == 200
    res_get_deleted = client.get(
        f"/api/commerce/storage-locations/{shelf['id']}",
        headers=superuser_token_headers,
    )
    assert res_get_deleted.status_code == 404


def test_products_and_available_search_match_master_description_and_features(
    client: TestClient, session: Session, superuser_token_headers: dict[str, str]
) -> None:
    """/products y /sales/available-products buscan en description y features."""
    master_service = ProductMasterService(session)
    product_service = ProductService(session)

    m_desc = master_service.create(
        ProductMaster(
            item_number=4201,
            name="TP360 Smart Projector",
            brand="Genérico",
            model="Android 14.0",
            description="Mini proyector portátil Full HD con Android 14",
            official_price=1200.0,
            minimum_price=800.0,
            published_price=800.0,
        )
    )
    p_sold = product_service.create(
        Product(
            master_product_id=m_desc.id,
            initial_quantity=1,
            sold_quantity=1,
        )
    )

    m_feat = master_service.create(
        ProductMaster(
            item_number=4202,
            name="Reflector LED Solar Portátil",
            brand="Private Street Lamp",
            features="Función proyector de largo alcance IP66",
            official_price=220.0,
            minimum_price=130.0,
            published_price=220.0,
        )
    )
    p_avail = product_service.create(
        Product(
            master_product_id=m_feat.id,
            variant_name="Edición Aluminio",
            defect_detail="Caja ligeramente abollada",
            initial_quantity=2,
        )
    )

    res_masters = client.get(
        "/api/commerce/product-masters/",
        params={"search": "proyector"},
        headers=superuser_token_headers,
    )
    assert res_masters.status_code == 200
    master_ids = {m["id"] for m in res_masters.json()}
    assert str(m_desc.id) in master_ids
    assert str(m_feat.id) in master_ids

    res_products = client.get(
        "/api/commerce/products/",
        params={"search": "proyector"},
        headers=superuser_token_headers,
    )
    assert res_products.status_code == 200
    product_ids = {p["id"] for p in res_products.json()}
    assert str(p_sold.id) in product_ids
    assert str(p_avail.id) in product_ids

    res_count = client.get(
        "/api/commerce/products/count",
        params={"search": "proyector"},
        headers=superuser_token_headers,
    )
    assert res_count.status_code == 200
    assert res_count.json()["total"] == len(product_ids)

    res_variant = client.get(
        "/api/commerce/products/",
        params={"search": "Aluminio"},
        headers=superuser_token_headers,
    )
    assert res_variant.status_code == 200
    assert any(p["id"] == str(p_avail.id) for p in res_variant.json())

    res_defect = client.get(
        "/api/commerce/products/",
        params={"search": "abollada"},
        headers=superuser_token_headers,
    )
    assert res_defect.status_code == 200
    assert any(p["id"] == str(p_avail.id) for p in res_defect.json())

    res_blank = client.get(
        "/api/commerce/products/",
        params={"search": "   "},
        headers=superuser_token_headers,
    )
    assert res_blank.status_code == 200
    blank_ids = {p["id"] for p in res_blank.json()}
    assert str(p_sold.id) in blank_ids
    assert str(p_avail.id) in blank_ids

    res_avail = client.get(
        "/api/commerce/sales/available-products",
        params={"search": "proyector"},
        headers=superuser_token_headers,
    )
    assert res_avail.status_code == 200
    avail_ids = {p["id"] for p in res_avail.json()}
    assert str(p_avail.id) in avail_ids
    assert str(p_sold.id) not in avail_ids


def test_accent_insensitive_search_preserves_stored_accents(
    client: TestClient, session: Session, superuser_token_headers: dict[str, str]
) -> None:
    """Buscar sin/con tildes coincide en maestro, productos, ventas y preserva datos."""
    master_service = ProductMasterService(session)
    product_service = ProductService(session)

    m_accent = master_service.create(
        ProductMaster(
            item_number=4301,
            name="Lámpara LED Escritorio",
            brand="Iluminación Pro",
            description="Luz cálida recargable",
            official_price=150.0,
            minimum_price=100.0,
            published_price=120.0,
        )
    )
    assert m_accent.name == "Lámpara LED Escritorio"

    m_plain = master_service.create(
        ProductMaster(
            item_number=4302,
            name="LAMPARA SOLAR JARDIN",
            brand="Genérico",
            official_price=90.0,
            minimum_price=60.0,
            published_price=80.0,
        )
    )

    p_accent = product_service.create(
        Product(
            master_product_id=m_accent.id,
            variant_name="Cúpula Ámbar",
            initial_quantity=3,
        )
    )
    p_plain = product_service.create(
        Product(
            master_product_id=m_plain.id,
            initial_quantity=2,
        )
    )

    for q in ("lampara", "lámpara", "LÁMPARA"):
        res_m = client.get(
            "/api/commerce/product-masters/",
            params={"search": q},
            headers=superuser_token_headers,
        )
        assert res_m.status_code == 200
        m_ids = {m["id"] for m in res_m.json()}
        assert str(m_accent.id) in m_ids
        assert str(m_plain.id) in m_ids

        res_p = client.get(
            "/api/commerce/products/",
            params={"search": q},
            headers=superuser_token_headers,
        )
        assert res_p.status_code == 200
        p_ids = {p["id"] for p in res_p.json()}
        assert str(p_accent.id) in p_ids
        assert str(p_plain.id) in p_ids

        res_avail = client.get(
            "/api/commerce/sales/available-products",
            params={"search": q},
            headers=superuser_token_headers,
        )
        assert res_avail.status_code == 200
        avail_ids = {p["id"] for p in res_avail.json()}
        assert str(p_accent.id) in avail_ids
        assert str(p_plain.id) in avail_ids

    res_variant = client.get(
        "/api/commerce/products/",
        params={"search": "cupula ambar"},
        headers=superuser_token_headers,
    )
    assert res_variant.status_code == 200
    assert any(p["id"] == str(p_accent.id) for p in res_variant.json())

    res_sale = client.post(
        "/api/commerce/sales/",
        headers=superuser_token_headers,
        json={
            "customer_name": "José Ángel Pérez",
            "payment_method": "QR",
            "items": [
                {"product_id": str(p_accent.id), "quantity": 1, "unit_price": 120.0}
            ],
        },
    )
    assert res_sale.status_code == 200
    sale_id = res_sale.json()["id"]

    res_sale_search = client.get(
        "/api/commerce/sales/",
        params={"search": "Jose Angel Perez"},
        headers=superuser_token_headers,
    )
    assert res_sale_search.status_code == 200
    assert any(s["id"] == sale_id for s in res_sale_search.json())


def test_partial_merma_calculations_across_product_batch_sale_and_round(
    client: TestClient, session: Session, superuser_token_headers: dict[str, str]
) -> None:
    """Merma parcial (4 iniciales, 1 merma -> 3 vendibles) cuadra métricas y costos."""
    from app.modules.commerce.rounds.models import InvestmentRound
    from app.modules.commerce.rounds.service import InvestmentRoundService

    round_svc = InvestmentRoundService(session)
    batch_svc = BatchService(session)
    master_svc = ProductMasterService(session)
    product_svc = ProductService(session)
    sale_svc = SaleService(session)

    rnd = round_svc.create(
        InvestmentRound(
            code="RND-MERMA-01",
            name="Ronda Prueba Merma",
        )
    )
    batch = batch_svc.create(
        Batch(
            code="BOX-MERMA-01",
            name="Caja 4 Proyectores",
            investment_round_id=rnd.id,
            costing_method="WEIGHTED_RETAIL",
            purchase_price=900.0,
            freight_cost=0.0,
        )
    )
    m_proj = master_svc.create(
        ProductMaster(
            item_number=4401,
            name="Proyector Mixto",
            official_price=500.0,
            minimum_price=350.0,
            published_price=400.0,
        )
    )
    m_scrap = master_svc.create(
        ProductMaster(
            item_number=4402,
            name="Accesorio Roto",
            official_price=100.0,
            minimum_price=50.0,
            published_price=80.0,
        )
    )

    # 4 recibidos, 1 merma -> 3 vendibles, status=AVAILABLE
    p_mix = product_svc.create(
        Product(
            master_product_id=m_proj.id,
            batch_id=batch.id,
            initial_quantity=4,
            merma_quantity=1,
            defect_detail="1 unidad con placa dañada, 3 operativas",
        )
    )
    assert p_mix.available_quantity == 3
    assert p_mix.status == "AVAILABLE"

    # Fila 100% merma -> SCRAPPED, excluida del costeo y stock vendible
    p_scrap = product_svc.create(
        Product(
            master_product_id=m_scrap.id,
            batch_id=batch.id,
            initial_quantity=2,
            merma_quantity=2,
        )
    )
    assert p_scrap.available_quantity == 0
    assert p_scrap.status == "SCRAPPED"

    # Prorrateo: solo las 3 unidades vendibles reciben los 900 Bs -> 300.0 c/u
    batch_svc.allocate_relative_costs(batch.id, basis="published_price")
    p_mix_costed = product_svc.get_by_id(p_mix.id)
    p_scrap_costed = product_svc.get_by_id(p_scrap.id)
    assert p_mix_costed is not None and p_scrap_costed is not None
    assert p_mix_costed.cost_price == 300.0
    assert p_scrap_costed.cost_price is None

    # Métricas de lote: 3 disponibles, valor publicado 1200, piso 1050
    res_metrics = client.get(
        f"/api/commerce/batches/{batch.id}/metrics",
        headers=superuser_token_headers,
    )
    assert res_metrics.status_code == 200
    metrics = res_metrics.json()
    assert metrics["initial_items_count"] == 6
    assert metrics["merma_items_count"] == 3
    assert metrics["sellable_items_count"] == 3
    assert metrics["available_items"] == 3
    assert metrics["remaining_stock_published_value"] == 1200.0
    assert metrics["remaining_stock_min_value"] == 1050.0

    # Vender 2 de las 3 unidades vendibles a 400 Bs c/u -> queda 1 disponible
    sale = sale_svc.create(
        SaleCreate(
            customer_name="Cliente Merma Test",
            payment_method="QR",
            items=[SaleItemCreate(product_id=p_mix.id, quantity=2, unit_price=400.0)],
        )
    )
    assert sale.total_collected == 800.0
    assert sale.total_cost == 600.0
    assert sale.net_profit == 200.0

    p_after = product_svc.get_by_id(p_mix.id)
    assert p_after is not None
    assert p_after.available_quantity == 1
    assert p_after.sold_quantity == 2
    assert p_after.status == "AVAILABLE"

    # Métricas de ronda cuadran totales exactos
    rnd_metrics = round_svc.get_round_metrics(rnd.id)
    assert rnd_metrics is not None
    assert rnd_metrics["total_items"] == 6
    assert rnd_metrics["available_items"] == 1
    assert rnd_metrics["sold_items"] == 2
    assert rnd_metrics["merma_items"] == 3
    assert rnd_metrics["capital_invested"] == 900.0
    assert rnd_metrics["capital_recovered"] == 800.0


def test_products_sort_by_name_and_delegated_fields(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    master_svc = ProductMasterService(session)
    product_svc = ProductService(session)
    batch_svc = BatchService(session)

    b1 = batch_svc.create(
        Batch(
            code="LOT-SORT-01",
            name="Caja Alpha",
            investment_round_id=make_round(session).id,
            purchase_price=500.0,
            initial_items_count=10,
        )
    )
    b2 = batch_svc.create(
        Batch(
            code="LOT-SORT-02",
            name="Caja Zeta",
            investment_round_id=make_round(session).id,
            purchase_price=500.0,
            initial_items_count=10,
        )
    )

    m1 = master_svc.create(
        ProductMaster(
            item_number=901,
            code="SKU-ZETA",
            name="Zeta Proyector",
            published_price=300.0,
            minimum_price=240.0,
        )
    )
    m2 = master_svc.create(
        ProductMaster(
            item_number=902,
            code="SKU-ALFA",
            name="Alfa Foco",
            published_price=100.0,
            minimum_price=80.0,
        )
    )

    # Producto con fallback desde maestro cuando precio en lote es 0.0
    p1 = Product(
        master_product_id=m1.id,
        batch_id=b2.id,
        published_price=0.0,
        minimum_price=0.0,
    )
    session.add(p1)
    session.commit()
    session.refresh(p1)

    product_svc.create(
        Product(
            master_product_id=m2.id,
            batch_id=b1.id,
            published_price=100.0,
            minimum_price=80.0,
        )
    )

    # 1. Ordenar por 'name' ascendente y descendente
    res_asc = client.get(
        "/api/commerce/products/?offset=0&limit=15&sort_by=name&sort_order=asc",
        headers=superuser_token_headers,
    )
    assert res_asc.status_code == 200
    names = [i["name"] for i in res_asc.json()]
    assert names.index("Alfa Foco") < names.index("Zeta Proyector")

    res_desc = client.get(
        "/api/commerce/products/?offset=0&limit=15&sort_by=name&sort_order=desc",
        headers=superuser_token_headers,
    )
    assert res_desc.status_code == 200
    names_desc = [i["name"] for i in res_desc.json()]
    assert names_desc.index("Zeta Proyector") < names_desc.index("Alfa Foco")

    # 2. Ordenar por item_number, master_code, batch_name y precios efectivos
    res_item = client.get(
        "/api/commerce/products/?sort_by=item_number&sort_order=asc",
        headers=superuser_token_headers,
    )
    assert res_item.status_code == 200
    item_nums = [i["item_number"] for i in res_item.json()]
    assert item_nums.index(901) < item_nums.index(902)

    res_code = client.get(
        "/api/commerce/products/?sort_by=master_code&sort_order=asc",
        headers=superuser_token_headers,
    )
    assert res_code.status_code == 200
    codes = [i["master_code"] for i in res_code.json()]
    assert codes.index("SKU-ALFA") < codes.index("SKU-ZETA")

    res_batch = client.get(
        "/api/commerce/products/?sort_by=batch_name&sort_order=desc",
        headers=superuser_token_headers,
    )
    assert res_batch.status_code == 200
    batches = [i["batch_name"] for i in res_batch.json()]
    assert batches.index("Caja Zeta") < batches.index("Caja Alpha")

    res_price = client.get(
        "/api/commerce/products/?sort_by=published_price&sort_order=desc",
        headers=superuser_token_headers,
    )
    assert res_price.status_code == 200
    price_items = res_price.json()
    price_names = [i["name"] for i in price_items]
    assert price_names.index("Zeta Proyector") < price_names.index("Alfa Foco")
    zeta_item = next(i for i in price_items if i["name"] == "Zeta Proyector")
    assert zeta_item["published_price"] == 300.0
    assert zeta_item["minimum_price"] == 240.0

    # 3. Seguridad: relación no debe lanzar 500; sort_order inválido -> 422
    res_rel = client.get(
        "/api/commerce/products/?sort_by=master_product&sort_order=ASC",
        headers=superuser_token_headers,
    )
    assert res_rel.status_code == 200

    res_bad_order = client.get(
        "/api/commerce/products/?sort_by=name&sort_order=invalid",
        headers=superuser_token_headers,
    )
    assert res_bad_order.status_code == 422

    # Campo no incluido en sortable_fields se ignora con 200 (whitelist)
    res_disallowed = client.get(
        "/api/commerce/products/?sort_by=created_by_id&sort_order=asc",
        headers=superuser_token_headers,
    )
    assert res_disallowed.status_code == 200


def test_product_master_delete_protection_and_cascade_cleanup(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    from unittest.mock import patch

    from sqlmodel import select

    from app.modules.commerce.product_masters.models import ProductMasterExternalLink

    master_service = ProductMasterService(session)
    product_service = ProductService(session)

    master = master_service.create(
        ProductMaster(
            item_number=991,
            name="Proyector Galaxia Delete Test",
            official_price=200.0,
            minimum_price=150.0,
            published_price=180.0,
        ),
        initial_external_url="https://amazon.com/dp/B000DELETE",
        initial_marketplace_url="https://www.facebook.com/marketplace/item/991",
    )

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_upload,
        patch(
            "app.core.storage.asset_deletion.cloudinary_service.delete_image"
        ) as mock_delete,
    ):
        mock_upload.side_effect = [
            {
                "url": "https://res.cloudinary.com/demo/image/upload/v1/uyuni/products/991/catalog/img1.webp",
                "public_id": "uyuni/products/991/catalog/img1",
                "format": "webp",
                "bytes": 1000,
                "width": 800,
                "height": 800,
            },
            {
                "url": "https://res.cloudinary.com/demo/image/upload/v1/uyuni/products/991/marketing/img2.webp",
                "public_id": "uyuni/products/991/marketing/img2",
                "format": "webp",
                "bytes": 1200,
                "width": 800,
                "height": 800,
            },
        ]
        mock_delete.return_value = True

        master_service.add_images(
            master.id,
            [
                {
                    "content": b"fake1",
                    "content_type": "image/jpeg",
                    "filename": "img1.jpg",
                }
            ],
            image_type="CATALOG",
            is_cover=True,
        )
        master_service.add_images(
            master.id,
            [
                {
                    "content": b"fake2",
                    "content_type": "image/jpeg",
                    "filename": "img2.jpg",
                }
            ],
            image_type="MARKETING",
        )

        # Asociar un producto físico al maestro
        prod = product_service.create(
            Product(
                master_product_id=master.id,
                published_price=180.0,
                minimum_price=150.0,
            )
        )

        # 1. Con producto asociado, DELETE bloquea (HTTP 400) sin tocar Cloudinary
        res_blocked = client.delete(
            f"/api/commerce/product-masters/{master.id}",
            headers=superuser_token_headers,
        )
        assert res_blocked.status_code == 400
        detail = res_blocked.json()["detail"]
        assert "No se puede eliminar la ficha maestra" in detail
        assert "1 producto(s) asociado(s)" in detail
        mock_delete.assert_not_called()
        assert master_service.get_by_id(master.id) is not None
        assert len(master_service.get_images(master.id, include_all=True)) == 2

        # 2. Eliminar el producto asociado y reintentar: cascada BD + Cloudinary
        assert product_service.delete(prod.id) is True

        res_deleted = client.delete(
            f"/api/commerce/product-masters/{master.id}",
            headers=superuser_token_headers,
        )
        assert res_deleted.status_code == 200
        assert master_service.get_by_id(master.id) is None

        remaining_images = session.exec(
            select(ProductImage).where(ProductImage.product_master_id == master.id)
        ).all()
        remaining_links = session.exec(
            select(ProductMasterExternalLink).where(
                ProductMasterExternalLink.product_master_id == master.id
            )
        ).all()
        assert remaining_images == []
        assert remaining_links == []

        # El borrado en Cloudinary es diferido (outbox): drenar antes de verificar.
        from app.core.storage.asset_deletion import AssetDeletionService

        AssetDeletionService(session).process_pending()
        deleted_public_ids = {call.args[0] for call in mock_delete.call_args_list}
        assert deleted_public_ids == {
            "uyuni/products/991/catalog/img1",
            "uyuni/products/991/marketing/img2",
        }

    # 3. Ficha inexistente -> 404
    res_missing = client.delete(
        f"/api/commerce/product-masters/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert res_missing.status_code == 404


def test_product_delete_protection_and_cloudinary_cleanup(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    from unittest.mock import patch

    from sqlmodel import select

    master_service = ProductMasterService(session)
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    master = master_service.create(
        ProductMaster(
            item_number=992,
            name="Lámpara Capibara Delete Test",
            official_price=50.0,
            minimum_price=25.0,
            published_price=30.0,
        )
    )
    batch = batch_service.create(
        Batch(
            code="BATCH-PROD-DEL",
            name="Lote Delete Producto",
            investment_round_id=make_round(session).id,
            purchase_price=100.0,
        )
    )

    with (
        patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_upload,
        patch(
            "app.core.storage.asset_deletion.cloudinary_service.delete_image"
        ) as mock_delete,
    ):
        mock_upload.side_effect = [
            {
                "url": "https://res.cloudinary.com/demo/image/upload/v1/uyuni/products/992/catalog/cat1.webp",
                "public_id": "uyuni/products/992/catalog/cat1",
                "format": "webp",
                "bytes": 900,
                "width": 800,
                "height": 800,
            },
            {
                "url": "https://res.cloudinary.com/demo/image/upload/v1/uyuni/products/992/real/real1.webp",
                "public_id": "uyuni/products/992/real/real1",
                "format": "webp",
                "bytes": 1100,
                "width": 800,
                "height": 800,
            },
            {
                "url": "https://res.cloudinary.com/demo/image/upload/v1/uyuni/products/992/real/real2.webp",
                "public_id": "uyuni/products/992/real/real2",
                "format": "webp",
                "bytes": 1300,
                "width": 800,
                "height": 800,
            },
        ]
        mock_delete.return_value = True

        # Foto de catálogo del maestro (NO debe borrarse al borrar el producto)
        master_service.add_images(
            master.id,
            [
                {
                    "content": b"cat1",
                    "content_type": "image/jpeg",
                    "filename": "cat1.jpg",
                }
            ],
            image_type="CATALOG",
            is_cover=True,
        )

        prod = product_service.create(
            Product(
                master_product_id=master.id,
                batch_id=batch.id,
                initial_quantity=1,
                available_quantity=1,
                cost_price=20.0,
                published_price=30.0,
                minimum_price=25.0,
            )
        )

        # Fotos reales de almacén asociadas al producto
        product_service.add_images(
            prod.id,
            [
                {
                    "content": b"real1",
                    "content_type": "image/jpeg",
                    "filename": "real1.jpg",
                },
                {
                    "content": b"real2",
                    "content_type": "image/jpeg",
                    "filename": "real2.jpg",
                },
            ],
        )

        # Registrar una venta del producto
        sale = sale_service.create(
            SaleCreate(
                customer_name="Cliente Test Delete",
                channel="Marketplace",
                items=[SaleItemCreate(product_id=prod.id, quantity=1, unit_price=30.0)],
            )
        )

        # 1. Con venta registrada, DELETE bloquea (HTTP 400) sin tocar Cloudinary
        res_blocked = client.delete(
            f"/api/commerce/products/{prod.id}",
            headers=superuser_token_headers,
        )
        assert res_blocked.status_code == 400
        detail = res_blocked.json()["detail"]
        assert "No se puede eliminar el producto" in detail
        assert "1 venta(s) registrada(s)" in detail
        mock_delete.assert_not_called()
        assert product_service.get_by_id(prod.id) is not None
        assert len(product_service.get_images(prod.id)) == 2

        # 2. Anular/eliminar la venta y reintentar: borra producto, fotos reales y lote
        assert sale_service.delete(sale.id) is True

        res_deleted = client.delete(
            f"/api/commerce/products/{prod.id}",
            headers=superuser_token_headers,
        )
        assert res_deleted.status_code == 200
        assert product_service.get_by_id(prod.id) is None

        # Fotos del producto borradas en BD; foto de catálogo del maestro intacta
        remaining_prod_imgs = session.exec(
            select(ProductImage).where(ProductImage.product_id == prod.id)
        ).all()
        assert remaining_prod_imgs == []

        master_catalog_imgs = master_service.get_images(master.id, image_type="CATALOG")
        assert len(master_catalog_imgs) == 1

        # Lote sigue íntegro y sin productos asociados
        refreshed_batch = batch_service.get_by_id(batch.id)
        assert refreshed_batch is not None
        batch_products = session.exec(
            select(Product).where(Product.batch_id == batch.id)
        ).all()
        assert batch_products == []

        # El borrado en Cloudinary es diferido (outbox): drenar antes de verificar.
        from app.core.storage.asset_deletion import AssetDeletionService

        AssetDeletionService(session).process_pending()
        # Cloudinary solo borró las fotos REAL del producto
        deleted_public_ids = {call.args[0] for call in mock_delete.call_args_list}
        assert deleted_public_ids == {
            "uyuni/products/992/real/real1",
            "uyuni/products/992/real/real2",
        }

    # 3. Producto inexistente -> 404
    res_missing = client.delete(
        f"/api/commerce/products/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert res_missing.status_code == 404


def test_sale_delete_restores_stock_and_syncs_batch_round(
    session: Session, client: TestClient, superuser_token_headers: dict
):
    from sqlmodel import select

    from app.modules.commerce.sales.models import SaleItem

    round_service = InvestmentRoundService(session)
    batch_service = BatchService(session)
    master_service = ProductMasterService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    round_obj = round_service.create(
        InvestmentRound(
            code="RONDA-DEL-SALE",
            name="Ronda Delete Sale",
            capital_invested=100.0,
        )
    )
    batch = batch_service.create(
        Batch(
            code="BATCH-DEL-SALE",
            name="Lote Delete Sale",
            investment_round_id=round_obj.id,
            purchase_price=100.0,
        )
    )
    m1 = master_service.create(
        ProductMaster(
            item_number=993,
            name="Producto Venta Único",
            official_price=80.0,
            minimum_price=50.0,
            published_price=60.0,
        )
    )
    m2 = master_service.create(
        ProductMaster(
            item_number=994,
            name="Producto Venta Múltiple",
            official_price=90.0,
            minimum_price=55.0,
            published_price=70.0,
        )
    )

    p1 = product_service.create(
        Product(
            master_product_id=m1.id,
            batch_id=batch.id,
            initial_quantity=1,
            available_quantity=1,
            cost_price=50.0,
            published_price=60.0,
            minimum_price=50.0,
        )
    )
    p2 = product_service.create(
        Product(
            master_product_id=m2.id,
            batch_id=batch.id,
            initial_quantity=3,
            available_quantity=3,
            cost_price=50.0,
            published_price=70.0,
            minimum_price=55.0,
        )
    )

    # 1. Crear venta con 2 productos (p1 queda SOLD_OUT, p2 con 1 disponible)
    # Total cobrado = 60 + 140 = 200 >= 100 -> Lote RECUPERADO, Ronda RECOVERED
    sale = sale_service.create(
        SaleCreate(
            customer_name="Cliente Reversión",
            channel="Marketplace",
            items=[
                SaleItemCreate(product_id=p1.id, quantity=1, unit_price=60.0),
                SaleItemCreate(product_id=p2.id, quantity=2, unit_price=70.0),
            ],
        )
    )
    session.refresh(p1)
    session.refresh(p2)
    session.refresh(batch)
    session.refresh(round_obj)
    assert p1.sold_quantity == 1
    assert p1.available_quantity == 0
    assert p1.status == "SOLD_OUT"
    assert p2.sold_quantity == 2
    assert p2.available_quantity == 1
    assert p2.status == "AVAILABLE"
    assert batch.financial_status == "RECUPERADO"
    assert round_obj.status == "RECOVERED"

    # 2. Eliminar la venta vía API
    res_del = client.delete(
        f"/api/commerce/sales/{sale.id}",
        headers=superuser_token_headers,
    )
    assert res_del.status_code == 200

    # La venta y sus SaleItem fueron eliminados
    assert sale_service.get_by_id(sale.id) is None
    remaining_items = session.exec(
        select(SaleItem).where(SaleItem.sale_id == sale.id)
    ).all()
    assert remaining_items == []

    # Los productos NO se eliminan en cascada y su stock/status se restaura
    session.expire_all()
    p1_after = product_service.get_by_id(p1.id)
    p2_after = product_service.get_by_id(p2.id)
    assert p1_after is not None
    assert p2_after is not None
    assert p1_after.sold_quantity == 0
    assert p1_after.available_quantity == 1
    assert p1_after.status == "AVAILABLE"
    assert p2_after.sold_quantity == 0
    assert p2_after.available_quantity == 3
    assert p2_after.status == "AVAILABLE"

    # Lote y ronda vuelven a su estado previo
    batch_after = batch_service.get_by_id(batch.id)
    round_after = round_service.get_by_id(round_obj.id)
    assert batch_after is not None
    assert round_after is not None
    assert batch_after.financial_status == "EN_RECUPERACION"
    assert round_after.status == "ACTIVE"

    # 3. Venta inexistente -> 404
    res_missing = client.delete(
        f"/api/commerce/sales/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert res_missing.status_code == 404


def test_delete_services_map_integrity_errors_to_bad_request(
    session: Session,
) -> None:
    """Un conflicto de FK concurrente no debe escapar como 500."""
    from unittest.mock import patch

    from sqlalchemy.exc import IntegrityError

    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=995,
            name="Ficha Conflicto FK",
            official_price=30.0,
            minimum_price=10.0,
            published_price=20.0,
        )
    )
    product = ProductService(session).create(
        Product(master_product_id=master.id, cost_price=5.0)
    )
    session.commit()
    integrity_error = IntegrityError("DELETE", {}, Exception("FK violation"))

    with patch(
        "app.modules.commerce.product_masters.repository."
        "ProductMasterRepository.delete",
        side_effect=integrity_error,
    ):
        with pytest.raises(BadRequestException):
            ProductMasterService(session).delete(master.id)

    with patch(
        "app.modules.commerce.products.repository.ProductRepository.delete",
        side_effect=integrity_error,
    ):
        with pytest.raises(BadRequestException):
            ProductService(session).delete(product.id)

    assert ProductMasterService(session).get_by_id(master.id) is not None
    assert ProductService(session).get_by_id(product.id) is not None


def test_batch_and_round_delete_map_integrity_errors_to_bad_request(
    session: Session,
) -> None:
    from unittest.mock import patch

    from sqlalchemy.exc import IntegrityError

    batch = BatchService(session).create(
        Batch(
            code="BATCH-FK-CONFLICT",
            name="Lote Conflicto",
            investment_round_id=make_round(session).id,
            purchase_price=10.0,
        )
    )
    round_obj = InvestmentRoundService(session).create(
        InvestmentRound(code="RONDA-FK-CONFLICT", name="Ronda Conflicto")
    )
    session.commit()
    integrity_error = IntegrityError("DELETE", {}, Exception("FK violation"))

    with patch(
        "app.modules.commerce.batches.repository.BatchRepository.delete",
        side_effect=integrity_error,
    ):
        with pytest.raises(BadRequestException):
            BatchService(session).delete(batch.id)

    with patch(
        "app.modules.commerce.rounds.repository.InvestmentRoundRepository.delete",
        side_effect=integrity_error,
    ):
        with pytest.raises(BadRequestException):
            InvestmentRoundService(session).delete(round_obj.id)

    assert BatchService(session).get_by_id(batch.id) is not None
    assert InvestmentRoundService(session).get_by_id(round_obj.id) is not None


def test_product_delete_rolls_back_when_batch_recalc_fails(
    session: Session,
) -> None:
    from unittest.mock import patch

    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=996,
            name="Ficha Rollback Producto",
            official_price=30.0,
            minimum_price=10.0,
            published_price=20.0,
        )
    )
    batch = BatchService(session).create(
        Batch(
            code="BATCH-RB-PROD",
            name="Lote Rollback",
            investment_round_id=make_round(session).id,
            purchase_price=10.0,
        )
    )
    product = ProductService(session).create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=1,
            cost_price=5.0,
        )
    )
    session.commit()

    with patch(
        "app.modules.commerce.batches.service.BatchService.recalculate_from_products",
        side_effect=RuntimeError("recalc failed"),
    ):
        with pytest.raises(RuntimeError):
            ProductService(session).delete(product.id)

    session.expire_all()
    assert ProductService(session).get_by_id(product.id) is not None


def test_sale_delete_rolls_back_stock_when_sync_fails(session: Session) -> None:
    from unittest.mock import patch

    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=997,
            name="Ficha Rollback Venta",
            official_price=30.0,
            minimum_price=10.0,
            published_price=20.0,
        )
    )
    batch = BatchService(session).create(
        Batch(
            code="BATCH-RB-SALE",
            name="Lote Rollback Venta",
            investment_round_id=make_round(session).id,
            purchase_price=10.0,
        )
    )
    product = ProductService(session).create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=1,
            cost_price=5.0,
            published_price=20.0,
            minimum_price=10.0,
        )
    )
    sale = SaleService(session).create(
        SaleCreate(
            customer_name="Cliente Rollback",
            items=[SaleItemCreate(product_id=product.id, quantity=1, unit_price=20.0)],
        )
    )
    sale_id = sale.id
    session.commit()

    with patch.object(
        SaleService,
        "_sync_affected_batches_and_rounds",
        side_effect=RuntimeError("sync failed"),
    ):
        with pytest.raises(RuntimeError):
            SaleService(session).delete(sale_id)

    session.expire_all()
    assert SaleService(session).get_by_id(sale_id) is not None
    restored = ProductService(session).get_by_id(product.id)
    assert restored is not None
    assert restored.sold_quantity == 1
    assert restored.available_quantity == 0
    assert restored.status == "SOLD_OUT"


def test_product_and_sale_create_roll_back_when_recalc_fails(
    session: Session,
) -> None:
    from unittest.mock import patch

    from sqlmodel import select

    from app.modules.commerce.sales.models import Sale

    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=998,
            name="Ficha Rollback Create",
            official_price=30.0,
            minimum_price=10.0,
            published_price=20.0,
        )
    )
    batch = BatchService(session).create(
        Batch(
            code="BATCH-RB-CREATE",
            name="Lote Rollback Create",
            investment_round_id=make_round(session).id,
            purchase_price=10.0,
        )
    )
    session.commit()

    with patch(
        "app.modules.commerce.batches.service.BatchService.recalculate_from_products",
        side_effect=RuntimeError("recalc failed"),
    ):
        with pytest.raises(RuntimeError):
            ProductService(session).create(
                Product(
                    master_product_id=master.id,
                    batch_id=batch.id,
                    initial_quantity=1,
                    cost_price=5.0,
                )
            )

    session.expire_all()
    products = session.exec(select(Product).where(Product.batch_id == batch.id)).all()
    assert products == []

    product = ProductService(session).create(
        Product(
            master_product_id=master.id,
            batch_id=batch.id,
            initial_quantity=1,
            cost_price=5.0,
            published_price=20.0,
            minimum_price=10.0,
        )
    )
    session.commit()
    with patch.object(
        SaleService,
        "_sync_affected_batches_and_rounds",
        side_effect=RuntimeError("sync failed"),
    ):
        with pytest.raises(RuntimeError):
            SaleService(session).create(
                SaleCreate(
                    customer_name="Cliente Rollback Create",
                    items=[
                        SaleItemCreate(
                            product_id=product.id, quantity=1, unit_price=20.0
                        )
                    ],
                )
            )

    session.expire_all()
    assert session.exec(select(Sale)).all() == []
    restored = ProductService(session).get_by_id(product.id)
    assert restored is not None
    assert restored.sold_quantity == 0
    assert restored.available_quantity == 1
    assert restored.status == "AVAILABLE"


def test_repository_for_update_statement_emits_row_lock(session: Session) -> None:
    from sqlalchemy.dialects import postgresql

    statement = ProductService(session).repository._select_for_update_statement(
        uuid.uuid4()
    )
    compiled = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in compiled


def test_catalog_delete_blocks_when_referenced(session: Session) -> None:
    from app.modules.commerce.sales.models import Sale

    category = CategoryService(session).create(
        Category(code="CAT-DEL", name="Categoría Protegida")
    )
    channel = SalesChannelService(session).create(
        SalesChannel(code="CH-DEL", name="Canal Protegido")
    )
    location = StorageLocationService(session).create(
        StorageLocation(code="ST-DEL", name="Ubicación Protegida")
    )
    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=999,
            name="Ficha Catálogos Protegidos",
            official_price=30.0,
            minimum_price=10.0,
            published_price=20.0,
            category_id=category.id,
            storage_location_id=location.id,
        )
    )
    sale = Sale(sale_number=999, channel_id=channel.id)
    session.add(sale)
    session.commit()

    with pytest.raises(BadRequestException):
        CategoryService(session).delete(category.id)
    with pytest.raises(BadRequestException):
        SalesChannelService(session).delete(channel.id)
    with pytest.raises(BadRequestException):
        StorageLocationService(session).delete(location.id)

    assert ProductMasterService(session).delete(master.id) is True
    session.delete(sale)
    session.commit()

    assert CategoryService(session).delete(category.id) is True
    assert SalesChannelService(session).delete(channel.id) is True
    assert StorageLocationService(session).delete(location.id) is True


def test_asset_deletion_outbox_retries_until_cloudinary_confirms(
    session: Session,
) -> None:
    from unittest.mock import patch

    from sqlmodel import select

    from app.core.storage.asset_deletion import AssetDeletionService
    from app.models.pending_asset_deletion import PendingAssetDeletion

    service = AssetDeletionService(session)
    assert service.enqueue(["uyuni/test/retry"], reason="test") == 1
    assert service.enqueue(["uyuni/test/retry"], reason="test") == 0
    session.commit()

    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=False,
    ):
        assert service.process_pending() == 0

    pending = session.exec(select(PendingAssetDeletion)).all()
    assert len(pending) == 1
    assert pending[0].attempts == 1

    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=True,
    ):
        assert service.process_pending() == 1

    assert session.exec(select(PendingAssetDeletion)).all() == []


def test_asset_deletion_outbox_abandons_after_max_attempts(
    session: Session,
) -> None:
    """Tras MAX_ATTEMPTS la fila deja de reintentarse (evita bloqueo de cabeza)."""
    from unittest.mock import patch

    from sqlmodel import select

    from app.core.storage.asset_deletion import MAX_ATTEMPTS, AssetDeletionService
    from app.models.pending_asset_deletion import PendingAssetDeletion

    service = AssetDeletionService(session)
    assert service.enqueue(["uyuni/test/abandon"], reason="test") == 1
    session.commit()

    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=False,
    ):
        for _ in range(MAX_ATTEMPTS):
            service.process_pending()

    pending = session.exec(select(PendingAssetDeletion)).all()
    assert len(pending) == 1
    assert pending[0].attempts == MAX_ATTEMPTS

    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image"
    ) as mock_delete:
        assert service.process_pending() == 0
        mock_delete.assert_not_called()


def test_product_master_update_rolls_back_when_link_creation_fails(
    session: Session,
) -> None:
    from unittest.mock import patch

    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=1000,
            name="Ficha Original",
            official_price=30.0,
            minimum_price=10.0,
            published_price=20.0,
        )
    )
    session.commit()

    with patch.object(
        ProductMasterService,
        "add_external_link",
        side_effect=RuntimeError("link failed"),
    ):
        with pytest.raises(RuntimeError):
            ProductMasterService(session).update(
                master.id,
                {
                    "name": "Ficha Modificada",
                    "external_info_url": "https://example.com/referencia",
                },
            )

    session.expire_all()
    reloaded = ProductMasterService(session).get_by_id(master.id)
    assert reloaded is not None
    assert reloaded.name == "Ficha Original"


def _make_sellable_product(session: Session, *, item_number: int) -> Product:
    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=item_number,
            name=f"Producto P0 {item_number}",
            official_price=120.0,
            minimum_price=50.0,
            published_price=120.0,
        )
    )
    return ProductService(session).create(
        Product(
            master_product_id=master.id,
            cost_price=40.0,
            initial_quantity=3,
        )
    )


def _commit_sellable_product(session: Session, *, item_number: int) -> Product:
    product = _make_sellable_product(session, item_number=item_number)
    session.commit()
    return product


def test_sale_number_is_always_server_assigned(session: Session):
    product = _make_sellable_product(session, item_number=9001)
    service = SaleService(session)

    data = SaleCreate.model_validate(
        {
            "customer_name": "Cliente Manipulador",
            "sale_number": 999_999,
            "items": [
                {
                    "product_id": str(product.id),
                    "quantity": 1,
                    "unit_price": 100.0,
                }
            ],
        }
    )

    assert not hasattr(data, "sale_number")

    sale = service.create(data)

    assert sale.sale_number == 1
    assert sale.sale_number != 999_999


def test_create_retries_on_sale_number_collision(
    session: Session, monkeypatch: pytest.MonkeyPatch
):
    product = _make_sellable_product(session, item_number=9002)
    service = SaleService(session)

    session.add(Sale(sale_number=7, customer_name="Venta Existente"))
    session.commit()

    numbers = iter([7, 8])
    monkeypatch.setattr(service, "get_next_sale_number", lambda: next(numbers))

    sale = service.create(
        SaleCreate(
            customer_name="Cliente Reintento",
            items=[
                SaleItemCreate(
                    product_id=product.id,
                    quantity=1,
                    unit_price=100.0,
                )
            ],
        )
    )

    assert sale.sale_number == 8


def test_create_rolls_back_on_late_failure(
    session: Session, monkeypatch: pytest.MonkeyPatch
):
    product = _commit_sellable_product(session, item_number=9003)
    service = SaleService(session)

    def _fail_sync(*args, **kwargs):
        raise RuntimeError("fallo tardío simulado")

    monkeypatch.setattr(service, "_sync_affected_batches_and_rounds", _fail_sync)

    with pytest.raises(RuntimeError):
        service.create(
            SaleCreate(
                customer_name="Cliente Rollback",
                items=[
                    SaleItemCreate(
                        product_id=product.id,
                        quantity=2,
                        unit_price=100.0,
                    )
                ],
            )
        )

    session.expire_all()
    reloaded = session.get(Product, product.id)
    assert reloaded is not None
    assert reloaded.sold_quantity == 0
    assert reloaded.available_quantity == 3
    assert session.exec(select(Sale)).first() is None


def test_update_rolls_back_items_and_stock_on_late_failure(
    session: Session, monkeypatch: pytest.MonkeyPatch
):
    product = _commit_sellable_product(session, item_number=9004)
    service = SaleService(session)

    sale = service.create(
        SaleCreate(
            customer_name="Cliente Update",
            items=[
                SaleItemCreate(
                    product_id=product.id,
                    quantity=1,
                    unit_price=100.0,
                )
            ],
        )
    )
    session.commit()
    original_item_ids = {item.id for item in sale.items}

    def _fail_sync(*args, **kwargs):
        raise RuntimeError("fallo tardío simulado")

    monkeypatch.setattr(service, "_sync_affected_batches_and_rounds", _fail_sync)

    with pytest.raises(RuntimeError):
        service.update(
            sale.id,
            SaleUpdate(
                items=[
                    SaleItemCreate(
                        product_id=product.id,
                        quantity=2,
                        unit_price=100.0,
                    )
                ]
            ).model_dump(exclude_unset=True),
        )

    session.expire_all()
    reloaded_sale = session.get(Sale, sale.id)
    reloaded_product = session.get(Product, product.id)
    assert reloaded_sale is not None
    assert reloaded_product is not None
    assert reloaded_product.sold_quantity == 1
    assert reloaded_product.available_quantity == 2
    assert {item.id for item in reloaded_sale.items} == original_item_ids
    assert reloaded_sale.total_collected == 100.0


def test_create_sale_loads_catalog_in_constant_queries(
    session: Session, monkeypatch: pytest.MonkeyPatch
):
    """P1: el catálogo se carga en lote (sin N+1) sin importar el nº de ítems."""
    batch = BatchService(session).create(
        Batch(
            code="BATCH-N1",
            name="Lote N+1",
            investment_round_id=make_round(session).id,
            purchase_price=500.0,
            freight_cost=0.0,
            initial_items_count=10,
            merma_items_count=0,
        )
    )

    product_service = ProductService(session)
    products = []
    for index in range(5):
        master = make_master(
            session,
            9100 + index,
            f"Producto N+1 {index}",
            official_price=120.0,
            minimum_price=50.0,
        )
        products.append(
            product_service.create(
                Product(
                    master_product_id=master.id,
                    batch_id=batch.id,
                    initial_quantity=2,
                )
            )
        )

    service = SaleService(session)
    monkeypatch.setattr(
        service, "_sync_affected_batches_and_rounds", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(service, "_reload_sale", lambda sale: sale)
    product_ids = [product.id for product in products]
    session.expire_all()

    statements: list[str] = []
    engine = session.get_bind()

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        service.create(
            SaleCreate(
                customer_name="Cliente N+1",
                items=[
                    SaleItemCreate(product_id=product_id, quantity=1, unit_price=100.0)
                    for product_id in product_ids
                ],
            )
        )
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    product_selects = [
        s
        for s in statements
        if "commerce_product" in s and "commerce_product_master" not in s
    ]
    master_selects = [s for s in statements if "commerce_product_master" in s]
    batch_selects = [s for s in statements if "commerce_batch" in s]

    assert len(product_selects) <= 2, product_selects
    assert len(master_selects) <= 2, master_selects
    assert len(batch_selects) <= 2, batch_selects


def test_get_sale_loads_relations_in_constant_queries(session: Session):
    """P1b: el detalle de venta precarga ítems/productos/fichas/canal (sin N+1)."""
    service = SaleService(session)
    products = [
        _make_sellable_product(session, item_number=9300 + index) for index in range(5)
    ]
    sale = service.create(
        SaleCreate(
            customer_name="Cliente Detalle N+1",
            items=[
                SaleItemCreate(product_id=product.id, quantity=1, unit_price=100.0)
                for product in products
            ],
        )
    )
    sale_id = sale.id
    session.expire_all()

    statements: list[str] = []
    engine = session.get_bind()

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        loaded = service.get_by_id(sale_id)
        assert loaded is not None
        for item in loaded.items:
            _ = (
                item.product_name,
                item.item_number,
                item.code,
                item.variant_name,
                item.batch_id,
                item.batch_code,
                item.batch_name,
                item.batch_costing_method,
            )
        _ = loaded.channel_name
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    product_selects = [
        s
        for s in statements
        if "commerce_product" in s and "commerce_product_master" not in s
    ]
    master_selects = [s for s in statements if "commerce_product_master" in s]
    item_selects = [s for s in statements if "commerce_sale_item" in s]
    batch_selects = [s for s in statements if "commerce_batch" in s]

    assert len(product_selects) <= 2, product_selects
    assert len(master_selects) <= 2, master_selects
    assert len(item_selects) <= 2, item_selects
    assert len(batch_selects) <= 2, batch_selects


def test_available_products_load_catalog_in_constant_queries(session: Session):
    """P1b: el catálogo POS precarga ficha, imágenes y lote (sin N+1)."""
    for index in range(5):
        _make_sellable_product(session, item_number=9310 + index)

    service = SaleService(session)
    session.expire_all()

    statements: list[str] = []
    engine = session.get_bind()

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        result = service.get_available_products(limit=10)
        assert len(result) >= 5
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    master_selects = [s for s in statements if "commerce_product_master" in s]
    image_selects = [s for s in statements if "commerce_product_master_image" in s]

    assert len(master_selects) <= 3, master_selects
    assert len(image_selects) <= 2, image_selects


def test_update_uses_row_lock(session: Session, monkeypatch: pytest.MonkeyPatch):
    """P3: `update` debe tomar la fila con bloqueo para evitar lost updates."""
    product = _make_sellable_product(session, item_number=9401)
    service = SaleService(session)
    sale = service.create(
        SaleCreate(
            customer_name="Cliente Lock",
            items=[SaleItemCreate(product_id=product.id, quantity=1, unit_price=100.0)],
        )
    )

    locked_ids: list[uuid.UUID] = []
    original = service.repository.get_by_id_for_update

    def _spy(sale_id: uuid.UUID):
        locked_ids.append(sale_id)
        return original(sale_id)

    monkeypatch.setattr(service.repository, "get_by_id_for_update", _spy)

    updated = service.update(sale.id, {"customer_name": "Cliente Actualizado"})

    assert updated is not None
    assert updated.customer_name == "Cliente Actualizado"
    assert locked_ids == [sale.id]


def test_product_delete_shrinks_synced_batch_counts(session: Session):
    """Al borrar productos de una caja sincronizada, sus conteos deben bajar a 0."""
    batch_service = BatchService(session)
    product_service = ProductService(session)
    rnd = make_round(session)

    batch = batch_service.create(
        Batch(
            code="LOT-DEL-SYNC",
            name="Caja Borrado Sync",
            investment_round_id=rnd.id,
            purchase_price=500.0,
            initial_items_count=0,
        )
    )
    master = make_master(session, 9410, "Item Borrable")
    prod = product_service.create(
        Product(master_product_id=master.id, batch_id=batch.id, initial_quantity=1)
    )

    after_add = batch_service.get_by_id(batch.id)
    assert after_add is not None
    assert after_add.initial_items_count == 1
    assert after_add.sellable_items_count == 1
    assert after_add.unit_cost == 500.0

    assert product_service.delete(prod.id) is True

    after_delete = batch_service.get_by_id(batch.id)
    assert after_delete is not None
    assert after_delete.initial_items_count == 0
    assert after_delete.sellable_items_count == 0
    assert after_delete.unit_cost == 0.0


def test_product_batch_transfer_updates_source_and_target_batches(session: Session):
    """Mover un producto entre lotes descuenta origen, suma destino y limpia costo."""
    batch_service = BatchService(session)
    product_service = ProductService(session)
    rnd = make_round(session)

    batch_a = batch_service.create(
        Batch(
            code="LOT-SRC-A",
            name="Lote Origen",
            investment_round_id=rnd.id,
            purchase_price=200.0,
            initial_items_count=0,
        )
    )
    batch_b = batch_service.create(
        Batch(
            code="LOT-DST-B",
            name="Lote Destino",
            investment_round_id=rnd.id,
            purchase_price=600.0,
            initial_items_count=0,
        )
    )

    m1 = make_master(session, 9411, "Item Fijo A")
    m2 = make_master(session, 9412, "Item Movido")
    m3 = make_master(session, 9413, "Item Fijo B")

    product_service.create(
        Product(master_product_id=m1.id, batch_id=batch_a.id, initial_quantity=1)
    )
    p_moved = product_service.create(
        Product(
            master_product_id=m2.id,
            batch_id=batch_a.id,
            initial_quantity=1,
            cost_price=100.0,
        )
    )
    product_service.create(
        Product(master_product_id=m3.id, batch_id=batch_b.id, initial_quantity=1)
    )

    assert batch_service.get_by_id(batch_a.id).initial_items_count == 2
    assert batch_service.get_by_id(batch_b.id).initial_items_count == 1

    updated = product_service.update(p_moved.id, {"batch_id": batch_b.id})
    assert updated is not None
    assert updated.batch_id == batch_b.id
    assert updated.cost_price is None

    a_after = batch_service.get_by_id(batch_a.id)
    b_after = batch_service.get_by_id(batch_b.id)
    assert a_after is not None and b_after is not None
    assert a_after.initial_items_count == 1
    assert a_after.sellable_items_count == 1
    assert a_after.unit_cost == 200.0
    assert b_after.initial_items_count == 2
    assert b_after.sellable_items_count == 2
    assert b_after.unit_cost == 300.0


def test_product_master_stock_status_and_reviewed_filters(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Filtra /product-masters/ y /count por stock_status e is_reviewed."""
    master_service = ProductMasterService(session)
    product_service = ProductService(session)

    m_in_stock = master_service.create(
        ProductMaster(item_number=9501, name="Con Stock Uno", is_reviewed=True)
    )
    m_multi_batch = master_service.create(
        ProductMaster(item_number=9502, name="Con Stock Mixto", is_reviewed=False)
    )
    m_sold_out = master_service.create(
        ProductMaster(item_number=9503, name="Agotado Vendido", is_reviewed=True)
    )
    m_no_inventory = master_service.create(
        ProductMaster(item_number=9504, name="Sin Inventario", is_reviewed=False)
    )

    product_service.create(
        Product(master_product_id=m_in_stock.id, initial_quantity=3, sold_quantity=1)
    )
    # Un lote agotado + un lote con stock => suma disponible > 0 (in_stock)
    product_service.create(
        Product(master_product_id=m_multi_batch.id, initial_quantity=1, sold_quantity=1)
    )
    product_service.create(
        Product(master_product_id=m_multi_batch.id, initial_quantity=2, sold_quantity=0)
    )
    # Solo lote agotado => suma disponible == 0 (out_of_stock)
    product_service.create(
        Product(master_product_id=m_sold_out.id, initial_quantity=1, sold_quantity=1)
    )

    res_in = client.get(
        "/api/commerce/product-masters/",
        params={
            "offset": 0,
            "limit": 15,
            "sort_by": "item_number",
            "sort_order": "desc",
            "stock_status": "in_stock",
        },
        headers=superuser_token_headers,
    )
    assert res_in.status_code == 200
    assert [m["id"] for m in res_in.json()] == [
        str(m_multi_batch.id),
        str(m_in_stock.id),
    ]
    assert all(m["total_available_stock"] > 0 for m in res_in.json())

    res_in_count = client.get(
        "/api/commerce/product-masters/count",
        params={"stock_status": "in_stock"},
        headers=superuser_token_headers,
    )
    assert res_in_count.status_code == 200
    assert res_in_count.json()["total"] == 2

    res_out = client.get(
        "/api/commerce/product-masters/",
        params={
            "sort_by": "item_number",
            "sort_order": "asc",
            "stock_status": "out_of_stock",
        },
        headers=superuser_token_headers,
    )
    assert res_out.status_code == 200
    assert [m["id"] for m in res_out.json()] == [
        str(m_sold_out.id),
        str(m_no_inventory.id),
    ]
    assert all(m["total_available_stock"] == 0 for m in res_out.json())

    res_out_count = client.get(
        "/api/commerce/product-masters/count",
        params={"stock_status": "out_of_stock"},
        headers=superuser_token_headers,
    )
    assert res_out_count.status_code == 200
    assert res_out_count.json()["total"] == 2

    res_rev = client.get(
        "/api/commerce/product-masters/",
        params={"stock_status": "in_stock", "is_reviewed": "true"},
        headers=superuser_token_headers,
    )
    assert res_rev.status_code == 200
    assert [m["id"] for m in res_rev.json()] == [str(m_in_stock.id)]

    res_empty = client.get(
        "/api/commerce/product-masters/count",
        params={"stock_status": ""},
        headers=superuser_token_headers,
    )
    assert res_empty.status_code == 200
    assert res_empty.json()["total"] == 4

    res_invalid = client.get(
        "/api/commerce/product-masters/",
        params={"stock_status": "invalid_value"},
        headers=superuser_token_headers,
    )
    assert res_invalid.status_code == 422


def test_product_stock_status_category_and_storage_location_filters(
    session: Session, client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """Filtra /products/ y /count por stock, categoría y ubicación física."""
    from app.modules.commerce.categories.models import Category
    from app.modules.commerce.categories.service import CategoryService
    from app.modules.commerce.storage_locations.models import StorageLocation
    from app.modules.commerce.storage_locations.service import StorageLocationService

    cat_a = CategoryService(session).create(
        Category(code="CAT-PROD-A", name="Cat Prod A")
    )
    cat_b = CategoryService(session).create(
        Category(code="CAT-PROD-B", name="Cat Prod B")
    )
    loc_a = StorageLocationService(session).create(
        StorageLocation(code="EST-PA", name="Estante PA")
    )
    loc_b = StorageLocationService(session).create(
        StorageLocation(code="EST-PB", name="Estante PB")
    )

    master_service = ProductMasterService(session)
    product_service = ProductService(session)

    m_a = master_service.create(
        ProductMaster(
            item_number=9601,
            name="Prod Cat A Loc A",
            category_id=cat_a.id,
            storage_location_id=loc_a.id,
        )
    )
    m_b = master_service.create(
        ProductMaster(
            item_number=9602,
            name="Prod Cat B Loc B",
            category_id=cat_b.id,
            storage_location_id=loc_b.id,
        )
    )

    p_in_stock = product_service.create(
        Product(
            master_product_id=m_a.id,
            initial_quantity=3,
            sold_quantity=1,
            is_reviewed=True,
        )
    )
    p_sold_out = product_service.create(
        Product(
            master_product_id=m_b.id,
            initial_quantity=1,
            sold_quantity=1,
            is_reviewed=False,
        )
    )
    p_scrapped = product_service.create(
        Product(
            master_product_id=m_a.id,
            initial_quantity=1,
            merma_quantity=1,
            is_reviewed=False,
        )
    )

    res_in = client.get(
        "/api/commerce/products/",
        params={"stock_status": "in_stock"},
        headers=superuser_token_headers,
    )
    assert res_in.status_code == 200
    assert [p["id"] for p in res_in.json()] == [str(p_in_stock.id)]

    res_in_count = client.get(
        "/api/commerce/products/count",
        params={"stock_status": "in_stock"},
        headers=superuser_token_headers,
    )
    assert res_in_count.status_code == 200
    assert res_in_count.json()["total"] == 1

    res_out = client.get(
        "/api/commerce/products/",
        params={"stock_status": "out_of_stock"},
        headers=superuser_token_headers,
    )
    assert res_out.status_code == 200
    assert {p["id"] for p in res_out.json()} == {str(p_sold_out.id), str(p_scrapped.id)}

    res_loc = client.get(
        "/api/commerce/products/",
        params={"storage_location_id": str(loc_a.id), "stock_status": "out_of_stock"},
        headers=superuser_token_headers,
    )
    assert res_loc.status_code == 200
    assert [p["id"] for p in res_loc.json()] == [str(p_scrapped.id)]

    res_cat_loc_count = client.get(
        "/api/commerce/products/count",
        params={"category_id": str(cat_b.id), "storage_location_id": str(loc_b.id)},
        headers=superuser_token_headers,
    )
    assert res_cat_loc_count.status_code == 200
    assert res_cat_loc_count.json()["total"] == 1

    res_invalid = client.get(
        "/api/commerce/products/",
        params={"stock_status": "invalid_value"},
        headers=superuser_token_headers,
    )
    assert res_invalid.status_code == 422


def test_weighted_retail_merma_reprorates_instead_of_flattening_sales(
    session: Session,
) -> None:
    """Marcar merma en WEIGHTED_RETAIL prorrateado debe re-prorratear ventas."""
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    batch = batch_service.create(
        Batch(
            code="BOX-MERMA-WEIGHTED",
            name="Caja Amazon Prorrateada",
            investment_round_id=make_round(session).id,
            costing_method="WEIGHTED_RETAIL",
            purchase_price=120.0,
            freight_cost=0.0,
        )
    )
    m_lamp = make_master(
        session, 9601, "Lámpara Barata", published_price=30.0, minimum_price=20.0
    )
    m_purifier = make_master(
        session, 9602, "Purificador Merma", published_price=60.0, minimum_price=40.0
    )
    m_exp = make_master(
        session, 9603, "Equipo Caro", published_price=150.0, minimum_price=100.0
    )

    p_lamp = product_service.create(
        Product(master_product_id=m_lamp.id, batch_id=batch.id, initial_quantity=1)
    )
    p_purifier = product_service.create(
        Product(master_product_id=m_purifier.id, batch_id=batch.id, initial_quantity=1)
    )
    p_exp = product_service.create(
        Product(master_product_id=m_exp.id, batch_id=batch.id, initial_quantity=1)
    )

    # Prorrateo inicial: base = 30 + 60 + 150 = 240, factor = 0.5 -> costos 15, 30, 75
    batch_service.allocate_relative_costs(batch.id, basis="published_price")
    sale = sale_service.create(
        SaleCreate(
            customer_name="Cliente Lámpara",
            items=[SaleItemCreate(product_id=p_lamp.id, quantity=1, unit_price=30.0)],
        )
    )
    assert sale.total_cost == 15.0
    assert sale.net_profit == 15.0

    # Marcar merma = 1 en el purificador (1 - 1 = 0 -> SCRAPPED)
    product_service.update(p_purifier.id, {"merma_quantity": 1})

    purifier_after = product_service.get_by_id(p_purifier.id)
    lamp_after = product_service.get_by_id(p_lamp.id)
    exp_after = product_service.get_by_id(p_exp.id)
    batch_after = batch_service.get_by_id(batch.id)
    sale_after = sale_service.get_by_id(sale.id)

    assert purifier_after is not None and purifier_after.status == "SCRAPPED"
    assert purifier_after.cost_price is None
    assert lamp_after is not None and exp_after is not None and batch_after is not None
    assert batch_after.sellable_items_count == 2
    assert batch_after.unit_cost == 60.0  # Promedio simple que NO debe pisar la venta

    # Nuevo prorrateo sobre base 30 + 150 = 180 (factor 120/180 = 2/3) -> 20 y 100
    assert lamp_after.cost_price == 20.0
    assert exp_after.cost_price == 100.0
    assert sale_after is not None
    assert sale_after.items[0].unit_cost == 20.0
    assert sale_after.items[0].net_margin == 10.0
    assert sale_after.total_cost == 20.0
    assert sale_after.net_profit == 10.0


def test_specific_item_recalculate_preserves_item_costs_on_sales(
    session: Session,
) -> None:
    """En lotes SPECIFIC_ITEM, agregar ítems no debe pisar ventas con el promedio."""
    batch_service = BatchService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    batch = batch_service.create(
        Batch(
            code="BOX-SPEC-RECALC",
            name="Lote Específico",
            investment_round_id=make_round(session).id,
            costing_method="SPECIFIC_ITEM",
            purchase_price=0.0,
            freight_cost=0.0,
        )
    )
    m1 = make_master(
        session, 9604, "Ítem Barato", published_price=40.0, minimum_price=30.0
    )
    m2 = make_master(
        session, 9605, "Ítem Costoso", published_price=300.0, minimum_price=250.0
    )

    p1 = product_service.create(
        Product(
            master_product_id=m1.id,
            batch_id=batch.id,
            initial_quantity=1,
            cost_price=20.0,
        )
    )
    sale = sale_service.create(
        SaleCreate(
            customer_name="Cliente Específico",
            items=[SaleItemCreate(product_id=p1.id, quantity=1, unit_price=40.0)],
        )
    )
    assert sale.total_cost == 20.0

    product_service.create(
        Product(
            master_product_id=m2.id,
            batch_id=batch.id,
            initial_quantity=1,
            cost_price=200.0,
        )
    )

    sale_after = sale_service.get_by_id(sale.id)
    assert sale_after is not None
    assert sale_after.items[0].unit_cost == 20.0
    assert sale_after.items[0].net_margin == 20.0
    assert sale_after.total_cost == 20.0
    assert sale_after.net_profit == 20.0


def test_specific_item_product_direct_purchase_fields_api_and_prorated_guard(
    session: Session, client: TestClient, superuser_token_headers: dict
) -> None:
    """SPECIFIC_ITEM persiste procedencia y fecha; los prorrateados la limpian."""
    batch_service = BatchService(session)
    round_obj = make_round(session)

    batch_reventa = batch_service.create(
        Batch(
            code="REVENTA-TEST-01",
            name="Reventa de Productos",
            investment_round_id=round_obj.id,
            costing_method="SPECIFIC_ITEM",
            provider="Varios",
        )
    )
    batch_amazon = batch_service.create(
        Batch(
            code="AMZ-TEST-01",
            name="Amazon Prorrateado",
            investment_round_id=round_obj.id,
            costing_method="WEIGHTED_RETAIL",
            purchase_price=500.0,
        )
    )
    master = make_master(
        session, 9606, "Enchufe Inteligente", published_price=110.0, minimum_price=90.0
    )

    # 1. Crear producto en SPECIFIC_ITEM con datos de vendedor y fecha específica
    res_create = client.post(
        "/api/commerce/products/",
        headers=superuser_token_headers,
        json={
            "master_product_id": str(master.id),
            "batch_id": str(batch_reventa.id),
            "cost_price": 55.0,
            "purchase_date": "2026-11-18",
            "supplier_name": "  Juan Pérez Quispe  ",
            "supplier_phone": " 71234567 ",
        },
    )
    assert res_create.status_code == 200
    created = res_create.json()
    assert created["purchase_date"] == "2026-11-18"
    assert created["supplier_name"] == "Juan Pérez Quispe"
    assert created["supplier_phone"] == "71234567"

    # 2. Buscar por nombre y teléfono del vendedor y filtrar por rango de fecha
    res_search_name = client.get(
        "/api/commerce/products/?search=Perez",
        headers=superuser_token_headers,
    )
    assert res_search_name.status_code == 200
    assert [item["id"] for item in res_search_name.json()] == [created["id"]]

    res_search_phone = client.get(
        "/api/commerce/products/?search=71234567",
        headers=superuser_token_headers,
    )
    assert res_search_phone.status_code == 200
    assert [item["id"] for item in res_search_phone.json()] == [created["id"]]

    res_date_filter = client.get(
        "/api/commerce/products/?purchase_date_from=2026-11-18&purchase_date_to=2026-11-18",
        headers=superuser_token_headers,
    )
    assert res_date_filter.status_code == 200
    assert [item["id"] for item in res_date_filter.json()] == [created["id"]]

    # 3. Actualizar campos en SPECIFIC_ITEM
    res_update = client.put(
        f"/api/commerce/products/{created['id']}",
        headers=superuser_token_headers,
        json={
            "purchase_date": "2026-11-20",
            "supplier_name": "María Mamani",
            "supplier_phone": "",
        },
    )
    assert res_update.status_code == 200
    updated = res_update.json()
    assert updated["purchase_date"] == "2026-11-20"
    assert updated["supplier_name"] == "María Mamani"
    assert updated["supplier_phone"] is None

    # 4. Mover producto a caja prorrateada limpia automáticamente procedencia directa
    res_move = client.put(
        f"/api/commerce/products/{created['id']}",
        headers=superuser_token_headers,
        json={"batch_id": str(batch_amazon.id)},
    )
    assert res_move.status_code == 200
    moved = res_move.json()
    assert moved["purchase_date"] is None
    assert moved["supplier_name"] is None
    assert moved["supplier_phone"] is None

    # 5. Crear directamente en caja prorrateada ignora procedencia directa
    res_prorated = client.post(
        "/api/commerce/products/",
        headers=superuser_token_headers,
        json={
            "master_product_id": str(master.id),
            "batch_id": str(batch_amazon.id),
            "purchase_date": "2026-11-22",
            "supplier_name": "No debe guardarse",
            "supplier_phone": "70000000",
        },
    )
    assert res_prorated.status_code == 200
    prorated = res_prorated.json()
    assert prorated["purchase_date"] is None
    assert prorated["supplier_name"] is None
    assert prorated["supplier_phone"] is None


def test_sales_list_exposes_item_batches_and_filters_without_duplicates(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """Lista de ventas expone batch por ítem y soporta búsqueda/filtros cruzados."""
    round_service = InvestmentRoundService(session)
    batch_service = BatchService(session)
    master_service = ProductMasterService(session)
    product_service = ProductService(session)
    sale_service = SaleService(session)

    inv_round = round_service.create(
        InvestmentRound(name="Ronda Ventas Batch", start_date=date(2026, 12, 1))
    )
    batch_normal = batch_service.create(
        Batch(
            code="AMZ-TEST-01",
            name="Caja Amazon Normal",
            investment_round_id=inv_round.id,
            costing_method="WEIGHTED_RETAIL",
            purchase_price=300.0,
        )
    )
    batch_bazar = batch_service.create(
        Batch(
            code="BAZ-TEST-01",
            name="Bazar Reventa",
            investment_round_id=inv_round.id,
            costing_method="SPECIFIC_ITEM",
        )
    )

    m_lamp = master_service.create(
        ProductMaster(
            item_number=9410,
            code="LAMP-PRO",
            name="Lámpara Galaxia",
            official_price=180.0,
            minimum_price=100.0,
        )
    )
    m_cam = master_service.create(
        ProductMaster(
            item_number=9411,
            code="CAM-WIFI",
            name="Cámara Seguridad WiFi",
            official_price=220.0,
            minimum_price=120.0,
        )
    )

    p_lamp = product_service.create(
        Product(
            master_product_id=m_lamp.id,
            batch_id=batch_normal.id,
            variant_name="Astronauta",
            cost_price=60.0,
            initial_quantity=5,
        )
    )
    p_cam_bazar = product_service.create(
        Product(
            master_product_id=m_cam.id,
            batch_id=batch_bazar.id,
            variant_name="Doble Lente",
            cost_price=80.0,
            initial_quantity=5,
        )
    )

    # Venta mixta: 2 ítems de 2 batches distintos (normal + bazar)
    sale_mixed = sale_service.create(
        SaleCreate(
            customer_name="Lucía Mixta",
            customer_phone="78901234",
            items=[
                SaleItemCreate(product_id=p_lamp.id, quantity=2, unit_price=130.0),
                SaleItemCreate(product_id=p_cam_bazar.id, quantity=1, unit_price=150.0),
            ],
        )
    )
    # Venta solo del lote normal
    sale_normal_only = sale_service.create(
        SaleCreate(
            customer_name="Pedro Solo Normal",
            customer_phone="71112233",
            items=[
                SaleItemCreate(product_id=p_lamp.id, quantity=1, unit_price=130.0),
            ],
        )
    )

    # 1. GET /sales/ devuelve metadata de batch en cada SaleItemRead
    res_list = client.get(
        "/api/commerce/sales/?search=Lucia",
        headers=superuser_token_headers,
    )
    assert res_list.status_code == 200
    data = res_list.json()
    assert len(data) == 1
    assert data[0]["id"] == str(sale_mixed.id)
    assert data[0]["total_cost"] == 200.0  # (60*2) + 80
    items_by_prod = {it["product_id"]: it for it in data[0]["items"]}
    assert items_by_prod[str(p_lamp.id)]["batch_id"] == str(batch_normal.id)
    assert items_by_prod[str(p_lamp.id)]["batch_code"] == "AMZ-TEST-01"
    assert items_by_prod[str(p_lamp.id)]["batch_name"] == "Caja Amazon Normal"
    assert items_by_prod[str(p_lamp.id)]["batch_costing_method"] == "WEIGHTED_RETAIL"
    assert items_by_prod[str(p_cam_bazar.id)]["batch_id"] == str(batch_bazar.id)
    assert items_by_prod[str(p_cam_bazar.id)]["batch_code"] == "BAZ-TEST-01"
    assert items_by_prod[str(p_cam_bazar.id)]["batch_costing_method"] == "SPECIFIC_ITEM"

    # 2. Búsqueda por producto (sin duplicar la venta mixta) y por teléfono
    res_prod_search = client.get(
        "/api/commerce/sales/?search=Lampara",
        headers=superuser_token_headers,
    )
    assert res_prod_search.status_code == 200
    found_ids = [s["id"] for s in res_prod_search.json()]
    assert str(sale_mixed.id) in found_ids
    assert str(sale_normal_only.id) in found_ids
    assert len(found_ids) == len(set(found_ids))

    res_count_cam = client.get(
        "/api/commerce/sales/count?search=CAM-WIFI",
        headers=superuser_token_headers,
    )
    assert res_count_cam.status_code == 200
    assert res_count_cam.json()["total"] == 1

    res_phone = client.get(
        "/api/commerce/sales/?search=78901234",
        headers=superuser_token_headers,
    )
    assert res_phone.status_code == 200
    assert [s["id"] for s in res_phone.json()] == [str(sale_mixed.id)]

    # 3. Búsqueda por código/nombre de batch
    res_batch_search = client.get(
        "/api/commerce/sales/?search=BAZ-TEST-01",
        headers=superuser_token_headers,
    )
    assert res_batch_search.status_code == 200
    assert [s["id"] for s in res_batch_search.json()] == [str(sale_mixed.id)]

    # 4. Filtros estructurados por batch_id y costing_method (listado + count)
    res_batch_filter = client.get(
        f"/api/commerce/sales/?batch_id={batch_bazar.id}",
        headers=superuser_token_headers,
    )
    assert res_batch_filter.status_code == 200
    assert [s["id"] for s in res_batch_filter.json()] == [str(sale_mixed.id)]

    res_method_filter = client.get(
        "/api/commerce/sales/?costing_method=SPECIFIC_ITEM",
        headers=superuser_token_headers,
    )
    assert res_method_filter.status_code == 200
    assert [s["id"] for s in res_method_filter.json()] == [str(sale_mixed.id)]

    res_method_count = client.get(
        "/api/commerce/sales/count?costing_method=SPECIFIC_ITEM",
        headers=superuser_token_headers,
    )
    assert res_method_count.status_code == 200
    assert res_method_count.json()["total"] == 1
