# Prompts — Etapa 4: RBAC por Tenant + Subscription & Plan Gating

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 4** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/04-ETAPA-RBAC-Y-PLAN-GATING.md`.
2. Inspecciona `app/auth/permissions.py`, `app/auth/dependencies.py`, `app/models/role.py`, `app/models/user.py`, `app/core/manifests/` y `app/core/repository.py`.

### Alcance exacto de esta Etapa 4
1. **RBAC por Tenant (`role`, `role_module`, `tenant_user_role`)**:
   - Evolucionar `user_role` a `tenant_user_role` (FK `tenant_user_id` + `role_id`, `UNIQUE(tenant_user_id, role_id)`), usando `role_id` ya migrado en Etapa 1.
   - Proteger roles `is_system=True` (`tenant_id IS NULL`) contra edición/borrado por tenants; permitir roles custom (`tenant_id=X`).
   - Validar al asignar un rol que pertenezca al sistema o al mismo `tenant_id` del `tenant_user`.
2. **Refactor de `PermissionChecker` (`app/auth/permissions.py`) y `app/auth/utils.py`**:
   - Actualizar `get_user_with_permissions` (`selectinload` existente) hacia `tenant_user_role -> role -> role_modules -> module` manteniendo 0 N+1 queries.
   - Resolver permisos efectivos por `tenant_id` activo (unión de roles activos; `scope_all=True` gana sobre `False`).
   - **`X-Active-Role` estrictamente como intersección**: verificar que el rol solicitado esté asignado y activo para ese `tenant_user` y restringir permisos únicamente a ese rol (nunca ampliar).
   - Reservar acciones críticas de cuenta (facturación, cambio de plan, exportación, offboarding) exclusivamente a `is_owner` (separado del rol `Admin` operativo).
   - Propagar `scope_all_cv` al `TenantContext` para que `BaseRepository` y `do_orm_execute` filtren por `created_by_id == user.id` cuando `scope_all=False` (en listados, detalle `get_by_id`, `update` y `delete`).
   - Auditar bypass de `is_platform_admin` en `audit_log`.
3. **Subscription & Feature Gating (`app/core/tenancy/plan_guard.py`)**:
   - `require_plan_module(module_key)` y verificación de `Tenant.payment_state` (`ACTIVO`, `MOROSO` con header `X-Subscription-Warning: PAST_DUE`, `SUSPENDIDO` → `402/403 SUBSCRIPTION_SUSPENDED`).
   - Política explícita de downgrade: *soft-block + read-only* sobre excedentes (nunca borrar datos).
   - El `PlanGuard` acota incluso a `is_owner` (`403 PLAN_MODULE_NOT_INCLUDED`).
4. **`QuotaService` atómico (`app/core/tenancy/quota_service.py`)**:
   - Dentro de la transacción UnitOfWork, usar `pg_advisory_xact_lock(hashtextextended(:tenant_id, 0))` en PostgreSQL (con fallback seguro en SQLite) para `check_user_quota`, `check_product_quota`, `check_storage_quota` y `check_ai_quota`.
5. **CRUD de Roles del Tenant + Tests**:
   - Endpoints para gestionar roles custom y asignaciones del tenant actual.
   - Tests cubriendo: multi-tenant roles distintos por usuario, inmutabilidad de `is_system=True`, `X-Active-Role` como intersección, `scope_all=False` en `BaseRepository`, `PlanGuard` bloqueando a `is_owner`, y concurrencia en `QuotaService`.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Security & Authorization Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 4** sin modificar archivos aún.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/04-ETAPA-RBAC-Y-PLAN-GATING.md`

### Checklist estricto de Auditoría (Etapa 4)
1. **Escalada de Privilegios Cross-Tenant**:
   - ¿Un Admin del Tenant A puede asignar un rol del Tenant B o modificar/borrar un rol `is_system=True`?
   - ¿`X-Active-Role` opera estrictamente como intersección dentro del tenant activo?
2. **Precedencia Plan vs RBAC**:
   - ¿`PlanGuard` bloquea módulos no incluidos incluso si el usuario es `is_owner`?
   - ¿`Tenant.payment_state == SUSPENDIDO` bloquea operaciones de negocio aunque el JWT sea válido?
3. **Ownership (`scope_all=False`)**:
   - ¿Aplica de forma uniforme en `get_all`, `count`, `get_by_id`, `update` y `delete` en `BaseRepository` (no solo en el listado)?
4. **Concurrencia en Cuotas**:
   - ¿El lock `pg_advisory_xact_lock` corre en la **misma transacción UnitOfWork** que el `INSERT`?
5. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Hallazgos críticos / medios**
- **Resultados exactos de checks**
```
