# Etapa 4: RBAC Granular por Tenant + Subscription & Plan Gating

> **Objetivo**: Adaptar el sistema RBAC existente (`role`, `module`, `role_module`) para operar por tenant sin perder los roles base del sistema, e implementar la validación automática de **Planes, Cuotas y Estado de Pago** (`PlanGuard`).  
> **Dependencias**: Etapas 1, 2 y 3.

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `004-rbac` y `002-multi-tenancy-core`**:
  - Roles híbridos: roles de sistema (`tenant_id IS NULL`, `is_system = True`, inmutables por los tenants) + roles personalizados por tenant (`tenant_id = X`).
  - Permisos granulares por `module` + acción (`create`, `read`, `update`, `delete`) + scope (`scope_all: bool` → `ANY` vs `OWN`).
  - Regla de unión de permisos: si un usuario tiene múltiples roles activos en el tenant, `ANY` (`scope_all=True`) prevalece sobre `OWN` (`scope_all=False`).
  - Cuotas atómicas con lock consultivo en PostgreSQL (`SELECT pg_advisory_xact_lock(hashtextextended(tenant_id, 0))`) para evitar que 2 requests simultáneos superen `Plan.max_users`.
  - Bloqueo de `DELETE` o protección especial cuando actúa un `is_platform_admin` en soporte (auditoría obligatoria en `audit_log`).
- **Mejorado respecto a NestJS**:
  - **Implementación real de `PlanFeatureGuard` y `PaymentState`**: NestJS lo tenía en la Constitución pero aún no como Guard global. Aquí lo implementamos como dependency reutilizable junto con `PermissionChecker`.
  - **Conservamos la fortaleza de `uyuni-backend-py`**:
    - Manifiestos descentralizados (`app/core/manifests/`) para registrar módulos y permisos de forma declarativa.
    - Soporte a personificación controlada `X-Active-Role`, validando estrictamente que ese rol pertenezca al `tenant_user` **del tenant activo en el JWT** (no de otro tenant).
  - **Caché de resolución de permisos** (preparada para Redis en Etapa 6) para evitar consultas repetitivas de 4 JOINs en cada request HTTP.

---

## 2. Diseño de RBAC Multi-Tenant

### 2.1 Modelo de Roles y Asignaciones
- **`role`** (`tenant_id` nullable):
  - `is_system = True`, `tenant_id = NULL`: roles plantilla globales (`admin`, `vendedor`, `almacenero`, `auditor`). Ningún tenant puede editarlos ni borrarlos (`403`).
  - `is_system = False`, `tenant_id = <uuid>`: roles creados por un emprendimiento específico para sus necesidades. Aislados por tenant.
- **`role_module`**:
  - Mantiene `can_create`, `can_update`, `can_delete`, `scope_all` (y `can_read` implícito si la fila está activa, o explícito `can_read: bool` para mayor claridad).
  - **Sugerencia**: Vincular `role_module` por `role_id` (FK a `role.id`) además/en lugar de `role_slug`, porque distintos tenants pueden crear roles con el mismo slug (`"vendedor-senior"`). Para `module`, mantener `module_slug` porque `module` es un catálogo global del sistema.
- **`tenant_user_role`** (reemplaza/evoluciona a `user_role`):
  - Enlaza `tenant_user_id` ↔ `role_id` (`UNIQUE(tenant_user_id, role_id)`).
  - Garantiza por integridad referencial que un rol asignado pertenezca al sistema (`tenant_id IS NULL`) o al **mismo `tenant_id`** del `tenant_user`.

### 2.2 Flujo de `PermissionChecker` (`app/auth/permissions.py`)
1. Si `user.is_platform_admin` (en modo soporte auditado): permite lectura/soporte y registra entrada en `audit_log` (opcional: bloquear `DELETE` destructivos de negocio salvo endpoint explícito).
2. Si `tenant_user.is_owner`: tiene acceso administrativo completo al tenant dentro de los límites de su **Plan** (ojo: **un owner de un Plan Free NO puede acceder a módulos de Plan Pro aunque tenga rol Admin** — el Plan siempre acota al RBAC).
3. Para el resto de miembros:
   - Resolver mapa efectivo `dict[module_slug, EffectivePermission]` desde `tenant_user_role` + `role_module` (usando caché TTL e invalidación al modificar roles/asignaciones).
   - Si viene `X-Active-Role`, filtrar solo por ese rol validando que esté activo para ese `tenant_user`.
   - Setear `scope_all_cv.set(permission.scope_all)` en el `TenantContext` para que `BaseRepository` y `do_orm_execute` filtren `created_by_id == user.id` automáticamente cuando `scope_all == False`.

---

## 3. Diseño de Subscription & Feature Gating (`PlanGuard`)

### 3.1 Matriz de Estado de Pago (`Tenant.payment_state`)
| Estado | Lecturas (`GET`) | Escrituras (`POST/PATCH/DELETE`) | Endpoints de Facturación / Perfil |
|---|---|---|---|
| **`ACTIVO`** | ✅ Permitido | ✅ Permitido (sujeto a `Plan`) | ✅ Permitido |
| **`MOROSO`** | ✅ Permitido (con header/flag de advertencia `X-Subscription-Warning: PAST_DUE`) | ⚠️ Configurable: gracia de N días o solo lectura tras vencimiento | ✅ Permitido |
| **`SUSPENDIDO`** | ❌ `402/403` (`SUBSCRIPTION_SUSPENDED`) | ❌ `402/403` (`SUBSCRIPTION_SUSPENDED`) | ✅ Permitido ver estado y pagar |

### 3.2 Gating de Módulos (`Plan.module_access`)
Cada router o endpoint de módulo declara qué capacidad del plan requiere, por ejemplo:
- `Depends(require_plan_module("commerce"))`
- `Depends(require_plan_module("assistant_ai"))`
- `Depends(require_plan_module("rounds"))`

Si `tenant.plan.module_access.get(module_key)` es `False`, responde `403 Forbidden` con payload estructurado para el frontend Angular:
```json
{
  "code": "PLAN_MODULE_NOT_INCLUDED",
  "message": "El módulo 'assistant_ai' requiere un plan superior.",
  "current_plan": "Emprendedor",
  "required_feature": "assistant_ai"
}
```

### 3.3 Cuotas Cuantitativas con Lock Atómico
Helper reutilizable `QuotaService` usando `pg_advisory_xact_lock` dentro de `atomic()`:
- `check_user_quota(tenant_id)`: antes de crear `tenant_user` o `tenant_invitation` pendiente, compara activos + pendientes contra `plan.max_users`.
- `check_product_quota(tenant_id)`: antes de crear `commerce_product`, compara activos contra `plan.max_products`.
- `check_storage_quota(tenant_id, new_bytes)`: antes de subir a Cloudinary/S3 en `core/media`, verifica consumo acumulado contra `plan.storage_limit_mb`.
- `check_ai_quota(tenant_id)`: antes de invocar Groq/Mistral/Gemini en `commerce/assistant`, verifica consumo del mes actual contra `plan.max_ai_queries_month`.

*(Regla de downgrade: bajar de plan nunca borra datos históricos del cliente; solo bloquea nuevas creaciones por encima del límite o acceso a módulos no incluidos hasta que haga upgrade).*

---

## 4. Criterios de Aceptación de la Etapa 4

- [ ] Un usuario Admin en Tenant A puede tener solo rol Lector en Tenant B.
- [ ] Ningún tenant puede modificar o eliminar roles de sistema (`is_system = True`), pero sí crear/editar sus propios roles custom.
- [ ] Un `Admin` de un tenant en plan `Free` recibe `403 PLAN_MODULE_NOT_INCLUDED` al intentar usar el Copiloto IA o Rondas de Inversión si no están en `module_access`.
- [ ] Al lanzar 5 requests concurrentes para invitar usuarios con `max_users = 3`, exactamente 3 pasan y 2 reciben `403` por el lock atómico.
- [ ] Un usuario con `scope_all = False` solo ve sus propios registros (validado en `BaseRepository`), incluso con filtros o búsqueda global.
