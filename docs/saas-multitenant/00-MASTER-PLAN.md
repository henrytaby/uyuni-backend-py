# Plan Maestro: Evolución de `uyuni-backend-py` a SaaS Multi-Tenant Enterprise

> **Estado**: Planificación Auditada (Lista para ejecución por etapas)  
> **Objetivo**: Convertir el backend productivo actual ([`uyuni-backend-py`](../../README.md)) en una plataforma **SaaS Multi-Tenant de nivel Enterprise**, protegiendo al 100% los datos reales de la operación actual, tomando lo mejor de `uyuni-backend-nestjs-saas` y corrigiendo las brechas detectadas en ambos proyectos.

---

## 1. Estrategia Elegida y Por Qué Funciona

En lugar de reescribir desde cero en NestJS todo el dominio comercial ya validado en producción (`commerce`, tri-precio, lotes, rondas de inversión, POS, copiloto IA), **evolucionamos `uyuni-backend-py` por etapas incrementales**:

1. **Cero pérdida de funcionalidades**: Se conserva todo el módulo `commerce`, `tasks`, `core`, `media`, `catalogs`, `audit` y el copiloto IA. *(Nota: la migración desde hojas de cálculo ya quedó superada y no forma parte del alcance).*
2. **Cero pérdida de datos reales ni downtime**: La base actual de tu negocio pasa a ser el **Tenant #1** mediante migraciones Alembic no-bloqueantes (*Expand → Backfill batcheado → `CREATE INDEX CONCURRENTLY` → Contract*).
3. **Aislamiento real verificable (sin huecos)**:
   - **UnitOfWork (Etapa 1.5)** antes de activar RLS, eliminando `commit()` sueltos dentro de `BaseRepository` que borrarían `SET LOCAL`.
   - **ORM Fail-Closed (Etapa 2)** cubriendo tanto `SELECT` como **Bulk DML** (`insert(...)` / `update(...)` / `delete(...)`) y `before_flush`.
   - **PostgreSQL RLS + Startup Guard** que aborta si el rol de app tiene `SUPERUSER` o `BYPASSRLS`, más triggers DB para `tenant_id` inmutable y `audit_log` append-only.
   - **Idempotencia POS desde Etapa 5** junto con la adaptación de ventas.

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
    RBAC --> IDEMP["Idempotency Dependency (en POST /commerce/sales y mutaciones críticas)"]
    IDEMP --> UOW["UnitOfWork: 1 transacción por caso de uso (sin commits en repos)"]
    UOW --> SVC["Application Services / Use Cases (SOLID + Outbox Transaccional)"]
    SVC --> REPO["BaseRepository[T] (scope_all + filtros declarativos)"]
    REPO --> ORM["SQLAlchemy Hooks: after_begin + do_orm_execute (SELECT/INSERT/UPDATE/DELETE) + before_flush + after_flush (CDC)"]
    ORM --> DB[("PostgreSQL 16+ con FORCE RLS (SET LOCAL app.tenant_id) + Triggers inmutabilidad")]
```

---

## 3. Mapa de Etapas (Un Archivo por Etapa)

| Etapa | Documento | Foco Principal | Entregable Verificable |
|---|---|---|---|
| **01** | [01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md](./01-ETAPA-MODELO-SAAS-Y-MIGRACION-DATOS.md) | Tablas SaaS (`plan`, `tenant`, `tenant_user`, `tenant_invitation`), migrar `role_slug` → `role_id`, backfill batcheado del Tenant #1 e índices `CONCURRENTLY` | Migración Alembic no-bloqueante con datos reales intactos bajo Tenant #1 + prueba cronometrada |
| **01B (1.5)** | [01B-ETAPA-UNIT-OF-WORK-Y-TRANSACCIONES.md](./01B-ETAPA-UNIT-OF-WORK-Y-TRANSACCIONES.md) | **UnitOfWork**: frontera de 1 transacción por caso de uso, eliminar `commit()` internos en `BaseRepository` y unificar `atomic()` | Ningún repositorio hace `commit()` propio; `SET LOCAL` sobrevive durante todo el request |
| **02** | [02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md](./02-ETAPA-AISLAMIENTO-TENANT-ORM-Y-RLS.md) | `TenantContext` (`ContextVar`), `after_begin` + `do_orm_execute` (SELECT + **Bulk INSERT/UPDATE/DELETE**) + `before_flush`, PostgreSQL `FORCE RLS`, Startup Guard `BYPASSRLS`, triggers (`tenant_id` inmutable y `audit_log` append-only) y suite PostgreSQL sin Docker | Tests anti-fuga (incluyendo bulk DML) + gate CI de cobertura RLS en PostgreSQL real |
| **03** | [03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md](./03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md) | Login por email (compatible username legacy), `switch-tenant`, `refresh_token` con `FOR UPDATE` + familia + preservación de `tenant_id`, invitaciones single-use atómicas y cifrado MFA separado | Flujo multi-tenant concurrente sin race conditions ni pérdida de contexto al rotar |
| **04** | [04-ETAPA-RBAC-Y-PLAN-GATING.md](./04-ETAPA-RBAC-Y-PLAN-GATING.md) | Roles globales + custom por tenant (`tenant_user_role`), `X-Active-Role` como intersección estricta, `scope_all` en repositorio, `PlanGuard`, `PaymentState` y `QuotaService` con locks | Tenant Free/Suspendido recibe 403/402; `scope_all=False` filtra en repositorio |
| **05** | [05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md](./05-ETAPA-MODULOS-COMERCIO-CLEAN-ARCH.md) | `commerce` (folio por tenant con lock explícito, **Idempotency-Key en ventas POS**, `assert_same_tenant`, catálogo público por `tenant_slug`, Copiloto IA con cuota), `media`, `tasks` y Outbox Transaccional | Operación comercial multi-empresa segura frente a reintentos y sin acoplamiento |
| **06** | [06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md](./06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md) | Redis distribuido (compatible `--workers 2`), caché + invalidación, rate limit por `tenant_id`, colas **`ARQ`** procesando Outbox/emails, pool configurable, security headers, graceful shutdown, SRE y `/api/v1` | Backend escalable horizontalmente con observabilidad SRE |
| **07** | [07-ETAPA-OFFBOARDING-Y-AUDITORIA-PLATAFORMA.md](./07-ETAPA-OFFBOARDING-Y-AUDITORIA-PLATAFORMA.md) | Exportación de datos del tenant, offboarding / retención / anonimización fiscal / purga verificable, panel y auditoría de `is_platform_admin` | Ciclo de vida completo SaaS y cumplimiento operativo |
| **ADRs** | [08-ADRS.md](./08-ADRS.md) | Architecture Decision Records (formato MADR, `ADR-001` a `ADR-010`) | Trazabilidad histórica de decisiones técnicas |

---

## 4. Inventario Exacto de las 23 Tablas Actuales + Nuevas Tablas SaaS

### A. Tablas Nuevas (Core SaaS)
| Tabla | Scope | Etapa | Propósito |
|---|---|---|---|
| `plan` | Global | 01 | Tiers comerciales (`Free`, `Pro`, `Enterprise`), `max_users`, `max_products`, `storage_limit_mb`, `max_ai_queries_month`, `module_access` (JSONB) |
| `tenant` | Global | 01 | Cada emprendimiento cliente (`name`, `slug`, `plan_id`, `payment_state`, `subscription_start`, `subscription_end`, `settings`) |
| `tenant_user` | Tenant (`tenant_id` NOT NULL + RLS) | 01 | Membresía del usuario en un tenant (`tenant_id`, `user_id`, `is_owner`, `is_active`, `joined_at`) |
| `tenant_invitation` | Tenant (`tenant_id` NOT NULL + RLS) | 01 | Invitaciones pendientes por email (`token_hash`, `expires_at`, `accepted_at`) |
| `refresh_token` | Global (con `tenant_id` nullable) | 03 | Rotación segura con `FOR UPDATE`, detección de reuso (`replaced_by_id`) y preservación de `tenant_id` |
| `idempotency_record` | Tenant (`tenant_id` NOT NULL + RLS) | 05 | Persistencia de respuestas idempotentes para `POST /commerce/sales` y mutaciones críticas |

### B. Tablas Existentes — 3 Globales (sin `tenant_id`)
- `user`: identidad única global + `is_platform_admin` + `email` obligatorio (manteniendo `username` legacy temporal).
- `module_group`, `module`: catálogo maestro de módulos del sistema sincronizado por `manifest.py`.

### C. Tablas Existentes — 4 Híbridas (`tenant_id` nullable)
- `role`, `role_module`: `tenant_id IS NULL` = roles base del sistema (`is_system=True`); `tenant_id = X` = roles custom del emprendimiento. **En Etapa 1 se migra la FK `role_slug` → `role_id`**.
- `audit_log`: auditoría CDC con `tenant_id` nullable (eventos pre-auth/plataforma) + protección **append-only** real en DB (`REVOKE UPDATE, DELETE` + trigger).
- `user_log_login`: bitácora de intentos de login (`tenant_id` nullable porque un intento fallido ocurre antes de resolver el tenant).

### D. Tablas Existentes — 16 Estrictamente Tenant-Scoped (`tenant_id NOT NULL` + RLS + `FORCE RLS`)
1. `user_role` → evoluciona a `tenant_user_role` (Etapa 1 / 4)
2. `user_revoked_token`
3. `pending_asset_deletion`
4. `task`
5–16. **12 tablas de `commerce_*`**: `commerce_category`, `commerce_channel`, `commerce_storage_location`, `commerce_investment_round`, `commerce_batch`, `commerce_product_master`, `commerce_product_master_image`, `commerce_product_master_external_link`, `commerce_product`, `commerce_sale_number_sequence` (PK compuesta `(tenant_id, name)`), `commerce_sale`, `commerce_sale_item`.

*(Verificación: `3 globales + 4 híbridas + 16 estrictas = 23 tablas exactas` del esquema actual).*

---

## 5. Reglas de Oro Durante Toda la Implementación

1. **Nunca romper producción**: Toda etapa debe dejar el flujo de tu negocio actual (`Tenant #1`) 100% operativo, contar con un **Rollback Runbook** explícito y mantener los tests en verde.
2. **Prohibido SQLite para probar RLS/Locks**: Los tests unitarios rápidos siguen en SQLite in-memory, pero **todo test de aislamiento, bulk DML, RLS, locks y `pg_trgm` corre contra PostgreSQL real** vía `TEST_DATABASE_URL` (PostgreSQL local `uyuni_test` o Neon branch en dev, y `services: postgres:16` en GitHub Actions con rol **sin `SUPERUSER` ni `BYPASSRLS`**, sin requerir Docker en tu PC ni en el VPS).
3. **Un PR / cambio por etapa**: No mezclar migración de datos con cambios de auth o refactors de comercio en el mismo paso.
4. **Respetar `AGENTS.md`**: Prefijo `venv/bin/...`, nombres de tablas en singular, `BaseFilterParams` / `FilterSpec` sin duplicar lógica, Alembic para todo cambio de esquema (`MIGRATION_DATABASE_URL` para DDL vs `DATABASE_URL` con rol limitado en runtime) y `structlog` para trazabilidad.

> **Paso 0 recomendado (Housekeeping rápido antes de Etapa 1)**: crear un `.github/workflows/ci.yml` básico (`ruff`, `mypy`, `pytest` + `pip-audit`) y retirar `scripts/sync_sheets_novabox.py` + su referencia en `README.md`. Sin infraestructura pesada innecesaria (sin Unleash, Terraform ni RS256/JWKS en etapa temprana).
