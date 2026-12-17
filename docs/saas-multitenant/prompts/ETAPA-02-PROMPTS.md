# Prompts — Etapa 2: Aislamiento Automático (SQLAlchemy + PostgreSQL RLS)

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 2** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md`.
2. Inspecciona `app/core/db.py`, `app/core/repository.py`, `app/core/audit/context.py`, `app/core/tenancy/models_registry.py`, `app/auth/utils.py` y `app/main.py`.

### Alcance exacto de esta Etapa 2
1. **Contexto por request (`app/core/tenancy/context.py`)**:
   - Definir `ContextVar` para `tenant_id`, `user_id`, `is_platform_admin`, `scope_all`, `bypass_tenant`.
   - Helper/context manager que siempre restaure los `ContextVar` con `token` en `finally` (sin fugas entre requests).
   - **Regla anti-spoofing (Context Provenance)**: el contexto de tenant en endpoints autenticados SOLO se llena desde el JWT validado (`get_current_user`), nunca desde headers `X-Tenant-Id`, query params ni body.
2. **Capa 1 — SQLAlchemy Hooks Fail-Closed (`app/core/tenancy/orm_hooks.py`)**:
   - En startup (o registro de hooks): validar que **toda tabla** en `SQLModel.metadata.tables` con columna `tenant_id` esté registrada en `TENANT_SCOPED_MODELS` o `NULLABLE_TENANT_MODELS`; fallar al arrancar si falta alguna.
   - `do_orm_execute`: para modelos en `TENANT_SCOPED_MODELS` (cuando no haya `bypass_tenant` ni `is_platform_admin`), exigir `tenant_id` en contexto (lanzar `UnauthorizedException` si falta) e inyectar `with_loader_criteria(..., include_aliases=True)`.
   - `before_flush`: en `session.new`, inyectar `tenant_id` desde contexto y rechazar con `ForbiddenException` si el objeto trae otro `tenant_id` distinto; en `session.dirty`/`session.deleted`, verificar que `obj.tenant_id == current_tenant_id`.
3. **Capa 2 — PostgreSQL RLS (`app/core/db.py` + migración Alembic)**:
   - En `get_session` (y `atomic()` si inicia sesión propia): cuando el dialecto sea `postgresql`, ejecutar `SELECT set_config('app.tenant_id', ..., true)` y `SELECT set_config('app.is_platform_admin', ..., true)` dentro de la transacción.
   - Crear migración Alembic habilitando `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY` y la política `tenant_isolation_policy` (`USING` + `WITH CHECK`) sobre todas las tablas estrictamente tenant-scoped.
4. **`TenantGuard` (`app/core/tenancy/guards.py`)**:
   - Dependency que valida que el `user_id` tenga membresía activa (`tenant_user.is_active == True` y `tenant.is_active == True`) para el `tenant_id` del token (bypass auditado solo si `is_platform_admin`).
5. **Integración en `BaseRepository[T]` (`app/core/repository.py`)**:
   - Bloquear `tenant_id` en filtros externos (`filter_fields`).
   - Preparar soporte para `scope_all_cv` (`OWN` vs `ANY`) cuando el modelo tenga `created_by_id`.
6. **Tests Dual-DB sin Docker (`tests/security_pg/`)**:
   - Mantener los tests unitarios rápidos en SQLite in-memory.
   - Crear suite `tests/security_pg/` que corra cuando exista `TEST_DATABASE_URL` (apuntando a PostgreSQL real local `uyuni_test` o Neon/GitHub Actions con rol NO superuser y sin `BYPASSRLS`), probando:
     - Aislamiento cruzado Tenant A vs Tenant B en ORM y en SQL directo (RLS).
     - Rechazo fail-closed sin `TenantContext` y rechazo de spoofing en body/headers.
     - **RLS Coverage Gate**: query a `information_schema.columns` + `pg_class` + `pg_policies` comprobando que 100% de las tablas con `tenant_id` tienen RLS + `FORCE` + policy activa.
   - Agregar workflow `.github/workflows/ci.yml` con `services: postgres:16` ejecutando `ruff`, `mypy`, `pytest` (SQLite) y `tests/security_pg/` contra PostgreSQL 16 (usando un rol no-superuser para las pruebas).

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- Si `TEST_DATABASE_URL` está configurado localmente, correr también `tests/security_pg/`.
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Application Security & Multi-Tenancy Reviewer** en `/opt/uyuni/uyuni-backend-py`. NO modifiques código todavía; audita la **Etapa 2** buscando cualquier vector de fuga entre tenants.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md`

### Checklist crítico de Seguridad (Etapa 2)
1. **Context Provenance y Fugas de Contexto**:
   - ¿Existe algún camino donde `tenant_id` se lea de `X-Tenant-Id`, query params o request body en lugar del JWT validado?
   - ¿Los `ContextVar` se resetean siempre con `token` en `finally`, evitando fugas entre requests?
2. **Fail-Closed real**:
   - ¿Qué ocurre si alguien consulta un modelo `TENANT_SCOPED_MODELS` sin `TenantContext`? ¿Lanza excepción o devuelve filas?
   - ¿Qué ocurre si alguien agrega un nuevo modelo con `tenant_id` y olvida registrarlo? ¿Falla al arrancar?
   - ¿Qué pasa si alguien envía `{"tenant_id": "<OTRO_TENANT>"}` en un JSON de creación/actualización?
3. **PostgreSQL RLS y Pooler**:
   - ¿Todas las políticas usan `set_config(..., true)` (local a la transacción, compatible con PgBouncer/Neon) y `NULLIF(current_setting('app.tenant_id', true), '')::uuid` para evitar crashes si el setting está vacío?
   - ¿Cada tabla estrictamente tenant-scoped tiene **ambos** `ENABLE ROW LEVEL SECURITY` y `FORCE ROW LEVEL SECURITY`, con `USING` **y** `WITH CHECK`?
   - ¿Los tests de `tests/security_pg/` y el CI de GitHub Actions se conectan con un rol **sin `SUPERUSER` ni `BYPASSRLS`**? (Si corrieran como `postgres`, RLS estaría desactivado silenciosamente!).
4. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO (con vulnerabilidades / blockers)`
- **Hallazgos de seguridad o diseño** (severidad Crítica / Alta / Media, archivo y línea)
- **Verificación de checks**
```
