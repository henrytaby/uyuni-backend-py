# Etapa 4: RBAC Granular por Tenant + Subscription & Plan Gating

> **Objetivo**: Adaptar RBAC para operar por tenant (`tenant_user_role`, roles de sistema + roles custom por emprendimiento usando `role_id` migrado en Etapa 1), e implementar **Planes, Cuotas Atómicas y Estados de Pago** (`PlanGuard`).  
> **Dependencias**: Etapas 1, 1.5, 2 y 3.

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `004-rbac` y `002-multi-tenancy-core`**:
  - Roles híbridos: `is_system = True` (`tenant_id IS NULL`, inmutables por tenants) vs roles custom (`tenant_id = X`).
  - Permisos por `module` + acción (`create`, `read`, `update`, `delete`) + scope (`scope_all`: `ANY` vs `OWN`, prevalece `ANY`).
  - Cuotas atómicas con `pg_advisory_xact_lock` dentro de la misma transacción.
- **Mejorado**:
  - `role_id` ya quedó migrado en Etapa 1 (sin FKs en `role.slug`).
  - **`PlanGuard` + `PaymentState`** reales como dependency reutilizable.
  - **`X-Active-Role` estrictamente como intersección**: personificar un rol solo puede **restringir** permisos a un rol que el usuario ya tiene activo en ese tenant, jamás ampliar ni saltar el Plan.

---

## 2. Diseño de RBAC Multi-Tenant

### 2.1 Modelo de Roles y Asignaciones
- **`role`** (`tenant_id` nullable): `is_system = True` (`tenant_id IS NULL`) para plantillas base (`admin`, `vendedor`, `almacenero`, `auditor`); `is_system = False` (`tenant_id = X`) para roles propios del tenant.
- **`role_module`**: ligado por `role_id` + `module_slug` (eliminado `role_slug` en Etapa 1).
- **`tenant_user_role`** (evolución de `user_role`): enlaza `tenant_user_id` ↔ `role_id` (`UNIQUE(tenant_user_id, role_id)`), validando que el rol sea del sistema (`tenant_id IS NULL`) o del **mismo `tenant_id`**.

### 2.2 Flujo de `PermissionChecker` (`app/auth/permissions.py`)
1. Si `user.is_platform_admin` (soporte): acceso auditado obligatoriamente en `audit_log` (con protección configurable contra `DELETE` destructivos de negocio).
2. Si `tenant_user.is_owner`: tiene permisos administrativos del tenant, **siempre acotados por `PlanGuard`** (un owner en Plan Free no accede a módulos Pro).
   - **Separación `is_owner` vs rol `Admin` del tenant**: acciones de facturación, cambio de plan, exportación masiva y solicitud de offboarding quedan reservadas exclusivamente a `is_owner` (no delegables a un rol `Admin` ordinario).
3. Para el resto de miembros:
   - Actualizar `get_user_with_permissions` (`app/auth/utils.py`, que ya usa `selectinload` evitando N+1) para cargar eficientemente `tenant_user -> tenant_user_roles -> role -> role_modules -> module` sin introducir N+1.
   - Resolver permisos efectivos sobre el `tenant_id` del JWT uniendo todos los roles activos asignados al `tenant_user` (`scope_all = True` gana sobre `False`).
   - Si viene `X-Active-Role`: validar que exista entre los roles activos de **ese `tenant_user` en ese tenant** y usar **únicamente la intersección** (solo ese rol, nunca otros ni permisos del Plan). Si no lo posee → `403`.
   - Establecer `scope_all_cv` en `TenantContext` para que `BaseRepository` y `do_orm_execute` filtren `created_by_id == user.id` cuando `scope_all == False` en `GET` (lista y detalle), `PATCH` y `DELETE`.

---

## 3. Diseño de Subscription & Feature Gating (`PlanGuard`)

### 3.1 Matriz de Estado de Pago (`Tenant.payment_state`)
| Estado | Lecturas (`GET`) | Escrituras (`POST/PATCH/DELETE`) | Endpoints de Facturación / Perfil |
|---|---|---|---|
| **`ACTIVO`** | ✅ Permitido | ✅ Permitido (sujeto a `Plan`) | ✅ Permitido |
| **`MOROSO`** | ✅ Permitido (`X-Subscription-Warning: PAST_DUE`) | ⚠️ Configurable: gracia de N días o solo lectura tras vencimiento | ✅ Permitido |
| **`SUSPENDIDO`** | ❌ `402/403` (`SUBSCRIPTION_SUSPENDED`) | ❌ `402/403` (`SUBSCRIPTION_SUSPENDED`) | ✅ Permitido |

### 3.2 Gating de Módulos (`Plan.module_access`) y Política de Downgrade
`Depends(require_plan_module("assistant_ai"))` / `require_plan_module("rounds")`:
- Si `module_access.get(key)` es `False` → `403` con código `PLAN_MODULE_NOT_INCLUDED` (aplica incluso a `is_owner`).
- **Política explícita de Downgrade**: al bajar de plan (ej. Pro → Free), **nunca borrar datos históricos**; aplicar **soft-block + solo lectura** sobre recursos que excedan los nuevos límites (`max_products`, `max_users`, módulos desactivados) hasta que el cliente archive excedentes o vuelva a subir de plan.

### 3.3 `QuotaService` Atómico (`pg_advisory_xact_lock`)
Dentro de la misma transacción UnitOfWork que inserta el registro:
- `check_user_quota` (activos en `tenant_user` + invitaciones pendientes vigentes vs `plan.max_users`)
- `check_product_quota` (vs `plan.max_products`)
- `check_storage_quota` (vs `plan.storage_limit_mb`)
- `check_ai_quota` (vs `plan.max_ai_queries_month`)

---

## 4. Rollback Runbook (Etapa 4)

- Si una política de `PlanGuard` bloquea por error al `Tenant #1`: verificar que el seed del Tenant #1 tiene el Plan `Enterprise / Founder` con todos los módulos en `true` y `payment_state = 'ACTIVO'`.
- Si `tenant_user_role` requiere rollback de esquema: mantener respaldo de la migración desde `user_role` (`downgrade` reconstruye `user_role`).

---

## 5. Criterios de Aceptación

- [ ] Admin en Tenant A puede tener rol solo lectura en Tenant B.
- [ ] Tenants no pueden editar ni borrar roles `is_system = True`, pero sí crear roles propios con el mismo `slug` que otro tenant.
- [ ] `X-Active-Role` funciona estrictamente como restricción (intersección) dentro del tenant activo.
- [ ] Owner en Plan Free recibe `403 PLAN_MODULE_NOT_INCLUDED` en módulos Pro.
- [ ] 5 invitaciones concurrentes con `max_users = 3` dejan pasar exactamente 3 y rechazan 2.
- [ ] `scope_all = False` restringe lectura/edición/borrado en `BaseRepository` a registros propios.
