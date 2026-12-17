# Etapa 5: Adaptación de Módulos (`commerce`, `core`, `tasks`), Idempotencia POS y Clean Architecture

> **Objetivo**: Adaptar todos los dominios productivos al modelo multi-tenant, proteger `POST /commerce/sales` con **Idempotency-Key (Fix B5)** y **lock explícito de folios**, y consolidar Clean Architecture / SOLID con **Outbox Transaccional** y helper DRY `assert_same_tenant`.  
> **Dependencias**: Etapas 1 a 4.  
> **Alcance aclarado**: Ya no se incluye migración desde hojas de cálculo (`sync_sheets`), pues el negocio ya opera directamente sobre este sistema.

---

## 1. Revisión Módulo por Módulo

### 1.1 `commerce/sales` (Ventas Atómicas, Folios con Lock e Idempotencia POS)
- **Folio secuencial con lock explícito**:
  - `SaleNumberSequence` (`commerce_sale_number_sequence`) usa PK compuesta `(tenant_id, name)`.
  - Al emitir una venta, tomar **`SELECT ... FOR UPDATE`** sobre la fila `(tenant_id, 'sale_number')` (o `pg_advisory_xact_lock`) dentro del UnitOfWork antes de incrementar `last_value` — garantiza que dos cajeros simultáneos del mismo tenant jamás obtengan el mismo `#sale_number`, manteniendo el contador actual del `Tenant #1`.
- **Idempotency-Key en Ventas POS (Fix B5 — adelantado desde Etapa 6)**:
  - Declarar `IDEMPOTENCY_RECORD_TTL_HOURS: int = 24` en `app/core/config.py` y `.env.example`.
  - Crear tabla `idempotency_record` (`id`, `tenant_id` NOT NULL + RLS, `user_id`, `method`, `path`, `idempotency_key`, `request_hash`, `status`, `response_status`, `response_body` JSONB, `expires_at`, `UNIQUE(tenant_id, user_id, method, path, idempotency_key)`).
  - Si `POST /commerce/sales` incluye `Idempotency-Key` (un `SELECT ... FOR UPDATE` no bloquea una fila inexistente, por eso la reserva concurrente se garantiza por constraint):
    - Dentro de un `begin_nested()` (**SAVEPOINT**), intentar `INSERT` en `idempotency_record` con `status = 'IN_PROGRESS'`.
    - Si el `INSERT` tiene éxito → procesar la venta y actualizar el registro a `COMPLETED` (status + response JSON) en el mismo `UnitOfWork`.
    - Si el `INSERT` lanza `IntegrityError` por el `UNIQUE` → hacer rollback solo del savepoint y leer la fila existente: si está `IN_PROGRESS` responder `409 Conflict`; si está `COMPLETED` con igual `request_hash` responder exactamente el HTTP status y JSON guardado sin duplicar venta ni descontar stock; si cambia `request_hash` responder `422 Unprocessable Entity`.
- **Reglas de negocio**: Tri-precio (`published_price`, `minimum_price`, `official_price`), control de caja (`amount_tendered`, `change_given`) y actualización atómica de producto.

### 1.2 `commerce` (Resto de submódulos) + Helper DRY `assert_same_tenant`
- **Helper reutilizable (`app/core/tenancy/validators.py`)**:
  - `assert_same_tenant(session, model, entity_id, expected_tenant_id, label)`: evita repetir validaciones de FKs en cada servicio (DRY).
  - Usarlo cuando un endpoint asocia `batch_id`, `category_id`, `channel_id`, `storage_location_id`, `round_id` o `product_master_id`, devolviendo `404/400` limpio si no existe en el tenant activo.
- **Cuotas y Plan Gating**:
  - `QuotaService.check_product_quota` al crear SKUs.
  - `require_plan_module(...)` en `rounds`, `batches`, `assistant_ai`, etc.
- **Catálogo Público por `tenant_slug`**:
  - Rutas `/api/public/{tenant_slug}/catalog` (solo lectura, `bypass_tenant` controlado resolviendo `tenant_id` únicamente desde `tenant_slug` activo, exponiendo exclusivamente `is_public=True` e `is_active=True` y **nunca** `minimum_price` ni `cost_price`).

### 1.3 `commerce/assistant` (Copiloto Comercial IA Multi-Tenant)
- Pool de 35 candidatos + expansión de sinónimos estrictamente aislado al `tenant_id` activo.
- Personalizar prompt con `tenant.name` / moneda de `tenant.settings`.
- Protegido con `require_plan_module("assistant_ai")` y `QuotaService.check_ai_quota`.
- Añadir cooldown / circuit breaker ligero por proveedor IA cuando acumule N fallos seguidos para evitar latencia repetida por request.

### 1.4 `core/media`, `core/catalogs`, `tasks` y `scripts/` vigentes
- **`core/media`**: subir a Cloudinary bajo `uyuni/{tenant_id}/...`, guardar tamaño en bytes, validar `QuotaService.check_storage_quota` y propagar `tenant_id` en `pending_asset_deletion`.
- **`core/catalogs`**: `GET /api/catalogs/{name}` y `POST /api/catalogs/bulk` usan la sesión scopenada al `tenant_id` activo.
- **`tasks`**: scopenadas por `tenant_id` y `scope_all`.
- **Scripts operativos vigentes y limpieza**:
  - En `scripts/sync_siger.py` (si sigue en uso): exigir `--tenant-slug` / `--tenant-id` para inicializar `TenantContext`.
  - En `scripts/process_asset_deletions.py`: ejecutar con contexto controlado de sistema/worker por `tenant_id` (y en Etapa 6 migra al worker `ARQ`).
  - En `scripts/archive_audit.py`: tener en cuenta que `audit_log` es append-only para la app; archivado/purga histórica requiere rol de mantenimiento/particionado fuera del rol runtime.
  - **Limpieza de legado**: eliminar o archivar `scripts/sync_sheets_novabox.py` (junto con referencias residuales) ya que no se realiza migración desde hojas de cálculo y así nadie puede ejecutarlo sin `TenantContext`.

---

## 2. Clean Architecture, SOLID y Outbox Transaccional

1. **Lógica de dominio pura sin ORM**: Extraer cálculo de punto de equilibrio (`batches`), validación de tri-precio (`sales`) y reglas de margen a funciones/entidades puras testables sin DB.
2. **DIP (`typing.Protocol`)**: Puertos para proveedores IA (Groq/Mistral/Gemini), almacenamiento de medios (Cloudinary/S3) y envío de emails.
3. **Outbox Transaccional Tipado en lugar de Event Bus frágil**:
   - No ejecutar side-effects ni mutaciones secundarias "mágicas" en handlers con commits implícitos.
   - Si una operación de dominio genera un trabajo asíncrono (ej. borrar imagen en Cloudinary, enviar email de recibo, disparar webhook), registrar una fila en una tabla Outbox (`pending_asset_deletion` o `outbox_event` con `tenant_id` + esquema **Pydantic tipado por `event_type`**) **dentro de la misma transacción UnitOfWork** del caso de uso. Así nunca queda inconsistente si falla el servicio externo.

---

## 3. Rollback Runbook (Etapa 5)

1. La tabla `idempotency_record` es aditiva: en emergencia puede deshabilitarse el dependency de idempotencia o revertir con `alembic downgrade` sin afectar `commerce_sale`.
2. Verificar tras el deploy que el `Tenant #1` conserva su `last_value` en `commerce_sale_number_sequence` antes de habilitar nuevas ventas.

---

## 4. Criterios de Aceptación

- [ ] Dos ventas concurrentes en un mismo tenant generan folios secuenciales únicos sin colisiones (`SELECT ... FOR UPDATE`).
- [ ] Reintentar `POST /commerce/sales` con el mismo `Idempotency-Key` devuelve la respuesta original sin crear segunda venta ni descontar stock dos veces.
- [ ] El Copiloto IA solo recomienda productos del tenant activo y respeta su cuota mensual.
- [ ] El catálogo público por `tenant_slug` no filtra `cost_price` ni `minimum_price` ni ítems privados.
- [ ] No existe lógica duplicada de validación FK cross-tenant (se usa `assert_same_tenant`).
