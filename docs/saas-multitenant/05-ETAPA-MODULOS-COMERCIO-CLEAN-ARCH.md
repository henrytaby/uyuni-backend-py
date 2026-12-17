# Etapa 5: Adaptación de Módulos de Negocio (`commerce`, `core`, `tasks`) y Clean Architecture

> **Objetivo**: Adaptar los dominios productivos actuales al modelo multi-tenant, reforzar principios **SOLID / Clean Architecture** donde aporta valor real (reglas de negocio complejas) y asegurar que Copiloto IA, Medios, Catálogos Públicos y ETLs operen aislados por empresa.  
> **Dependencias**: Etapas 1 a 4.

---

## 1. Revisión Módulo por Módulo

### 1.1 `commerce/sales` (Ventas Atómicas y Folios por Tenant)
- **Problema actual**: `SaleNumberSequence` (`commerce_sale_number_sequence`) tiene `name` como PK única global (`models.py`), y `Sale.sale_number` es único global.
- **Cambio SaaS**:
  - `SaleNumberSequence` pasa a PK compuesta `(tenant_id, name)`. Cada emprendimiento arranca su correlativo en `#1` (mientras el `Tenant #1` conserva su contador actual).
  - La venta atómica sigue validando en la misma transacción:
    1. Que el producto pertenezca al `tenant_id` activo (garantizado por Capa 1 + RLS).
    2. Regla de **Tri-Precio** (`published_price`, `minimum_price`, `official_price`) y bloqueo de venta bajo `minimum_price` salvo autorización explícita.
    3. Cambio de estado del producto a vendido (`SOLD_OUT` / `vendido`) y cálculo de caja (`amount_tendered`, `change_given`).
  - **Desacoplamiento (Event-Driven interno)**: Al confirmar la venta, emitir `SaleCompletedEvent(tenant_id, sale_id, items)` para tareas secundarias (ej. notificaciones, actualización de métricas o cierre de reservas) sin inflar `SalesService`.

### 1.2 `commerce/batches`, `rounds`, `product_masters`, `products`, `categories`, `channels`, `storage_locations`
- **Aislamiento**: Todos heredan `TenantMixin` y usan repositorios basados en `BaseRepository[T]`.
- **Validaciones Cross-Tenant en FKs**:
  - Aunque PostgreSQL RLS bloquea leer/escribir filas ajenas, en servicios validar explícitamente cuando una entidad referencia otra (ej. asignar `batch_id`, `category_id`, `channel_id`, `storage_location_id` o `round_id`) que existan en el mismo tenant, devolviendo `404/400` limpio en lugar de un `IntegrityError` crudo de Postgres.
- **Exposición Pública / Catálogo Web (`is_public`)**:
  - Hoy `product_masters` y sus imágenes/enlaces tienen `is_public`. En SaaS multi-tenant, un endpoint público sin JWT **no tiene `tenant_id` en el token**.
  - **Solución segura**: Exponer rutas públicas explícitas bajo `/api/public/{tenant_slug}/catalog` (decoradas con bypass controlado de JWT pero estableciendo `tenant_id` resuelto únicamente desde `tenant_slug` activo y **solo lectura** de ítems `is_public = True` e `is_active = True`).

### 1.3 `commerce/assistant` (Copiloto Comercial IA Multi-Tenant)
- **Aislamiento estricto**:
  - El pool de 35 candidatos + expansión de sinónimos debe consultar **únicamente productos del `tenant_id` autenticado** (nunca mezclar precios ni stock de otro emprendimiento en el prompt del LLM).
  - Personalizar el prompt del sistema con `tenant.name` y `tenant.settings.currency` (moneda/país del emprendimiento).
- **Gobernanza SaaS**:
  - Protegido por `require_plan_module("assistant_ai")`.
  - Contador de consumo mensual por tenant (`QuotaService.check_ai_quota`), útil tanto para evitar abuso de tus API keys de Groq/Mistral/Gemini como para monetizar planes Pro.

### 1.4 `core/media` (Cloudinary / Almacenamiento por Tenant)
- **Organización de archivos**: Subir a carpeta aislada `uyuni/{tenant_id}/{entity}/...` en Cloudinary (o prefijo S3/R2 en el futuro).
- **Control de cuota**: Registrar tamaño en bytes (`file_size_bytes`) de cada imagen subida (en `commerce_product_master_image` o tabla `media_asset`) para hacer cumplir `Plan.storage_limit_mb` antes de subir.
- **Outbox de borrado (`pending_asset_deletion`)**: Ya tienes esta tabla; agregarle `tenant_id` para auditoría y procesamiento en worker (Etapa 6).

### 1.5 `core/catalogs` (Catálogos Dinámicos Bulk)
- Tu `CatalogProvider` y `/api/catalogs/bulk` son una gran ventaja ya construida.
- Asegurar que la sesión inyectada a cada provider sea la `Session` ya scopenada al `tenant_id`, de modo que `GET /api/catalogs/{name}` y `POST /api/catalogs/bulk` devuelvan exclusivamente categorías, canales, ubicaciones y lotes del emprendimiento actual.
- Si agregas caché de catálogos, la clave debe incluir `tenant_id` (`catalog:{tenant_id}:{name}`).

### 1.6 `tasks` y `scripts/` ETL
- **`tasks`**: Scopear por `tenant_id` y respetar `scope_all` (`OWN` vs `ANY`) para empleados.
- **`scripts/sync_siger.py` y `scripts/sync_sheets_novabox.py`**: Exigir parámetro obligatorio `--tenant-slug` (o `--tenant-id`) para establecer el `TenantContext` antes de ejecutar cualquier upsert, evitando que un script de sincronización corra sin tenant.

---

## 2. Clean Architecture & SOLID Pragmático en `uyuni-backend-py`

Para no caer en la lentitud burocrática ni tampoco en "servicios gigantes acoplados a SQLModel", aplicamos un criterio pragmático por complejidad:

1. **CRUDs simples** (`categories`, `channels`, `storage_locations`, `tasks`):
   - Mantener estructura ligera `routers.py` → `service.py` → `repository.py` (`BaseRepository[T]`), `schemas.py`, `models.py`.
2. **Módulos con reglas de dominio críticas** (`sales`, `batches`, `rounds`, `assistant`, `tenancy/subscriptions`):
   - **Dependency Inversion (DIP)**: Definir interfaces (`typing.Protocol`) para dependencias externas (proveedores IA, pasarelas de pago, almacenamiento de archivos, envío de emails) y puertos de repositorio cuando haya cálculos complejos.
   - **Reglas de negocio puras sin ORM**: Extraer cálculos (punto de equilibrio de `batches`, validación de tri-precio y margen de `sales`, comparación de planes/prorrateos) a funciones/objetos de dominio puros testables en milisegundos sin base de datos.
   - **Event Bus interno ligero**: Desacoplar reacciones entre módulos (`TenantCreated` → sembrar categorías/canales iniciales; `PlanDowngraded` → invalidar caché; `SaleCompleted` → registrar métricas) en lugar de importar servicios cruzados entre módulos.

---

## 3. Criterios de Aceptación de la Etapa 5

- [ ] Dos emprendimientos registran ventas simultáneas y cada uno tiene su propio correlativo `#1, #2, #3...` sin colisiones.
- [ ] El Copiloto IA de Tenant B solo recomienda productos y precios de Tenant B y respeta la cuota mensual de su Plan.
- [ ] El catálogo público `/api/public/{tenant_slug}/catalog` solo expone ítems públicos de ese `tenant_slug`.
- [ ] `POST /api/catalogs/bulk` devuelve únicamente datos del tenant activo.
- [ ] Toda la suite de `commerce`, `core` y `tasks` pasa en verde contra PostgreSQL real y SQLite.
