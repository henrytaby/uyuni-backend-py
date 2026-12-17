# Etapa 1: Modelo de Datos SaaS y Migración Segura de Datos Reales

> **Objetivo**: Incorporar las entidades fundacionales de SaaS (`plan`, `tenant`, `tenant_user`, `tenant_invitation`) y añadir `tenant_id` a todas las tablas de dominio existentes **sin perder ni corromper un solo registro de tu negocio actual**.  
> **Dependencias**: Ninguna (primera etapa).  
> **Riesgo principal**: Migración destructiva o colisión de constraints `UNIQUE` en tablas con datos reales o soft-deletes.

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `002-multi-tenancy-core`**:
  - Entidad `Plan` con límites cuantitativos (`max_users`, `storage_limit`) y gates cualitativos (`module_access` JSONB).
  - Entidad `Tenant` con `slug`, `payment_state` (`ACTIVO`, `MOROSO`, `SUSPENDIDO`), fechas de suscripción e `is_active`.
  - Entidad `TenantUser` con membresía por tenant (`UNIQUE(tenant_id, user_id)`).
  - Índices únicos parciales (`WHERE is_active = true`) para convivir con soft-delete.
- **Mejorado respecto a NestJS**:
  - **Sin columna legacy `TenantUser.role` en texto plano**: En NestJS quedó un string `role = "EMPLEADO"` duplicado frente a `RoleAssignment`. Aquí nacemos directo con `tenant_user_role` apuntando a `role` para no tener dos fuentes de verdad.
  - **Onboarding real**: Incluimos `tenant_invitation` desde el modelo inicial para invitar usuarios que aún no tienen cuenta.
  - **Cuota de IA y Límites de Catálogo en `Plan`**: Además de `max_users` y `storage_limit`, agregamos `max_ai_queries_month` y `max_products` para monetizar el módulo `commerce/assistant` y `commerce_product`.

---

## 2. Nuevas Entidades y Campos (SQLModel, nombres en singular)

### 2.1 `plan` (Global)
| Columna | Tipo | Restricciones | Notas |
|---|---|---|---|
| `id` | `UUID` | PK (UUIDv7) | Hereda de `BaseModel` + `AuditMixin` |
| `name` | `VARCHAR(80)` | `NOT NULL` | Ej: `Free`, `Emprendedor`, `Pro`, `Enterprise` (único parcial `is_active=true`) |
| `slug` | `VARCHAR(50)` | `NOT NULL` | `free`, `pro`, `enterprise` |
| `tier_level` | `INT` | `NOT NULL` | `0`, `1`, `2`, `3` para comparar upgrades/downgrades |
| `max_users` | `INT` | `NOT NULL` | Límite de miembros activos en `tenant_user` |
| `max_products` | `INT` | `NOT NULL` | Límite de SKUs activos en `commerce_product` |
| `storage_limit_mb` | `BIGINT` | `NOT NULL` | Cuota de medios en Cloudinary/S3 |
| `max_ai_queries_month` | `INT` | `NOT NULL` | Cuota mensual del Copiloto IA |
| `module_access` | `JSONB` | `NOT NULL` | Ej: `{"commerce": true, "rounds": true, "assistant_ai": true, "tasks": true}` |
| `price_monthly` | `NUMERIC(10,2)` | `NULL` | Referencia comercial |
| `is_active` | `BOOLEAN` | `DEFAULT true` | Soft-delete |

### 2.2 `tenant` (Global)
| Columna | Tipo | Restricciones | Notas |
|---|---|---|---|
| `id` | `UUID` | PK | Hereda de `BaseModel` + `AuditMixin` |
| `plan_id` | `UUID` | FK → `plan.id`, `NOT NULL` | Plan activo |
| `name` | `VARCHAR(150)` | `NOT NULL` | Nombre del emprendimiento |
| `slug` | `VARCHAR(80)` | `NOT NULL` | Subdominio/identificador URL (único parcial `WHERE is_active = true`) |
| `payment_state` | `ENUM` | `ACTIVO \| MOROSO \| SUSPENDIDO` | Default `ACTIVO` |
| `subscription_start` | `TIMESTAMP` | `NULL` | Inicio ciclo |
| `subscription_end` | `TIMESTAMP` | `NULL` | Fin ciclo / gracia |
| `settings` | `JSONB` | `DEFAULT '{}'` | Moneda, timezone (`America/La_Paz`), branding, logo |
| `is_active` | `BOOLEAN` | `DEFAULT true` | Soft-delete |

### 2.3 `tenant_user` (Tenant-Scoped + RLS)
| Columna | Tipo | Restricciones | Notas |
|---|---|---|---|
| `id` | `UUID` | PK | Hereda de `BaseModel` + `AuditMixin` |
| `tenant_id` | `UUID` | FK → `tenant.id`, `NOT NULL` | Empresa |
| `user_id` | `UUID` | FK → `user.id`, `NOT NULL` | Usuario global |
| `is_owner` | `BOOLEAN` | `DEFAULT false` | Dueño principal del emprendimiento |
| `is_active` | `BOOLEAN` | `DEFAULT true` | Revocación de membresía |
| `joined_at` | `TIMESTAMP` | `DEFAULT now()` | Fecha de ingreso |
| — | `UNIQUE` | `(tenant_id, user_id)` | Un registro de membresía por usuario/empresa |

### 2.4 `tenant_invitation` (Tenant-Scoped + RLS)
- `id`, `tenant_id`, `email`, `role_id` (o `role_slug`), `token_hash` (único), `expires_at`, `accepted_at`, `invited_by_id`, `is_active`.

### 2.5 Evolución de `user` (Global)
- Agregar `is_platform_admin: bool = False` (diferenciar administrador de la plataforma SaaS de un admin de un emprendimiento).
- Mantener `username` temporalmente por compatibilidad con tu cliente actual, pero hacer `email` obligatorio y único (`WHERE is_active = true`).

---

## 3. Estrategia Zero-Data-Loss: Expand → Backfill → Contract (Alembic)

**Regla estricta**: Nunca ejecutes `add_column(..., nullable=False)` directo sobre tablas con datos en producción. Se divide en 3 pasos dentro de migraciones ordenadas (previo `pg_dump` obligatorio):

### Paso 1 — Expand (Tablas SaaS + Columnas `tenant_id` Nullable + Seed Tenant #1)
1. Crear tablas `plan`, `tenant`, `tenant_user`, `tenant_invitation`.
2. Insertar el Plan inicial (ej. `Enterprise / Founder`) y crear el **Tenant #1** (tu emprendimiento actual, ej. `slug = "uyuni-principal"`).
3. Migrar todos los `user` existentes creando su fila en `tenant_user` vinculada al `Tenant #1` (y marcando tu usuario principal como `is_owner = true` y opcionalmente `is_platform_admin = true`).
4. Agregar `tenant_id UUID NULL` (FK → `tenant.id`) a las 17 tablas operativas:
   - Core/Auth: `user_role` (o nueva `tenant_user_role`), `user_log_login`, `user_revoked_token`, `pending_asset_deletion`, `audit_log` (esta queda nullable permanente), `role` (queda nullable permanente), `role_module` (queda nullable permanente).
   - Tasks: `task`.
   - Commerce: `commerce_category`, `commerce_channel`, `commerce_storage_location`, `commerce_investment_round`, `commerce_batch`, `commerce_product_master`, `commerce_product_master_image`, `commerce_product_master_external_link`, `commerce_product`, `commerce_sale_number_sequence`, `commerce_sale`, `commerce_sale_item`.

### Paso 2 — Backfill (Asignar todos los datos reales al Tenant #1)
1. `UPDATE <tabla> SET tenant_id = '<TENANT_1_UUID>' WHERE tenant_id IS NULL;` para todas las tablas estrictamente tenant-scoped.
2. Para `role` y `role_module`: decidir explícitamente cuáles roles existentes pasan a ser **roles globales del sistema** (`tenant_id IS NULL`, ej. `admin`, `empleado`, `auditor`) y cuáles son custom del Tenant #1.
3. **Caso especial `commerce_sale_number_sequence`**:
   - Hoy tiene `name` como PK única (`models.py`).
   - Migrar a clave compuesta `(tenant_id, name)` manteniendo el `last_value` actual intacto para el Tenant #1 (ej. si vas por la venta #350, el Tenant #1 sigue en #351 y el Tenant #2 arrancará en #1).

### Paso 3 — Contract (Endurecimiento de Constraints e Índices)
1. Verificar con `SELECT count(*) FROM <tabla> WHERE tenant_id IS NULL` = 0 en todas las tablas obligatorias.
2. Alterar `tenant_id` a `NOT NULL` en todas las tablas estrictamente tenant-scoped.
3. **Reemplazar `UNIQUE` globales por `UNIQUE` por Tenant (parciales donde aplique soft-delete)**:
   - `commerce_sale.sale_number` → `UNIQUE (tenant_id, sale_number)`.
   - `commerce_product.sku` (si existe único) → `CREATE UNIQUE INDEX uq_product_tenant_sku ON commerce_product (tenant_id, sku) WHERE is_active = true;` (o por `deleted_at IS NULL` según el modelo de borrado de cada tabla).
   - `commerce_category.name`, `commerce_channel.name`, `commerce_storage_location.name`, `commerce_product_master.code` → `UNIQUE` por `(tenant_id, campo)` (parcial si hay soft-delete).
   - `role.slug` / `role.name` → permitir mismo `slug` en distintos tenants (`UNIQUE (tenant_id, slug) WHERE tenant_id IS NOT NULL`, más `UNIQUE (slug) WHERE tenant_id IS NULL` para roles de sistema).
4. Crear índices compuestos con `tenant_id` primero para rendimiento multi-tenant:
   - `INDEX (tenant_id, created_at DESC)`
   - `INDEX (tenant_id, is_active)` (en tablas con `is_active`)
   - `INDEX (tenant_id, created_by_id)` (acelera el filtro `scope_all = False` de RBAC).

---

## 4. Mixin Reutilizable en SQLModel

Crear en `app/models/mixins.py`:

```python
class TenantMixin(SQLModel):
    """Mixin para entidades estrictamente aisladas por tenant."""
    tenant_id: uuid.UUID = Field(
        foreign_key="tenant.id",
        nullable=False,
        index=True,
    )
```

Y un registro explícito en `app/core/tenancy/models_registry.py` (análogo a `tenant-scoped-models.ts` de NestJS) con:
- `TENANT_SCOPED_MODELS` (obligatorias)
- `NULLABLE_TENANT_MODELS` (`Role`, `RoleModule`, `AuditLog`)
- `GLOBAL_MODELS` (`Plan`, `Tenant`, `User`, `ModuleGroup`, `Module`, `RefreshToken`)

---

## 5. Criterios de Aceptación de la Etapa 1

- [ ] Backup completo (`pg_dump`) probado y restaurable antes de tocar producción.
- [ ] `venv/bin/alembic upgrade head` ejecuta limpio sobre una copia de tu base de datos real de producción.
- [ ] El 100% de tus productos, lotes, rondas y ventas actuales quedan asignados al `Tenant #1` y conservan sus UUIDs y correlativos (`sale_number`).
- [ ] Es posible insertar dos `commerce_sale` con `sale_number = 1` en dos `tenant_id` distintos sin violar constraints, pero falla si pertenecen al mismo `tenant_id`.
- [ ] `venv/bin/pytest` sigue pasando en verde tras adaptar `TenantMixin` en los modelos.
