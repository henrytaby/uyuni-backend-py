# Etapa 1: Modelo de Datos SaaS y Migración Segura de Datos Reales

> **Objetivo**: Incorporar las entidades fundacionales de SaaS (`plan`, `tenant`, `tenant_user`, `tenant_invitation`), migrar las FKs de `role_slug` a `role_id`, y añadir `tenant_id` a las tablas existentes **sin perder datos reales ni bloquear escrituras de producción**.  
> **Dependencias**: Ninguna (primera etapa).  
> **Riesgo principal**: Bloqueo de tablas del POS en producción durante backfill/índices, o fallo de Postgres al cambiar `UNIQUE(slug)` por `UNIQUE(tenant_id, slug)` si aún existen FKs a `role.slug`.

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `002-multi-tenancy-core`**:
  - `Plan` (`max_users`, `storage_limit_mb`, `module_access` JSONB), `Tenant` (`slug`, `payment_state`: `ACTIVO | MOROSO | SUSPENDIDO`), `TenantUser` (`UNIQUE(tenant_id, user_id)`) e índices únicos parciales (`WHERE is_active = true`).
- **Mejorado y corregido frente a bloqueantes reales**:
  1. **Fix B3 — Eliminar FKs a `role.slug` desde esta etapa**: Hoy [`RoleModule.role_slug`](../../../app/models/role.py#L31) y [`UserRole.role_slug`](../../../app/models/user.py#L76) apuntan por FK a `role.slug` (`unique=True`). Como en multi-tenant distintos tenants pueden usar el mismo slug de rol, **esta etapa migra esas relaciones a `role_id` (FK → `role.id`)** antes de cambiar la unicidad de `role.slug`.
  2. **Fix B4 — Migración No-Bloqueante**: Backfill por lotes (`LIMIT N`), `CREATE INDEX CONCURRENTLY` con `autocommit_block()` en Alembic (PostgreSQL), y prueba cronometrada sobre copia de la base real.
  3. **Sin columna legacy `TenantUser.role` en texto plano** + inclusión de `tenant_invitation` y cuotas de IA/productos en `plan`.

---

## 2. Nuevas Entidades y Evolución del Esquema (23 tablas actuales → SaaS)

### 2.1 Tablas Nuevas (nombres en singular)
- **`plan`** (Global): `id`, `name`, `slug`, `tier_level`, `max_users`, `max_products`, `storage_limit_mb`, `max_ai_queries_month`, `module_access` (JSONB), `price_monthly`, `is_active` + `AuditMixin`.
- **`tenant`** (Global): `id`, `plan_id` (FK `plan.id`), `name`, `slug`, `payment_state` (`ACTIVO|MOROSO|SUSPENDIDO`), `subscription_start`, `subscription_end`, `settings` (JSONB), `is_active` + `AuditMixin`.
- **`tenant_user`** (Tenant-Scoped): `id`, `tenant_id` (FK `tenant.id`), `user_id` (FK `user.id`), `is_owner`, `is_active`, `joined_at`, `UNIQUE(tenant_id, user_id)` + `AuditMixin`.
- **`tenant_invitation`** (Tenant-Scoped): `id`, `tenant_id`, `email`, `role_id` (FK `role.id`), `token_hash` (único), `expires_at`, `accepted_at`, `invited_by_id`, `is_active` + `AuditMixin`.

### 2.2 Clasificación Exacta de las 23 Tablas Existentes
- **3 Globales sin `tenant_id`**: `user` (agregar `is_platform_admin: bool = False`, mantener `username` nullable/legacy), `module_group`, `module`.
- **4 Híbridas con `tenant_id` nullable**:
  - `role` (`is_system: bool = False`, `tenant_id` nullable), `role_module` (`tenant_id` nullable, **migra FK `role_slug` → `role_id`**).
  - `audit_log` (`tenant_id` nullable para eventos pre-auth/plataforma).
  - `user_log_login` (`tenant_id` nullable porque un intento fallido ocurre antes de resolver tenant).
- **16 Estrictamente Tenant-Scoped (`tenant_id NOT NULL`)**:
  - `user_role` (migra FK `role_slug` → `role_id` y agrega `tenant_id` / prepara evolución a `tenant_user_role` en Etapa 4), `user_revoked_token`, `pending_asset_deletion`, `task`, y las 12 tablas de `commerce_*` (`commerce_category`, `commerce_channel`, `commerce_storage_location`, `commerce_investment_round`, `commerce_batch`, `commerce_product_master`, `commerce_product_master_image`, `commerce_product_master_external_link`, `commerce_product`, `commerce_sale_number_sequence`, `commerce_sale`, `commerce_sale_item`).

---

## 3. Estrategia Zero-Data-Loss & Zero-Downtime (Expand → Backfill → Contract)

> **Pre-requisito**: Declarar `MIGRATION_DATABASE_URL: str | None = None` en `app/core/config.py` y `.env.example`; `alembic/env.py` debe leer `settings.MIGRATION_DATABASE_URL or settings.DATABASE_URL` (e importar todos los modelos nuevos). Desactivar `create_db_and_tables()` en `app/main.py` cuando `ENVIRONMENT == "production"`.

### Migración A — Expand (Rápida, sin locks largos)
0. **Auditoría previa de esquema**: listar todas las PKs y FKs reales de las 23 tablas para confirmar que no existan restricciones ocultas ni dependencias adicionales a `role.slug` o PKs simples que requieran volverse compuestas.
1. Crear `plan`, `tenant`, `tenant_user`, `tenant_invitation`.
2. Insertar Plan inicial (`Enterprise / Founder`) y **Tenant #1** (tu negocio actual).
3. Poblar `tenant_user` para todos los usuarios existentes asignados al Tenant #1 (marcando tu usuario principal como `is_owner = True`).
4. Agregar `tenant_id UUID NULL` (sin `NOT NULL` todavía) a las **20 tablas** que llevan `tenant_id` (4 híbridas + 16 estrictas), usando FK `NOT VALID` en Postgres si se requiere evitar validación de escaneo completo inmediato.
5. Agregar `role_id UUID NULL` (FK → `role.id`) a `role_module` y `user_role` (`is_system BOOLEAN DEFAULT false` en `role`).

### Migración B — Backfill Batcheado (No-bloqueante)
1. **Backfill de `role_id`**:
   - Actualizar `role_module.role_id` y `user_role.role_id` haciendo match con `role.slug`.
   - Marcar roles base existentes como `is_system = True` (`tenant_id = NULL`) si son plantillas globales.
2. **Backfill de `tenant_id` por lotes** (para evitar bloquear escrituras del POS):
   - En PostgreSQL, actualizar en bucle por lotes (`LIMIT 5000` usando `ctid` o `id` hasta `rowcount == 0` con `COMMIT` entre lotes o pausa breve si hay tráfico) asignando `<TENANT_1_UUID>` en las 16 tablas estrictas y en registros históricos de `audit_log` / `user_log_login`.
3. **Secuencia de ventas `commerce_sale_number_sequence`**:
   - Agregar `tenant_id` con `<TENANT_1_UUID>`, cambiar PK a `(tenant_id, name)` manteniendo exactamente el `last_value` actual para el Tenant #1.
4. **Actualizar estadísticas (`ANALYZE`)**: en PostgreSQL, ejecutar `ANALYZE` sobre las tablas afectadas al concluir el backfill para que el query planner use estadísticas frescas antes de crear índices.

### Migración C — Índices Concurrentes y Contract
1. **Índices fuera de transacción (`CONCURRENTLY` en PostgreSQL)**:
   - Usar `with op.get_context().autocommit_block():` (solo cuando `dialect.name == "postgresql"`) para crear `CREATE INDEX CONCURRENTLY`:
     - Índices compuestos `(tenant_id, created_at DESC)`, `(tenant_id, is_active)`, `(tenant_id, created_by_id)`.
     - Índices únicos parciales por tenant (`WHERE is_active = true` donde aplique soft-delete): `commerce_sale(tenant_id, sale_number)`, `commerce_product(tenant_id, sku)`, `commerce_category(tenant_id, name)`, `commerce_channel(tenant_id, name)`, `commerce_storage_location(tenant_id, name)`, `commerce_product_master(tenant_id, code)`, `role(tenant_id, slug) WHERE tenant_id IS NOT NULL` y `role(slug) WHERE tenant_id IS NULL`.
2. **Eliminar FKs viejas y endurecer (`Contract`)**:
   - Verificar que `count(*) WHERE role_id IS NULL` sea 0 en `role_module`/`user_role`, dropear FKs/columnas `role_slug` y `UNIQUE` globales viejos.
   - Verificar que `count(*) WHERE tenant_id IS NULL` sea 0 en las 16 tablas estrictas, ejecutar `ALTER TABLE ... ALTER COLUMN tenant_id SET NOT NULL` (y `VALIDATE CONSTRAINT` si se usaron FKs `NOT VALID`).

---

## 4. Mixin Reutilizable en SQLModel

- `TenantMixin` en `app/models/mixins.py`.
- `app/core/tenancy/models_registry.py` clasificando explícitamente las 23 tablas actuales + nuevas.

---

## 5. Rollback Runbook (Etapa 1)

1. **Antes de ejecutar en producción**: tomar snapshot/backup `pg_dump -Fc` y cronometrar la migración completa sobre una copia (branch de Neon o `uyuni_test` local).
2. **Si falla en Paso A o B (antes de Contract)**: Ninguna columna vieja (`role_slug`) ni dato fue borrado; basta ejecutar `alembic downgrade <rev_anterior>` o restaurar el snapshot. La app actual sigue operando normalmente.
3. **Si falla en Paso C (índices `CONCURRENTLY`)**: Un `CREATE INDEX CONCURRENTLY` fallido deja un índice `INVALID` en Postgres; eliminarlo con `DROP INDEX CONCURRENTLY IF EXISTS ...` sin bloquear la tabla, corregir y reintentar.
4. **Si se requiere revertir tras Paso C**: Restaurar el backup `pg_dump` previo (ventana controlada) o ejecutar el `downgrade` que reconstruye `role_slug` desde `role_id` antes de eliminar `tenant_id`.

---

## 6. Criterios de Aceptación

- [ ] Prueba cronometrada exitosa de `alembic upgrade head` sobre una copia real de tu base de producción.
- [ ] `RoleModule` y `UserRole` operan 100% con `role_id` sin FKs a `role.slug`.
- [ ] El 100% de tus datos actuales queda en Tenant #1 conservando UUIDs y `sale_number` actual.
- [ ] `venv/bin/pytest` pasa en verde.
