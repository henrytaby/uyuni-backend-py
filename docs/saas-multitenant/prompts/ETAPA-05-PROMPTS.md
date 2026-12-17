# Prompts — Etapa 5: Adaptación de Módulos (`commerce`, `core`, `tasks`) e Idempotencia POS

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 5** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md`.
2. Inspecciona `app/modules/commerce/` (`sales`, `products`, `product_masters`, `batches`, `rounds`, `categories`, `channels`, `storage_locations`, `assistant`), `app/modules/core/` (`media`, `catalogs`), `app/modules/tasks/` y `app/core/storage/asset_deletion.py`.

### Alcance exacto de esta Etapa 5
1. **`commerce/sales` — Folio con Lock explícito + Idempotency-Key (Fix B5)**:
   - Actualizar `SaleNumberSequence` a PK compuesta `(tenant_id, name)` usando `SELECT ... FOR UPDATE` (o `pg_advisory_xact_lock`) dentro del UnitOfWork para garantizar correlativos únicos por tenant sin carreras (conservando `last_value` del Tenant #1).
   - Declarar `IDEMPOTENCY_RECORD_TTL_HOURS: int = 24` en `app/core/config.py` y `.env.example`, crear modelo y migración Alembic (con RLS + `FORCE RLS`) para `idempotency_record` (`tenant_id`, `user_id`, `method`, `path`, `idempotency_key`, `request_hash`, `status`, `response_status`, `response_body`, `expires_at`).
   - Implementar dependency de idempotencia en `POST /commerce/sales` (y mutaciones críticas) usando reserva atómica por `UNIQUE` + `begin_nested()` (SAVEPOINT) capturando `IntegrityError` (no `SELECT FOR UPDATE` sobre fila inexistente): `409` si existe `IN_PROGRESS`, `422` si cambia `request_hash`, y replay exacto si ya está `COMPLETED`.
2. **Helper DRY `assert_same_tenant` (`app/core/tenancy/validators.py`)**:
   - Helper reutilizable para validar FKs relacionadas (`batch_id`, `category_id`, `channel_id`, `storage_location_id`, `round_id`, `product_master_id`) dentro del tenant activo devolviendo `404/400` limpio.
   - Aplicar `QuotaService.check_product_quota` y `require_plan_module(...)` en los submódulos correspondientes.
3. **Catálogo Público por `tenant_slug`**:
   - Endpoints solo lectura `/api/public/{tenant_slug}/catalog` resolviendo `tenant_id` exclusivamente desde `tenant_slug` activo, filtrando `is_public=True` e `is_active=True` y excluyendo campos sensibles (`cost_price`, `minimum_price`).
4. **Copiloto IA (`commerce/assistant`), `core/media`, `core/catalogs` y `tasks`**:
   - Aislar pool de 35 candidatos al `tenant_id` activo + `require_plan_module("assistant_ai")` + `QuotaService.check_ai_quota` + cooldown ligero por proveedor IA cuando falle consecutivamente.
   - En `core/media`: ruta Cloudinary `uyuni/{tenant_id}/...`, guardar tamaño en bytes, `QuotaService.check_storage_quota` y `tenant_id` en `pending_asset_deletion`.
   - Verificar `catalogs` (`/api/catalogs/bulk`) y `tasks` (`tenant_id` + `scope_all`).
   - En `scripts/sync_siger.py` (si sigue vigente), exigir `--tenant-slug`/`--tenant-id`; eliminar o archivar `scripts/sync_sheets_novabox.py` y referencias residuales para que nadie lo ejecute sin `TenantContext`.
5. **Clean Architecture & Outbox Transaccional**:
   - Extraer cálculos puros (tri-precio, punto de equilibrio) fuera de servicios/ORM para unit testing rápido.
   - Definir `typing.Protocol` para puertos externos (IA, storage, mailer) y usar **Outbox Transaccional** con eventos **Pydantic tipados** (`event_type`) en la misma transacción UnitOfWork para side-effects externos.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- Si `TEST_DATABASE_URL` está configurado, correr `tests/security_pg/`.
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Software Architect & Domain Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 5** sin modificar archivos todavía.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md`

### Checklist estricto de Auditoría (Etapa 5)
1. **Fix B5 — Idempotencia POS y Concurrencia de Folios**:
   - ¿`idempotency_record` está scopenado por `(tenant_id, user_id, method, path, idempotency_key)` y protegido con RLS?
   - ¿La reserva `IN_PROGRESS` se hace con `INSERT` + `begin_nested()` (SAVEPOINT) capturando `IntegrityError` (en lugar de `SELECT FOR UPDATE` sobre fila inexistente)?
   - ¿Reintentar `POST /commerce/sales` con mismo `Idempotency-Key` devuelve la respuesta guardada sin duplicar venta ni descontar stock dos veces? ¿Payload diferente retorna `422`?
   - ¿`SaleNumberSequence` usa lock explícito (`with_for_update` / advisory lock) dentro del UnitOfWork?
2. **Aislamiento de IA, Catálogo Público y Medios**:
   - ¿El Copiloto IA consulta únicamente inventario del tenant activo y respeta su cuota mensual?
   - ¿`/api/public/{tenant_slug}/catalog` oculta `cost_price` y `minimum_price` y solo expone `is_public=True`?
   - ¿Cloudinary organiza archivos por `tenant_id` y verifica `storage_limit_mb`?
   - ¿`scripts/sync_siger.py` exige `--tenant-slug`/`--tenant-id` y se eliminó/archivó `scripts/sync_sheets_novabox.py`?
3. **SOLID / DRY / Outbox**:
   - ¿Se usa el helper reutilizable `assert_same_tenant` en lugar de duplicar validaciones FK en cada servicio?
   - ¿Los side-effects asíncronos quedan en Outbox dentro del mismo UnitOfWork sin commits implícitos en handlers?
4. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers / Hallazgos**
- **Resultados exactos de checks**
```
