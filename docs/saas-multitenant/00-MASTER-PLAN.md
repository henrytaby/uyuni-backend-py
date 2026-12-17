# Plan Maestro: Evolución de `uyuni-backend-py` a SaaS Multi-Tenant Enterprise

> **Estado**: Planificación (Pre-implementación)  
> **Objetivo**: Convertir el backend productivo actual ([`uyuni-backend-py`](../../README.md)) en una plataforma **SaaS Multi-Tenant de nivel Enterprise**, protegiendo al 100% los datos reales de la operación actual y adoptando lo mejor de la arquitectura diseñada en `uyuni-backend-nestjs-saas` (corrigiendo sus brechas detectadas).

---

## 1. Estrategia Elegida y Por Qué Funciona

En lugar de reescribir desde cero en NestJS todo el dominio comercial ya validado en producción (`commerce`, tri-precio, lotes, rondas de inversión, POS, copiloto IA, ETL), **evolucionamos `uyuni-backend-py` por etapas incrementales**:

1. **Cero pérdida de funcionalidades**: Se conserva todo el módulo `commerce`, `tasks`, `core`, `media`, `catalogs`, `audit` y el copiloto IA.
2. **Cero pérdida de datos reales**: La base actual de tu negocio pasa a ser el **Tenant #1** mediante migraciones Alembic seguras (*Expand → Backfill → Contract*).
3. **Paridad Enterprise real**: Se incorporan los mecanismos de seguridad y gobernanza de `uyuni-backend-nestjs-saas` (aislamiento en 2 capas ORM + PostgreSQL RLS, `Plan` + cuotas atómicas, RBAC por tenant, refresh rotation con detección de reuso, tests anti-fuga en PostgreSQL real) **y se corrigen las brechas que aún tenía el prototipo NestJS** (Redis distribuido en lugar de `Map` en memoria, preservación de `tenant_id` en refresh rotation, `PlanFeatureGuard`, `Idempotency-Key` y CDC transaccional).

---

## 2. Arquitectura Objetivo (Request → Persistencia)

```mermaid
flowchart TB
    Client["Clientes (Angular 21 / POS / PWA)"] --> API["FastAPI (/api/v1 + compat /api)"]
    API --> MW["Middleware: RequestID + Structured Logging (structlog)"]
    MW --> RL["RateLimit (Redis por IP / tenant_id / plan)"]
    RL --> AUTH["1. Auth Dependency: JWT verificado (sub, tenant_id, is_platform_admin)"]
    AUTH --> CTX["ContextVar: TenantContext (solo desde JWT firmado, anti-spoofing)"]
    CTX --> TG["2. TenantGuard: Membresía activa en TenantUser (cache Redis)"]
    TG --> PG["3. PlanGuard: PaymentState (ACTIVO/MOROSO/SUSPENDIDO) + module_access"]
    PG --> RBAC["4. PermissionChecker: module + action + scope_all (ANY/OWN)"]
    RBAC --> IDEMP["Idempotency Dependency (en POST/PATCH críticos)"]
    IDEMP --> SVC["Application Services / Use Cases (SOLID + Domain Events)"]
    SVC --> REPO["TenantScopedRepository / BaseRepository[T]"]
    REPO --> ORM["SQLAlchemy Hooks: do_orm_execute + before_flush + after_flush (CDC)"]
    ORM --> DB[("PostgreSQL 16+ con RLS (SET LOCAL app.tenant_id)")]
```

---

## 3. Mapa de Etapas (Un Archivo por Etapa)

| Etapa | Documento | Foco Principal | Entregable Verificable |
|---|---|---|---|
| **01** | [01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md](./01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md) | Tablas SaaS (`plan`, `tenant`, `tenant_user`, `tenant_invitation`) + backfill seguro del Tenant #1 en las 23 tablas existentes + índices únicos parciales | Migración Alembic reversible con datos reales intactos bajo Tenant #1 |
| **02** | [02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md](./02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md) | `TenantContext` (`ContextVar`), hooks SQLAlchemy fail-closed (`do_orm_execute` / `before_flush`), PostgreSQL RLS (`SET LOCAL`) y suite PostgreSQL anti-fugas (sin Docker) | Tests automáticos probando que Tenant A jamás lee/escribe datos de Tenant B + gate CI de cobertura RLS |
| **03** | [03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md](./03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md) | Login por email (compatible con username legacy), `switch-tenant`, `refresh_token` con rotación + familia + preservación de `tenant_id`, invitaciones y lockout | Flujo multi-tenant completo sin regresión de sesión al rotar token |
| **04** | [04-ETAPA-RBAC-Y-PLAN-GATING.md](./04-ETAPA-RBAC-Y-PLAN-GATING.md) | Roles globales + custom por tenant (`tenant_user_role`), `scope_all` en repositorio, `PlanFeatureGuard`, estados de pago y cuotas atómicas (`pg_advisory_xact_lock`) | Un tenant Free/Suspendido recibe 403/402 en módulos/cuotas bloqueados; un Empleado con `scope_all=False` solo ve sus registros |
| **05** | [05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md](./05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md) | Adaptación de `commerce` (folio por tenant, tri-precio, stock, catálogo público por `tenant_slug`, Copiloto IA con cuota), `media` (cuota almacenamiento) y ETLs + refactor SOLID/Clean Architecture | Operación comercial multi-empresa completa y desacoplada por eventos |
| **06** | [06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md](./06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md) | Redis distribuido, `Idempotency-Key`, colas asíncronas (`ARQ`/`Taskiq`), rate limit por tenant, `/health/ready`, OpenTelemetry y API versioning `/api/v1` | Backend listo para escalar horizontalmente con observabilidad SRE |

---

## 4. Clasificación Completa de las 23 Tablas Actuales + Nuevas Tablas SaaS

Para no dejar ni una tabla sin gobierno claro, esta es la clasificación exacta del esquema actual de `uyuni-backend-py`:

### A. Tablas Nuevas (Core SaaS — Etapa 1 y 3)
| Tabla | Scope | Propósito |
|---|---|---|
| `plan` | Global | Tiers comerciales (`Free`, `Pro`, `Enterprise`), `max_users`, `storage_limit`, `max_ai_queries`, `module_access` (JSONB), precio |
| `tenant` | Global | Cada emprendimiento cliente (`name`, `slug`, `plan_id`, `payment_state`, `subscription_start`, `subscription_end`, `settings`) |
| `tenant_user` | Tenant (`tenant_id` NOT NULL + RLS) | Membresía del usuario en un tenant (`tenant_id`, `user_id`, `is_active`, `joined_at`) |
| `tenant_invitation` | Tenant (`tenant_id` NOT NULL + RLS) | Invitaciones pendientes por email con token firmado y expiración |
| `refresh_token` | Global (con `tenant_id` nullable) | Rotación segura, detección de reuso (`replaced_by_id`) y preservación del tenant activo |

### B. Tablas Existentes Globales / Híbridas
| Tabla actual | Clasificación Objetivo | Cambio Necesario |
|---|---|---|
| `user` | **Global** | Mantener identidad única global; agregar `is_platform_admin`; hacer `email` clave principal de login manteniendo `username` opcional/legacy |
| `module_group`, `module` | **Global** | Catálogo maestro de módulos del sistema (sincronizado por `manifest.py`) |
| `role`, `role_module` | **Híbrida** (`tenant_id` nullable) | `tenant_id IS NULL` = roles base del sistema (`Admin`, `Empleado`, `Auditor`, protegidos); `tenant_id = X` = roles custom del tenant |
| `audit_log` | **Híbrida** (`tenant_id` nullable) | Agregar `tenant_id` e índices `(tenant_id, timestamp)` + protección append-only; `NULL` solo para eventos pre-auth/plataforma |

### C. Tablas Existentes Estrictamente Tenant-Scoped (`tenant_id NOT NULL` + RLS)
| Módulo | Tablas | Notas Críticas de Migración |
|---|---|---|
| **Core / Auth** | `user_role` (evoluciona a `tenant_user_role`), `user_log_login`, `user_revoked_token`, `pending_asset_deletion` | `user_role` debe ligarse al `tenant_id` (o `tenant_user_id`) para que un usuario sea Admin en su empresa A y Lector en la empresa B |
| **Tasks** | `task` | Agregar `tenant_id` + índice `(tenant_id, created_by_id)` para `scope_all` |
| **Commerce** | `commerce_category`, `commerce_channel`, `commerce_storage_location`, `commerce_investment_round`, `commerce_batch`, `commerce_product_master`, `commerce_product_master_image`, `commerce_product_master_external_link`, `commerce_product`, `commerce_sale_number_sequence`, `commerce_sale`, `commerce_sale_item` | **Crítico**: `commerce_sale_number_sequence` pasa a ser secuencia por `(tenant_id, name)` y `sale_number` único por `(tenant_id, sale_number)`. Todos los `UNIQUE` globales (`sku`, `code`, `name`) pasan a ser únicos parciales por `(tenant_id, campo) WHERE is_active = true` |

---

## 5. Qué Mejoramos Respecto al Prototipo de NestJS

| Aspecto | Qué tenía `uyuni-backend-nestjs-saas` | Cómo lo mejoramos en `uyuni-backend-py` |
|---|---|---|
| **Caché de `TenantGuard` y RBAC** | `Map` local en memoria (se desincroniza con >1 réplica) | **Redis** con TTL corto + invalidación inmediata por evento interno cuando cambia rol o membresía |
| **Refresh Token Rotation** | Al rotar tomaba `activeMemberships[0]` y perdía el tenant cambiado con `switchTenantContext` | Guardar `tenant_id` en `refresh_token` y validarlo al rotar |
| **CDC Transaccional** | En modelos tenant-scoped corría fuera de la transacción de escritura | Mantener `after_flush` de SQLAlchemy (`app/core/audit/hooks.py`) dentro de la **misma transacción** |
| **Feature Gating por Plan** | Definido en Constitución, sin Guard implementado | Implementar `PlanGuard` + `PaymentState` desde la Etapa 4 |
| **Idempotencia** | Definida en Constitución, sin implementar | Implementar `Idempotency-Key` en Etapa 6 antes de escalar ventas/cobros |
| **Validación de RLS en CI** | Política RLS escrita a mano por migración | Test automático en Pytest que verifica que **100% de tablas con `tenant_id`** tengan `rowsecurity = true` y `FORCE ROW LEVEL SECURITY` |

---

## 6. Reglas de Oro Durante Toda la Implementación

1. **Nunca romper producción**: Toda etapa debe dejar el flujo de tu negocio actual (`Tenant #1`) 100% operativo y con los tests existentes en verde.
2. **Prohibido SQLite para probar RLS**: Los tests unitarios rápidos siguen en SQLite in-memory, pero **todo test de aislamiento, RLS, locks y `pg_trgm` corre contra PostgreSQL real** vía `TEST_DATABASE_URL` (PostgreSQL local `uyuni_test` o branch de Neon en dev, y `services: postgres:16` gratis en GitHub Actions, sin requerir Docker en tu PC ni en el VPS).
3. **Un PR / cambio por etapa**: No mezclar migración de datos con cambios de auth o refactors de comercio en el mismo paso.
4. **Respetar `AGENTS.md`**: Prefijo `venv/bin/...`, nombres de tablas en singular, `BaseFilterParams` / `FilterSpec` sin duplicar lógica, Alembic para todo cambio de esquema y `structlog` para trazabilidad.
