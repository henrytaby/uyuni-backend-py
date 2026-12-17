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
   - `plan`, `tenant`, `tenant_user`, `tenant_invitation` (según `01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md`).
2. **Evolución de `user` y clasificación exacta de las 23 tablas**:
   - En `user`: agregar `is_platform_admin: bool = False`, mantener compatibilidad temporal con `username` nullable/legacy.
   - Crear `TenantMixin` en `app/models/mixins.py` y `app/core/tenancy/models_registry.py` clasificando todas las tablas:
     - 3 globales (`user`, `module_group`, `module`)
     - 4 híbridas `tenant_id` nullable (`role`, `role_module`, `audit_log`, `user_log_login`)
     - 16 estrictamente tenant-scoped (`user_role`, `user_revoked_token`, `pending_asset_deletion`, `task`, y las 12 `commerce_*`).
3. **Fix B3 — Migrar FKs `role_slug` → `role_id` DESDE ESTA ETAPA**:
   - En `app/models/role.py` (`RoleModule`) y `app/models/user.py` (`UserRole`), migrar de `role_slug` (FK a `role.slug`) a `role_id` (FK a `role.id`) y agregar `is_system: bool = False` en `Role`.
   - Actualizar los usos de `role_slug` en `app/auth/permissions.py` y `app/core/manifests/` para resolver vía `role_id` / relación `role` sin depender de FK en `role.slug`.
4. **Migraciones Alembic No-Bloqueantes (Fix B4: Expand → Backfill batcheado → `CONCURRENTLY` → Contract)**:
   - Declarar `MIGRATION_DATABASE_URL: str | None = None` en `app/core/config.py` (`Settings`) y `.env.example`, importar todos los modelos nuevos en `alembic/env.py` y leer `settings.MIGRATION_DATABASE_URL or settings.DATABASE_URL`.
   - En `app/main.py`: no ejecutar `create_db_and_tables()` cuando `ENVIRONMENT == "production"`.
   - Paso Expand: auditar todas las PKs/FKs de las 23 tablas existentes, crear tablas SaaS, insertar Plan inicial y Tenant #1 por defecto, poblar `tenant_user`, agregar `tenant_id UUID NULL` y `role_id UUID NULL`.
   - Paso Backfill: rellenar `role_id` desde `role.slug`; en PostgreSQL hacer backfill de `tenant_id` al Tenant #1 **por lotes (`LIMIT 5000` en loop)** para no bloquear el POS; migrar `commerce_sale_number_sequence` a PK compuesta `(tenant_id, name)` manteniendo `last_value`; ejecutar `ANALYZE` sobre las tablas backfilleadas.
   - Paso Índices y Contract: crear índices compuestos y únicos parciales por tenant usando `CREATE INDEX CONCURRENTLY` dentro de `op.get_context().autocommit_block()` (cuando dialecto == `postgresql`); dropear FKs/columnas viejas `role_slug` y `UNIQUE` globales antiguos; aplicar `SET NOT NULL` solo tras verificar `0` nulos.
5. **Compatibilidad temporal**: mantener los tests existentes en verde antes de Etapa 1.5/Etapa 2.

### Restricciones
- NO implementes Etapa 1.5 (UnitOfWork), Etapa 2 (ORM hooks / RLS), Etapa 3 ni Etapa 4.
- NO borres datos reales ni asumas migraciones desde hojas de cálculo.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
- Si dispones de `TEST_DATABASE_URL` (PostgreSQL), prueba `alembic upgrade head` cronometrado y verifica el esquema resultante.
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Backend Architect & DBA Reviewer** en `/opt/uyuni/uyuni-backend-py`. NO modifiques archivos todavía; audita la implementación de la **Etapa 1**.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/00-MASTER-PLAN.md`
- `docs/saas-multitenant/01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md`

### Checklist estricto de Auditoría (Etapa 1)
1. **Reglas de `AGENTS.md`**:
   - ¿Tablas nuevas en singular? ¿Todos los modelos importados en `alembic/env.py`? ¿`create_all()` deshabilitado en producción?
2. **Fix B3 (`role_slug` → `role_id`)**:
   - ¿Se eliminaron las FKs a `role.slug` de `role_module` y `user_role` **antes** de reemplazar `UNIQUE(role.slug)` por índices por tenant?
   - ¿`user_log_login.tenant_id` quedó nullable (para intentos fallidos pre-tenant)?
3. **Fix B4 (Zero-Downtime & Zero-Data-Loss)**:
   - ¿El backfill de `tenant_id` en Postgres es batcheado (`LIMIT`) y no un solo `UPDATE` masivo bloqueante?
   - ¿Los índices en Postgres usan `CREATE INDEX CONCURRENTLY` con `autocommit_block()`?
   - ¿`commerce_sale_number_sequence` conserva `last_value` del Tenant #1 con PK compuesta `(tenant_id, name)`?
   - ¿Están las 23 tablas existentes correctamente clasificadas en `models_registry.py`?
4. **Verificación**:
   - Ejecuta `venv/bin/pytest tests/ -q --tb=short --disable-warnings`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check app/ tests/`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO (requiere correcciones)`
- **Blockers críticos** (archivo y línea)
- **Confirmación de checks**
```
