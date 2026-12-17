# Etapa 2: Aislamiento Multi-Tenant Automático (SQLAlchemy + PostgreSQL RLS)

> **Objetivo**: Garantizar por arquitectura (tanto en ORM incluyendo **Bulk DML** como en PostgreSQL RLS) que ninguna consulta o mutación pueda cruzar datos entre tenants.  
> **Dependencias**: Etapa 1 y Etapa 1.5 (UnitOfWork).  
> **Principio clave**: *Defense in Depth* verificable — Capa 1 en ORM (`ContextVar` + `do_orm_execute` para `SELECT/INSERT/UPDATE/DELETE` + `before_flush`) + Capa 2 en PostgreSQL (`FORCE ROW LEVEL SECURITY` + Startup Guard `BYPASSRLS` + triggers de inmutabilidad).

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `002-multi-tenancy-core`**:
  - Context Provenance estricto desde JWT validado (nunca headers `X-Tenant-Id`, query ni body — CWE-290).
  - Fail-Closed en ORM y gate CI anti-fugas sobre PostgreSQL real.
- **Corregido y reforzado (Fix B2 + Huecos Enterprise)**:
  1. **Interceptar Bulk DML (`INSERT`/`UPDATE`/`DELETE`) en `do_orm_execute` (Fix B2)**: `with_loader_criteria` + `before_flush` NO cubren `session.exec(insert(Model)...)`, `update(Model)...` ni `delete(Model)...`. Aquí interceptamos `is_select`, `is_insert`, `is_update` e `is_delete`.
  2. **Hook `after_begin` en SQLAlchemy**: Complementa al UnitOfWork (Etapa 1.5) re-aplicando `SET LOCAL app.tenant_id` cada vez que se inicia cualquier transacción DB en la sesión (incluso en transacciones secundarias o savepoints/middlewares).
  3. **Startup Guard `BYPASSRLS` (Postgres)**: En el arranque de la app, consultar `SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user`; si cualquiera es `true` en entornos no-test (o cuando no sea explícitamente permitido), **abortar el startup**.
  4. **Inmutabilidad de `tenant_id` y `audit_log` append-only real en DB**: Triggers PostgreSQL (`BEFORE UPDATE`) impidiendo cambiar `tenant_id`, y trigger `BEFORE UPDATE OR DELETE` + `REVOKE UPDATE, DELETE` sobre `audit_log`.

---

## 2. Diseño Técnico por Capas

### 2.1 Contexto por Request (`app/core/tenancy/context.py`)
`contextvars.ContextVar` para `tenant_id`, `user_id`, `is_platform_admin`, `scope_all`, `bypass_tenant`, siempre restaurados con `token` en bloque `try ... finally`.

### 2.2 Capa 1 — SQLAlchemy Hooks Fail-Closed (`app/core/tenancy/orm_hooks.py`)
1. **Startup Registry Check**: Inspeccionar `SQLModel.metadata.tables`. Toda tabla con `tenant_id` debe estar en `TENANT_SCOPED_MODELS` o `NULLABLE_TENANT_MODELS`; si falta alguna, lanzar `RuntimeError`.
2. **Lecturas (`execute_state.is_select`)**:
   - Si no hay `bypass_tenant` ni `is_platform_admin` y la consulta toca un modelo en `TENANT_SCOPED_MODELS`, exigir `tenant_id` (`UnauthorizedException` si falta) e inyectar `with_loader_criteria(..., include_aliases=True)`.
3. **Bulk DML (`execute_state.is_insert`, `is_update`, `is_delete`) — Fix B2**:
   - Detectar la entidad/tabla objetivo del `Insert` / `Update` / `Delete`.
   - Si pertenece a `TENANT_SCOPED_MODELS` (y no hay `bypass_tenant` ni `is_platform_admin`):
     - Exigir `tenant_id` (`UnauthorizedException` si falta).
     - En `is_insert`: inspeccionar `execute_state.parameters` (`dict` o lista de `dict`s en `executemany`) y/o `statement._values` / `statement._multi_values`; validar todas las filas: si alguna trae un `tenant_id` distinto al del contexto, lanzar `ForbiddenException`; inyectar `tenant_id = current_tenant_id` en copia de cada fila (o fallar cerrado si la estructura no permite validar cada fila).
     - En `is_update`: inspeccionar `execute_state.parameters` y/o `statement._values`; si intenta modificar `tenant_id` a un valor distinto, lanzar `ForbiddenException`, y forzar `statement = statement.where(model.tenant_id == current_tenant_id)`.
     - En `is_delete`: forzar `statement = statement.where(model.tenant_id == current_tenant_id)`.
4. **Unit-of-Work Flush (`before_flush`)**:
   - `session.new`: inyectar `tenant_id` desde contexto; si ya traía otro diferente → `ForbiddenException`.
   - `session.dirty` / `session.deleted`: validar `obj.tenant_id == current_tenant_id` y rechazar mutaciones de `obj.tenant_id`.

### 2.3 Capa 2 — PostgreSQL RLS, Startup Guard y Triggers
1. **`after_begin` + `get_session` (`app/core/db.py`)**:
   - Al iniciar cada transacción PostgreSQL (`@event.listens_for(Session, "after_begin")`):
     ```sql
     SELECT set_config('app.tenant_id', :tenant_id, true);
     SELECT set_config('app.is_platform_admin', :is_admin, true);
     ```
2. **Startup Guard `BYPASSRLS` y Configuración**:
   - Declarar formalmente en `app/core/config.py` (`Settings`) y `.env.example`: `ENFORCE_NON_BYPASS_DB_ROLE: bool = False` y `TEST_DATABASE_URL: str | None = None`.
   - En `lifespan()` (`app/main.py`), cuando el dialecto es `postgresql`, verificar que `current_user` tenga `rolsuper = false` y `rolbypassrls = false` (en `ENVIRONMENT == "production"` o cuando `ENFORCE_NON_BYPASS_DB_ROLE=true`), abortando si el rol puede evadir RLS.
3. **Políticas RLS + Triggers de Inmutabilidad (Migración Alembic)**:
   - En las 16 tablas estrictas + `tenant_user` + `tenant_invitation`:
     - `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` con `USING` y `WITH CHECK` usando `NULLIF(current_setting('app.tenant_id', true), '')::uuid`.
     - Trigger `prevent_tenant_id_change` (`BEFORE UPDATE`): falla si `NEW.tenant_id IS DISTINCT FROM OLD.tenant_id`.
   - En `audit_log`:
     - Trigger `prevent_audit_log_mutation` (`BEFORE UPDATE OR DELETE`): lanza excepción (`RAISE EXCEPTION`).
     - `REVOKE UPDATE, DELETE ON TABLE audit_log FROM <app_role>` (cuando aplique).

### 2.4 `TenantGuard` y `BaseRepository[T]`
- `TenantGuard` (`app/core/tenancy/guards.py`): valida membresía activa en `tenant_user` y `tenant.is_active == True` (bypass solo si `is_platform_admin`).
- `BaseRepository[T]` (`app/core/repository.py`): bloquea `tenant_id` en `filter_fields` y aplica `scope_all_cv` cuando el modelo tiene `created_by_id`.

---

## 3. Estrategia Dual de Testing (SQLite rápido + PostgreSQL real sin Docker)

1. **Unit / Fast Integration (`tests/unit/`, `tests/api/`)**: SQLite in-memory para Capa 1 (incluyendo prueba explícita de `session.exec(insert(...))`, `update(...)` y `delete(...)` cross-tenant → bloqueado!).
2. **Security & RLS Suite (`tests/security_pg/`)**: Conectada vía `TEST_DATABASE_URL` (PostgreSQL local `uyuni_test` o Neon branch en dev, y `services: postgres:16` en GitHub Actions) usando un **rol sin `SUPERUSER` ni `BYPASSRLS`**:
   - Anti-leakage ORM (CRUD + búsqueda global + **bulk `insert`/`update`/`delete`** + relaciones).
   - Bypass test SQL directo verificando que RLS devuelve 0 filas de otro tenant y bloquea `UPDATE tenant_id`.
   - Test de `audit_log` append-only (UPDATE/DELETE rechazados por DB).
   - **RLS Coverage Gate**: 100% de las tablas con `tenant_id NOT NULL` tienen `relrowsecurity = true`, `relforcerowsecurity = true` y policy activa.

---

## 4. Rollback Runbook (Etapa 2)

1. **Si el Startup Guard aborta al desplegar en VPS**: verificar que `DATABASE_URL` usa el rol restringido (`uyuni_app_user` con `NOSUPERUSER NOBYPASSRLS`) y `MIGRATION_DATABASE_URL` usa el dueño (`postgres`).
2. **Si un endpoint legítimo falla por RLS o falta de `TenantContext`**: revisar si falta declarar `bypass_tenant` controlado (ej. `/health`, `/auth/login`, rutas `/public/...`) o si el endpoint no usa el dependency de auth/tenant.
3. **Rollback de emergencia en DB**: la migración `downgrade` desactiva RLS (`DISABLE ROW LEVEL SECURITY`) y dropea las políticas y triggers de inmutabilidad sin tocar datos ni columnas.

---

## 5. Criterios de Aceptación

- [ ] Prueba demostrada en runtime: `session.exec(update(T).where(T.tenant_id == B)...)`, `delete(...)` e `insert(T).values(tenant_id=B, ...)` desde sesión de Tenant A NO afectan ni insertan en Tenant B (bloqueado por Capa 1 incluso en SQLite, y por Capa 2 en Postgres).
- [ ] Startup Guard aborta si la app arranca con rol `SUPERUSER` o `BYPASSRLS`.
- [ ] `audit_log` rechaza `UPDATE`/`DELETE` en PostgreSQL y `tenant_id` es inmutable tras `INSERT`.
- [ ] RLS Coverage Gate y suite `tests/security_pg/` pasan al 100% en GitHub Actions y PostgreSQL local/Neon.
