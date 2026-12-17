# Prompts — Etapa 5: Adaptación de Módulos (`commerce`, `core`, `tasks`) y Clean Architecture

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 5** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md`.
2. Inspecciona los módulos actuales:
   - `app/modules/commerce/` (`sales`, `products`, `product_masters`, `batches`, `rounds`, `categories`, `channels`, `storage_locations`, `assistant`)
   - `app/modules/core/` (`media`, `catalogs`, `users`)
   - `app/modules/tasks/`
   - `scripts/sync_siger.py` y `scripts/sync_sheets_novabox.py`

### Alcance exacto de esta Etapa 5
1. **`commerce/sales`**:
   - Actualizar generador de correlativo `SaleNumberSequence` para usar PK compuesta `(tenant_id, name)` de modo que cada tenant tenga su propia secuencia `#1, #2, #3...` y el Tenant #1 conserve su contador actual.
   - Mantener atomicidad en ventas, regla de tri-precio (`published_price`, `minimum_price`, `official_price`), control de caja y actualización de stock dentro del tenant.
   - Emitir evento de dominio interno (`SaleCompletedEvent`) tras confirmar venta para desacoplar efectos secundarios.
2. **Validación Cross-Tenant de Relaciones y Cuotas en `commerce`**:
   - Validar en servicios que las FKs relacionadas (`batch_id`, `category_id`, `channel_id`, `storage_location_id`, `round_id`, `product_master_id`) pertenezcan al tenant activo devolviendo `404/400` limpio en lugar de `IntegrityError` crudo.
   - Integrar `QuotaService.check_product_quota` al crear SKUs y `require_plan_module(...)` en los routers correspondientes (`rounds`, `batches`, `assistant_ai`, etc.).
3. **Catálogo Público por `tenant_slug`**:
   - Exponer rutas públicas de solo lectura bajo `/api/public/{tenant_slug}/catalog` (resolviendo `tenant_id` únicamente desde `tenant_slug` activo, exponiendo solo ítems `is_public=True` e `is_active=True`).
4. **Copiloto Comercial IA (`commerce/assistant`)**:
   - Aislar estrictamente la búsqueda de los 35 candidatos al `tenant_id` activo, usar `tenant.name` / configuración en el prompt, aplicar `require_plan_module("assistant_ai")` y `QuotaService.check_ai_quota`.
5. **Medios (`core/media`) y Catálogos (`core/catalogs`) y `tasks`**:
   - Guardar archivos en Cloudinary bajo carpeta `uyuni/{tenant_id}/...`, registrar tamaño en bytes y validar `QuotaService.check_storage_quota`.
   - Propagar `tenant_id` en `pending_asset_deletion`.
   - Verificar que `GET /api/catalogs/{name}` y `POST /api/catalogs/bulk` devuelvan únicamente datos del tenant activo.
   - Asegurar `tasks` scopenadas por `tenant_id` y `scope_all`.
6. **Scripts ETL (`scripts/sync_siger.py`, `scripts/sync_sheets_novabox.py`)**:
   - Requerir parámetro `--tenant-slug` / `--tenant-id` para inicializar `TenantContext` antes de ejecutar cualquier sincronización.
7. **Clean Architecture & SOLID pragmático**:
   - Extraer lógica pura de negocio (cálculo de punto de equilibrio de `batches`, validación de tri-precio de `sales`, comparación de cuotas) a helpers/objetos de dominio sin dependencia ORM para test unitario rápido.
   - Introducir `typing.Protocol` para puertos externos (IA, almacenamiento) y un bus de eventos interno ligero (`app/core/events/`).

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- Si `TEST_DATABASE_URL` está configurado, correr también `tests/security_pg/`.
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Software Architect & Domain Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la implementación de la **Etapa 5** sin modificar código todavía.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md`

### Checklist estricto de Auditoría (Etapa 5)
1. **Aislamiento en Dominio Comercial**:
   - ¿Dos tenants pueden crear ventas simultáneas con el mismo `sale_number` (`#1`) sin colisionar ni afectar el correlativo del Tenant #1?
   - ¿El Copiloto IA (`assistant`) puede filtrar productos, precios o stock de otro tenant? ¿Respeta `assistant_ai` del Plan y la cuota mensual?
   - ¿El catálogo público `/api/public/{tenant_slug}/catalog` filtra estrictamente `is_public=True`, `is_active=True` y `tenant_id` del slug, sin permitir escrituras ni fugar datos privados (`minimum_price`, `cost_price`)?
2. **Medios, Catálogos y Scripts**:
   - ¿`POST /api/core/media/upload` verifica `storage_limit_mb` y organiza las rutas por `tenant_id`?
   - ¿`/api/catalogs/bulk` respeta 100% el aislamiento por tenant?
   - ¿`sync_siger.py` y `sync_sheets_novabox.py` fallan de forma segura si se ejecutan sin `--tenant-slug` / `--tenant-id`?
3. **Clean Architecture & SOLID**:
   - ¿No hay lógica de filtros duplicada entre `get_all()` y `count()` (regla #3 de `AGENTS.md`)?
   - ¿Las reglas puras (tri-precio, punto de equilibrio) están desacopladas del transporte HTTP?
4. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers / Hallazgos**
- **Resultados exactos de checks**
```
