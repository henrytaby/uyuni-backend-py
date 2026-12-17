# Prompts — Etapa 1: Modelo SaaS y Migración Segura de Datos Reales

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 1** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` (reglas no negociables: prefijo `venv/bin/...`, nombres de tabla en singular, Alembic only, `structlog`, SQLite para unitarios).
2. Lee `docs/saas-multitenant/00-MASTER-PLAN.md` y `docs/saas-multitenant/01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md`.
3. Inspecciona los modelos actuales en `app/models/`, `app/modules/tasks/models.py`, `app/modules/commerce/**/models.py` y `alembic/env.py`.

### Alcance exacto de esta Etapa 1
1. **Nuevos modelos SaaS (nombres de tabla estrictamente en singular)**:
   - `plan` (con `tier_level`, `max_users`, `max_products`, `storage_limit_mb`, `max_ai_queries_month`, `module_access`, `price_monthly`, `is_active`).
   - `tenant` (con `plan_id`, `name`, `slug`, `payment_state` ENUM `ACTIVO|MOROSO|SUSPENDIDO`, `subscription_start`, `subscription_end`, `settings`, `is_active`).
   - `tenant_user` (`tenant_id`, `user_id`, `is_owner`, `is_active`, `joined_at`, `UNIQUE(tenant_id, user_id)`).
   - `tenant_invitation` (`tenant_id`, `email`, `role_id`, `token_hash`, `expires_at`, `accepted_at`, `invited_by_id`, `is_active`).
2. **Evolución de `user`**: agregar `is_platform_admin: bool = False`, mantener compatibilidad temporal con `username` sin romper el flujo actual.
3. **`TenantMixin` y registro de modelos**:
   - Crear `TenantMixin` en `app/models/mixins.py`.
   - Crear `app/core/tenancy/models_registry.py` clasificando todas las tablas en `TENANT_SCOPED_MODELS`, `NULLABLE_TENANT_MODELS` (`Role`, `RoleModule`, `AuditLog`) y `GLOBAL_MODELS`.
   - Aplicar `tenant_id` a las tablas correspondientes según `00-MASTER-PLAN.md` y `01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md`.
4. **Migraciones Alembic seguras (Expand → Backfill → Contract)**:
   - Asegurar que todos los nuevos modelos se importen en `alembic/env.py`.
   - Agregar soporte en `alembic/env.py` para `MIGRATION_DATABASE_URL` con fallback a `settings.DATABASE_URL`.
   - En `app/main.py`: no ejecutar `create_db_and_tables()` cuando `ENVIRONMENT == "production"`.
   - Paso Expand: crear tablas SaaS, insertar Plan inicial y Tenant #1 por defecto, poblar `tenant_user` para los usuarios existentes, agregar `tenant_id` nullable a las tablas existentes.
   - Paso Backfill: asignar todos los registros existentes al Tenant #1 sin perder datos ni UUIDs; migrar `commerce_sale_number_sequence` a PK compuesta `(tenant_id, name)` conservando el `last_value` actual del Tenant #1.
   - Paso Contract: volver `tenant_id` `NOT NULL` en tablas estrictamente scoped; migrar `UNIQUE` globales (`sale_number`, `sku`, `name`, `code`, `role.slug`, etc.) a índices únicos por `(tenant_id, campo)` (parciales `WHERE is_active = true` donde aplique soft-delete en PostgreSQL) + índices compuestos `(tenant_id, ...)`.
5. **Compatibilidad temporal**: no implementar aún RLS ni el nuevo Auth/RBAC completo (eso es Etapa 2-4), pero asegúrate de que los tests existentes pasen sin romperse (ej. proveyendo un `tenant_id` default temporal en factories/tests si es necesario mientras llega Etapa 2).

### Restricciones
- NO implementes Etapa 2 (hooks `do_orm_execute`/RLS), Etapa 3 (refresh token rotation) ni Etapa 4 (`PlanGuard`).
- NO borres ni alteres datos reales; diseña migraciones reversibles (`downgrade`) en la medida de lo posible.

### Validación obligatoria al terminar
Ejecuta y reporta el resultado real de:
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
- Verifica que `alembic` genere/aplique limpio (si hay DB de prueba configurada).

### Formato de respuesta final
Entrega un resumen estructurado con: archivos creados/modificados, migraciones Alembic generadas, decisiones tomadas sobre `UNIQUE` constraints y resultados exactos de los comandos de verificación.
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Backend Architect & DBA Reviewer** en `/opt/uyuni/uyuni-backend-py`. NO modifiques archivos todavía; primero audita completamente la implementación de la **Etapa 1** (Modelo SaaS y Migración de Datos).

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/00-MASTER-PLAN.md`
- `docs/saas-multitenant/01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md`

### Qué debes inspeccionar
1. Revisa `git status` y `git diff` completo, además de las nuevas migraciones en `alembic/versions/` y `alembic/env.py`.
2. Revisa todas las tablas listadas en `app/models/`, `app/modules/tasks/models.py` y `app/modules/commerce/**/models.py`.

### Checklist estricto de Auditoría (Etapa 1)
1. **Reglas de `AGENTS.md`**:
   - ¿Todas las tablas nuevas tienen nombre estrictamente en **singular** (`plan`, `tenant`, `tenant_user`, `tenant_invitation`)?
   - ¿Todos los modelos nuevos están importados en `alembic/env.py`?
   - ¿Se desactivó `create_all()` en producción?
2. **Integridad de datos reales (Zero-Data-Loss)**:
   - ¿Las migraciones siguen **Expand → Backfill → Contract**? ¿Existe algún `add_column(..., nullable=False)` sin `server_default` ni backfill previo que fallaría sobre una DB con datos reales?
   - ¿`commerce_sale_number_sequence` quedó con PK compuesta `(tenant_id, name)` manteniendo el `last_value` del Tenant #1?
   - ¿Los `UNIQUE` globales (`commerce_sale.sale_number`, `commerce_product.sku`, `commerce_category.name`, `role.slug`, etc.) fueron convertidos correctamente a únicos por `tenant_id` (y parciales donde aplica soft-delete)?
   - ¿Quedó alguna de las 23 tablas originales sin clasificar en `app/core/tenancy/models_registry.py`?
3. **Compatibilidad SQLite vs PostgreSQL**:
   - Si las migraciones usan sintaxis específica de PostgreSQL (ej. `WHERE is_active = true` en índices parciales o `ENUM`), ¿manejan correctamente el dialecto sin romper tests SQLite?
4. **Calidad técnica y verificación real**:
   - Ejecuta `venv/bin/pytest tests/ -q --tb=short --disable-warnings`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check app/ tests/`.

### Formato de salida
Emite un dictamen claro:
- **Estado**: `APROBADO` o `RECHAZADO (requiere correcciones)`
- **Blockers críticos** (si existen, con archivo y línea exacta)
- **Mejoras recomendadas (no bloqueantes)**
- **Confirmación de checks ejecutados**
```
