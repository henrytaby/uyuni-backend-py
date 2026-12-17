# Prompts — Etapa 2: Aislamiento Automático (SQLAlchemy Bulk DML + PostgreSQL RLS)

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 2** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md`.
2. Inspecciona `app/core/db.py`, `app/core/repository.py`, `app/core/transactions.py`, `app/core/tenancy/models_registry.py`, `app/auth/utils.py` y `app/main.py`.

### Alcance exacto de esta Etapa 2
1. **Contexto por request (`app/core/tenancy/context.py`)**:
   - `ContextVar` para `tenant_id`, `user_id`, `is_platform_admin`, `scope_all`, `bypass_tenant`, restaurados con `token` en `finally`.
   - Context Provenance estricto: `tenant_id` solo desde JWT validado (nunca headers `X-Tenant-Id`, query ni body).
2. **Capa 1 — SQLAlchemy Hooks Fail-Closed (`app/core/tenancy/orm_hooks.py`)**:
   - Startup check: fallar si existe cualquier tabla en `SQLModel.metadata.tables` con `tenant_id` no registrada en `models_registry.py`.
   - `do_orm_execute`: interceptar `is_select` (inyección `with_loader_criteria`), **Y TAMBIÉN `is_insert`, `is_update` e `is_delete` (Fix B2: Bulk DML)**:
     - En `is_insert`: validar cada fila inspeccionando `execute_state.parameters` (dict o lista en `executemany`) y/o `statement._values` / `statement._multi_values` (rechazar `ForbiddenException` si trae otro `tenant_id`, inyectar `current_tenant_id`, o fallar cerrado si el payload no es inspeccionable).
     - En `is_update`/`is_delete`: forzar `WHERE tenant_id == current_tenant_id` y rechazar con `ForbiddenException` cualquier `.values(tenant_id=...)` que intente cambiar de tenant.
   - `before_flush`: inyectar/validar `tenant_id` en `new`, `dirty`, `deleted`, impidiendo mutar `tenant_id`.
3. **Capa 2 — PostgreSQL RLS + `after_begin` + Startup Guard + Triggers**:
   - Hook `after_begin` en SQLAlchemy (`app/core/db.py`): cuando el dialecto sea `postgresql`, aplicar `SELECT set_config('app.tenant_id', ..., true)` y `SELECT set_config('app.is_platform_admin', ..., true)` al iniciar cada transacción.
   - Declarar `ENFORCE_NON_BYPASS_DB_ROLE: bool = False` y `TEST_DATABASE_URL: str | None = None` en `app/core/config.py` y `.env.example`.
   - Startup Guard en `app/main.py`: verificar `pg_roles` (`rolsuper`, `rolbypassrls`) para `current_user` y abortar arranque si puede evadir RLS (cuando `ENFORCE_NON_BYPASS_DB_ROLE=true` o `ENVIRONMENT=production`).
   - Migración Alembic: `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` + política `tenant_isolation_policy` (`USING` + `WITH CHECK`) sobre todas las tablas estrictamente tenant-scoped; trigger `BEFORE UPDATE` haciendo `tenant_id` inmutable; trigger `BEFORE UPDATE OR DELETE` + `REVOKE UPDATE, DELETE` haciendo `audit_log` append-only.
4. **`TenantGuard` (`app/core/tenancy/guards.py`) y `BaseRepository[T]`**:
   - Validar membresía activa en `tenant_user` y `tenant.is_active == True`.
   - Bloquear `tenant_id` en `filter_fields` de `BaseRepository` y aplicar `scope_all_cv` cuando exista `created_by_id`.
5. **Tests Dual-DB sin Docker + CI (`.github/workflows/ci.yml`)**:
   - Unitarios rápidos en SQLite probando ORM hooks (incluyendo `session.exec(insert(...))`, `update(...)` y `delete(...)` cross-tenant).
   - `tests/security_pg/` corriendo sobre `TEST_DATABASE_URL` con rol NO-superuser/NO-BYPASSRLS probando: anti-fuga CRUD/Bulk DML, RLS directo, `tenant_id` inmutable, `audit_log` append-only y **RLS Coverage Gate** (`100%` tablas `tenant_id NOT NULL`).
   - Workflow `.github/workflows/ci.yml` con `services: postgres:16` creando el rol de app sin `BYPASSRLS` y ejecutando todo el pipeline.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Application Security & Multi-Tenancy Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 2** sin editar código todavía.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md`

### Checklist crítico de Seguridad (Etapa 2)
1. **Fix B2 — Bulk DML (`insert(...)` / `update(...)` / `delete(...)`)**:
   - ¿`do_orm_execute` intercepta `is_insert`, `is_update` e `is_delete` además de `is_select`? ¿Hay tests explícitos demostrando que `session.exec(insert(T).values(tenant_id=otro_tenant, ...))`, `update(...)` y `delete(...)` quedan bloqueados incluso en SQLite?
2. **Persistencia de `SET LOCAL` (Complemento a B1)**:
   - ¿El hook `after_begin` re-aplica `set_config(..., true)` cada vez que se inicia una transacción en PostgreSQL?
3. **Startup Guard y Triggers DB**:
   - ¿El startup guard consulta `rolsuper` y `rolbypassrls` de `pg_roles`?
   - ¿`audit_log` es realmente append-only en PostgreSQL (trigger + `REVOKE`) y `tenant_id` es inmutable ante `UPDATE` directo?
4. **PostgreSQL RLS y CI**:
   - ¿Todas las tablas estrictamente tenant-scoped tienen `ENABLE` + `FORCE ROW LEVEL SECURITY` con `USING` y `WITH CHECK` usando `NULLIF(current_setting('app.tenant_id', true), '')::uuid`?
   - ¿Los tests de `tests/security_pg/` y GitHub Actions se conectan como rol **NO-superuser / NO-BYPASSRLS**?
5. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Vulnerabilidades / Blockers (severidad, archivo y línea)**
- **Resultados exactos de checks**
```
