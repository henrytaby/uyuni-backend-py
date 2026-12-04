# Progress History (Archived)

> Moved from `progress.md` on 2026-12-04 to keep the always-loaded progress file small.
> Load this file with `@.agents/memory/archive/progress-history.md` only when you need the full change log.

## Completed Milestones (Phases 1-5)

### Phase 1: Core Infrastructure
- [x] FastAPI application setup
- [x] SQLModel database configuration
- [x] Alembic migrations setup
- [x] Environment configuration with Pydantic Settings
- [x] Structured logging with structlog
- [x] Request ID middleware for traceability

### Phase 2: Authentication & Authorization
- [x] JWT-based authentication
- [x] Access/refresh token rotation
- [x] Token revocation on logout (blacklist)
- [x] Account lockout mechanism (5 failed attempts)
- [x] RBAC system with granular permissions
- [x] Permission checking middleware
- [x] Implicit read access for assigned modules
- [x] Superuser bypass for RBAC checks

### Phase 3: Domain Modules
- [x] Commerce module (products, product_masters, batches, sales, live_baskets, investment_rounds, categories, channels)
- [x] Core module (user accounts, roles, permissions, manifests)
- [x] Tasks module (basic CRUD)
- [x] Nested routing architecture
- [x] Dynamic Modular Catalogs with bulk loader (`/api/catalogs/bulk`)
- [x] Depuration of legacy public sector modules (`assets`, `core_staff`, `core_org_unit`, `core_staff_position`)
- [x] Mandatory Singular Table Naming Convention across all 19 database tables

### Phase 4: Audit System
- [x] Audit middleware for request capture (Access logging)
- [x] SQLAlchemy hooks for entity changes (CDC - Change Data Capture)
- [x] Context variables for request tracing
- [x] Audit entry storage
- [x] Cold storage script for archiving old logs

### Phase 5: Code Quality
- [x] Ruff linting configuration
- [x] Mypy type checking
- [x] Custom exception handling
- [x] Repository pattern implementation
- [x] Clean Code principles (SOLID, DRY, KISS)

## Recent Improvements (March 2026)
- [x] Fixed typos in model comments ("Relatoinship" → "Relationship")
- [x] Added complete type hints to auth/utils.py
- [x] Replaced print() with proper structlog logging in audit middleware
- [x] Standardized exception handling (NotFoundException across all routers)
- [x] Added warning comment about create_all() vs Alembic in db.py
- [x] Fixed mypy type errors in repository.py and service.py
- [x] Created Memory Bank documentation

## Recent Improvements (November 2026)

### Audit System Hardening
- [x] Saneamiento y optimización del sistema de auditoría (`audit_log`):
  - Filtro **Zero-Noise**: descarta automáticamente updates sin cambios reales (`changes: null`).
  - Exclusión de entidades internas de sistema (`Module`, `ModuleGroup`, `RoleModule`, `UserLogLogin`, `UserRevokedToken`) en hooks CDC.
  - `ENABLE_ACCESS_AUDIT=False` por defecto para prevenir inflación masiva de backups, delegando tráfico a stdout estructurado.
  - Preservación íntegra de `ContextVars` (usuario, IP, User-Agent) para atribución total de mutaciones transaccionales.
  - Purga controlada de 1,836 registros basura en Local y 322 en VPS PostgreSQL (`172.23.51.247/uyuni_prod`).
- [x] Sincronización completa del catálogo desde Google Sheets (240 fichas maestras, 242 productos, 127 ventas, lotes, canales, categorías) en Local y VPS.
- [x] Actualización de guías de despliegue para Render (SPA rewrites, Brotli, IP extraction) y VPS Ubuntu (Certbot rate limit mitigation, Cloudflare, ZeroSSL).

### Product Masters Hardening
- [x] Optimización y robustecimiento de Fichas Maestras (`commerce_product_master`):
  - Secuencia atómica en PostgreSQL (`commerce_product_master_item_number_seq`) para `item_number`.
  - Inmutabilidad estricta y autogeneración por el backend de `item_number` (cero intervención manual).
  - `code` opcional (`NULL` / código de barras) sin `UNIQUE` global, arquitectura 100% preparada para Multi-Tenancy.
  - Limpieza de datos en Local y VPS: `code = NULL` y `features` con detalle extendido en Markdown.

### AI Commerce Assistant (`app/modules/commerce/assistant/`)
- [x] Arquitectura multi-proveedor con fallback inteligente: Groq (`openai/gpt-oss-120b`) → Mistral (`ministral-8b-latest`) → Gemini (`gemini-3.5-flash`).
- [x] Motor de búsqueda semántica con expansión de sinónimos (`domotica`, `auto`, `celular`, etc.) y filtrado exhaustivo de stop words / verbos de consulta.
- [x] Pool de candidatos ampliado a 35 ítems para consultas por categoría.
- [x] Sincronización 1:1 entre citas en Markdown de la IA y tarjetas interactivas del frontend (`matched_products`).
- [x] Implementación del modelo de Tri-Precio Comercial con cálculo dinámico de margen de regateo y detección de Precio Fijo.
- [x] Integración completa con el drawer interactivo en Angular 21 + PrimeNG 21 (`commerce-assistant-drawer`).
- [x] Suite de 16 pruebas unitarias específicas y 109 pruebas globales pasando al 100%.
- [x] Hook de auto-calibración en el arranque del servidor (`main.py` lifespan) y en scripts ETL.

### Multi-Photo Gallery (`commerce_product_image`)
- [x] Entidad SQLModel `ProductImage` y tabla singular `commerce_product_image`.
  - Campos: `url`, `public_id`, `image_type` (`CATALOG`, `REAL`, `MARKETING`, `BANNER`), `title`, `original_filename`, `file_size_bytes`, `width`, `height`, `format`, `is_cover`, `sort_order`, timestamps.
- [x] Migración Alembic `6843e3c5c10e` aplicada en BD Local y VPS.
- [x] Jerarquía Cloudinary: `uyuni/products/{item_number}/{image_type}/` (ej. `uyuni/products/242/catalog/`).
- [x] Endpoints REST completos:
  - `POST /api/commerce/product-masters/{id}/images` (subida masiva multipart drag & drop de 10+ fotos con validación de tipo y tamaño)
  - `GET /api/commerce/product-masters/{id}/images` (filtrado por `image_type` y `product_id`)
  - `PATCH /api/commerce/product-masters/{id}/images/{image_id}/cover` (definir portada oficial y sincronizar `ProductMaster.cover_image_url`)
  - `PUT /api/commerce/product-masters/{id}/images/reorder` (reordenamiento de galería drag & drop)
  - `PATCH /api/commerce/product-masters/{id}/images/{image_id}` (actualización de título y metadatos)
  - `DELETE /api/commerce/product-masters/{id}/images/{image_id}` (eliminación física en Cloudinary y BD, con reasignación inteligente de portada)
- [x] Suite de pruebas (16 tests en `tests/test_commerce.py`, 85 tests globales, 100% pasando).

### Multi-Portal External Links (`commerce_product_master_external_link`)
- [x] Entidad SQLModel `ProductMasterExternalLink` y tabla singular `commerce_product_master_external_link`.
  - Campos: `product_master_id`, `url`, `portal`, `label`, `is_primary`, `is_public`, `sort_order`, timestamps.
- [x] Migraciones Alembic `d93fce7fce21` (extracción y desdoblamiento de 168 enlaces) y `b3ff00d4f9b4` (renombrado semántico + `is_public` + eliminación de `external_info_url` redundante en `commerce_product_master`) aplicadas en Local y VPS.
- [x] Clasificación automática de portales (`detect_portal`): Amazon (UK, ES, MX, DE, FR, IT, AU, NL, CA, JP), eBay, Alibaba, AliExpress, Walmart, MercadoLibre, YouTube, TikTok y dominios genéricos.
- [x] Visibilidad pública granular: `is_public: bool` distingue enlaces públicos para compradores (Amazon, YouTube) de confidenciales de almacén/compra mayorista (Alibaba, 1688).
- [x] Retrocompatibilidad: `ProductMasterRead.external_info_url` se expone dinámicamente a partir del enlace principal activo.
- [x] Endpoints REST completos:
  - `POST /api/commerce/product-masters/{id}/links`
  - `GET /api/commerce/product-masters/{id}/links?only_public=false`
  - `PATCH /api/commerce/product-masters/{id}/links/{link_id}`
  - `PATCH /api/commerce/product-masters/{id}/links/{link_id}/primary`
  - `PUT /api/commerce/product-masters/{id}/links/reorder`
  - `DELETE /api/commerce/product-masters/{id}/links/{link_id}`
- [x] Suite de pruebas (19 tests en `tests/test_commerce.py`, 88 tests globales, 100% pasando).

### Marketplace Multi-Publication (`link_type: 'MARKETPLACE'` vs `'REFERENCE'`)
- [x] Columna `link_type` añadida a `commerce_product_master_external_link` (`VARCHAR(20)`, indexada, default `'REFERENCE'`).
- [x] Migración Alembic `a91497080946`: migró 78 enlaces existentes de `marketplace_url` a registros `'MARKETPLACE'` con `portal = 'FACEBOOK'`, eliminó `marketplace_url` física de `commerce_product_master`.
- [x] Soporte de múltiples publicaciones simultáneas por producto (cuentas de Liz y Henry) con etiquetas personalizadas, auditoría de autor (`created_by_id`) y fecha de publicación.
- [x] Sincronización automática de `is_published_marketplace = True` al agregar una publicación comercial.
- [x] Exposición dinámica en `ProductMasterRead`: `marketplace_url`, `external_info_url`, `reference_links`, `marketplace_links` y contadores independientes.
- [x] Filtro por tipo en `GET /api/commerce/product-masters/{id}/links?link_type=MARKETPLACE`.
- [x] Cobertura completa de tests (88/88 pasando, Ruff y Mypy en 100% verde).

### Investment Rounds & Batch Costing
- [x] Arquitectura de Rondas de Inversión y Modalidades de Costeo por Lote:
  - Columna `costing_method` en `commerce_batch` con valores: `WEIGHTED_RETAIL`, `SPECIFIC_ITEM`, `FLAT_AVERAGE`.
  - Migración Alembic `b712823239b1` aplicada en Local y Neon PostgreSQL.
  - Costeo Top-Down ponderado (`allocate_relative_costs`) basado en `published_price` con absorción de mermas y reconciliación de centavos.
  - Costeo Bottom-Up (`recalculate_from_products`) para compras bajo demanda, bazar familiar y mayoristas.
  - Auto-sincronización de Rondas de Inversión (`recalculate_round`): `capital_invested = sum(batch.total_cost)` y seguimiento de punto de equilibrio (`IN_RECOVERY` → `NEAR_BREAKEVEN` → `RECOVERED` → `LIQUIDATED`) vinculado a ventas reales.
  - Endpoints: `GET /api/commerce/rounds/{id}/metrics`, `POST /api/commerce/rounds/{id}/recalculate`.
  - Protección de integridad referencial: `InvestmentRoundService.delete` bloquea con `BadRequestException` (HTTP 400) si la ronda tiene lotes vinculados.
  - Soporte de lotes a costo cero / nominal para bazar familiar y artículos propios o en consignación.
  - Cobertura completa de tests (111 tests pasando, Ruff y Mypy en verde).

### Product-Level Pricing & Enriched Inventory
- [x] Adición de `published_price` y `minimum_price` a `commerce_product` mediante migración Alembic `66ad4fe5425b`.
- [x] Herencia automática: nuevo producto físico sin precios propios hereda los de su Ficha Maestra.
- [x] Prellenado y backfill completo de los 242 registros de productos en PostgreSQL local.
- [x] Enriquecimiento integral del esquema de lectura `ProductRead`: `image_url`, `item_number`, `master_code`, `category_name`, `batch_code`, `currency`, `estimated_margin` (`published - cost`), `discount_margin` (`published - minimum`).
- [x] Protección de memoria contra DoS en paginación: `limit = min(max(1, limit), 500)` en `BaseRepository.get_all`.

### Real Warehouse Photos Architecture (`commerce_product_master_image`)
- [x] Columna indexada `is_public: bool` mediante migración Alembic `9f6eb2dc0e9b`.
- [x] Visibilidad granular: por defecto `false` para fotos reales de almacén (`image_type = 'REAL'`), `true` para catálogo (`'CATALOG'`).
- [x] Endpoints REST en `/api/commerce/products/{id}/images`:
  - `GET` (listar fotos reales asociadas al producto físico)
  - `POST` (subida multipart a `uyuni/products/{item_number}/real/` con opción `is_public`)
  - `PATCH /images/{image_id}` (conmutación de `is_public` y metadatos)
  - `DELETE /images/{image_id}` (eliminación física en Cloudinary y BD)
- [x] Cobertura de tests unitarios: `test_product_real_images_service_and_api` en `tests/test_commerce.py` (116/116 tests globales, 100% pasando).
- [x] Actualización del Diccionario de Datos (`02_DATABASE_DICTIONARY.md`), Arquitectura (`01_ARCHITECTURE.md`) y Guía Frontend (`03_FRONTEND_INTEGRATION_GUIDE.md`).

## Architecture Decisions (ADRs)
- **Nested Routing**: Modules use aggregated routers for clean global routing
- **Flat Hierarchy**: Submodules are siblings to avoid excessive depth
- **In-Memory SQLite**: Used for tests to ensure speed and isolation
- **Token Rotation**: Refresh tokens invalidated on every use for security
