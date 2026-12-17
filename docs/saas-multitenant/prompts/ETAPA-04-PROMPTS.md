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
   - Soportar roles de sistema (`is_system = True`, `tenant_id = NULL`, protegidos contra edición/borrado por tenants) y roles personalizados por tenant (`is_system = False`, `tenant_id = X`).
   - Migrar/evolucionar asignación de roles hacia `tenant_user_role` (vinculado a `tenant_user.id` + `role.id`), garantizando que un usuario pueda tener distintos roles en distintos tenants y que no pueda asignarse un rol de otro tenant.
   - Asegurar que `role_module` apunte por `role_id` (para permitir que dos tenants creen roles con igual slug sin colisionar) manteniendo `module_slug` global.
2. **Refactor de `PermissionChecker` (`app/auth/permissions.py`)**:
   - Resolver permisos efectivos sobre el `tenant_id` activo del JWT (unión de roles activos; `scope_all = True` gana sobre `False`).
   - Mantener soporte `X-Active-Role` validado estrictamente dentro de los roles activos de ese `tenant_user`.
   - Setear `scope_all_cv` en `TenantContext` para que `BaseRepository` / hooks filtren automáticamente `created_by_id == user.id` cuando `scope_all == False`.
   - `is_platform_admin` solo puede operar en bypass si está habilitado en contexto y siempre auditado en `audit_log`.
3. **Subscription & Feature Gating (`app/core/tenancy/plan_guard.py`)**:
   - Dependency `require_plan_module(module_key)` y validación de `Tenant.payment_state`:
     - `SUSPENDIDO` → rechaza operaciones de negocio (`402`/`403` con código `SUBSCRIPTION_SUSPENDED`).
     - `MOROSO` → permite lectura (añadiendo header `X-Subscription-Warning: PAST_DUE`) y aplica regla configurable para escrituras.
     - `ACTIVO` → verifica `plan.module_access.get(module_key) == True`, devolviendo `403` estructurado (`PLAN_MODULE_NOT_INCLUDED`) si no está incluido (incluso si el usuario es `is_owner` o `Admin` del tenant!).
4. **`QuotaService` atómico (`app/core/tenancy/quota_service.py`)**:
   - En PostgreSQL usar `SELECT pg_advisory_xact_lock(hashtextextended(:tenant_id, 0))` dentro de `atomic()` (con fallback seguro en SQLite para unit tests).
   - Métodos para `check_user_quota` (al invitar o crear `tenant_user`), `check_product_quota`, `check_storage_quota` y `check_ai_quota`.
5. **CRUD de Roles del Tenant + Seeds**:
   - Endpoints para listar roles disponibles (sistema + propios), crear/editar/desactivar roles custom del tenant y asignar/revocar roles a miembros de su mismo tenant.
6. **Tests**:
   - Admin en Tenant A vs Lector en Tenant B; bloqueo de edición de roles `is_system=True`; `scope_all=False` filtrando registros propios en `BaseRepository`; bloqueo `403 PLAN_MODULE_NOT_INCLUDED` incluso para `is_owner`; prueba de concurrencia en `QuotaService`.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Security & Authorization Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la implementación de la **Etapa 4** (RBAC por Tenant + Plan Gating) sin modificar archivos aún.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/04-ETAPA-RBAC-Y-PLAN-GATING.md`

### Checklist estricto de Auditoría (Etapa 4)
1. **Escalada de Privilegios Cross-Tenant**:
   - ¿Puede un Admin del Tenant A asignar un rol perteneciente al Tenant B o modificar un rol `is_system=True`?
   - ¿Si un usuario envía `X-Active-Role: admin` en un tenant donde solo es `auditor`, es rechazado con `403`?
2. **Orden de Precedencia Plan vs RBAC**:
   - ¿Si un usuario es `is_owner` o `Admin` de un tenant con plan `Free`, el `PlanGuard` bloquea correctamente módulos de pago (`assistant_ai`, `rounds`, etc.)?
   - ¿Un tenant `SUSPENDIDO` queda bloqueado en endpoints de negocio aunque tenga JWT válido?
3. **Ownership Scope (`scope_all`)**:
   - ¿`scope_all=False` se aplica en la capa de repositorio/ORM y no solo en un endpoint suelto? ¿Qué pasa al hacer `GET /{id}`, `PATCH /{id}`, `DELETE /{id}` o búsqueda global?
4. **Concurrencia en Cuotas**:
   - ¿`QuotaService` toma el lock dentro de la misma transacción en que inserta el registro (para evitar race condition check-then-act)?
5. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Hallazgos críticos / medios**
- **Resultados exactos de checks**
```
