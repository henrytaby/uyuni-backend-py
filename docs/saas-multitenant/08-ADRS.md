# 08 — Architecture Decision Records (ADRs)

> Formato **MADR** (reutilizando la convención de [`docs/nestjs-migration/15-ADRs.md`](../nestjs-migration/15-ADRs.md)). Toda decisión estructural o desviación respecto al plan maestro debe quedar documentada aquí.

## Índice
- `ADR-001` — Evolucionar `uyuni-backend-py` (FastAPI) en lugar de reescribir en NestJS (`Accepted`)
- `ADR-002` — Multi-Tenant: Shared Schema + `tenant_id` + PostgreSQL RLS + ORM Fail-Closed (`Accepted`)
- `ADR-003` — `UnitOfWork` (1 transacción por caso de uso) + Hook `after_begin` (`Accepted`)
- `ADR-004` — RBAC Híbrido con `role_id` y `Plan.module_access` en JSONB (`Accepted`)
- `ADR-005` — Infraestructura Producción vs Staging/CI sin Docker local (`Accepted`)
- `ADR-006` — Outbox Transaccional Tipado e Idempotencia POS desde Etapa 5 (`Accepted`)
- `ADR-007` — CI Base y Estrategia Dual de Testing sin Docker (`Accepted`)
- `ADR-008` — Rotación de Claves JWT en Monolito (`HS256` + `SECRET_KEY_PREVIOUS` + `TOKEN_EPOCH`) (`Accepted`)
- `ADR-009` — Motor de Colas (`ARQ`) y Feature Gating Ligero sin Servidor Externo (`Accepted`)
- `ADR-010` — Retención de Logs, Archivado y Anonimización Fiscal en Offboarding (`Accepted`)

---

## ADR-001 — Evolucionar `uyuni-backend-py` (FastAPI) en lugar de reescribir en NestJS

- **Status**: Accepted
- **Date**: 2026-12-16
- **Context**:
  - `uyuni-backend-py` ya opera en producción con datos reales y un dominio comercial completo (`commerce`: tri-precio, lotes, rondas de inversión, ventas POS, copiloto IA multi-proveedor, Cloudinary, catálogos dinámicos).
  - El prototipo `uyuni-backend-nestjs-saas` avanzó la base multi-tenant (`001`–`006`), pero carece aún de todos los módulos de negocio (`007`–`012`) y requeriría meses de reescritura más un microservicio Python separado para IA.
- **Decision**:
  - Conservar `uyuni-backend-py` (FastAPI + SQLModel + PostgreSQL) y portar a él la arquitectura multi-tenant enterprise diseñada en las specs de NestJS, corrigiendo las brechas detectadas.
- **Consequences**:
  - (+) Cero pérdida de funcionalidades ni datos reales; menor tiempo al mercado para vender a otros emprendimientos.
  - (+) Un único backend unificado para ERP + IA.
  - (-) Requiere refactorización disciplinada (`UnitOfWork`, `do_orm_execute` + RLS) sobre tablas existentes.

---

## ADR-002 — Estrategia Multi-Tenant: Shared Schema + `tenant_id` + PostgreSQL RLS + ORM Fail-Closed

- **Status**: Accepted
- **Date**: 2026-12-16
- **Context**:
  - Público objetivo: múltiples emprendimientos PyMEs con modelo comercial común, bajo costo operativo por tenant (VPS Oracle 4 GB RAM).
- **Decision**:
  - Base de datos y esquema compartidos (`shared schema`) con `tenant_id` en entidades de negocio, doble defensa obligatoria:
    1. Capa ORM: `ContextVar` + `do_orm_execute` (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) + `before_flush`.
    2. Capa DB: `ENABLE` + `FORCE ROW LEVEL SECURITY` usando `SET LOCAL app.tenant_id`, rol de aplicación sin `SUPERUSER`/`BYPASSRLS` y Startup Guard que lo verifica.
- **Alternatives**:
  - DB-per-tenant / instancia-per-tenant (`CLIENT_REPLICATION_PLAYBOOK.md`): útil solo para los primeros 1–5 clientes antes de automatizar multi-tenancy, insostenible al escalar a decenas/cientos de emprendimientos.
  - Schema-per-tenant (`search_path`): multiplica migraciones Alembic por N tenants.

---

## ADR-003 — `UnitOfWork` (1 transacción por caso de uso) + Hook `after_begin`

- **Status**: Accepted
- **Date**: 2026-12-16
- **Context**:
  - `BaseRepository` hacía `session.commit()` por operación y varios servicios commiteaban directamente; en PostgreSQL un `COMMIT` limpia `SET LOCAL app.tenant_id`.
- **Decision**:
  - Mover la frontera transaccional a `UnitOfWork` / `get_session()` (los repositorios solo hacen `flush()`), usar `SAVEPOINT` (`begin_nested()`) para recuperaciones parciales, aislar `AuditMiddleware` en sesión propia, y aplicar `after_begin` para garantizar `SET LOCAL` en cada transacción PostgreSQL.

---

## ADR-004 — RBAC Híbrido con `role_id` (sin FK en `role.slug`) y `Plan.module_access` en JSONB

- **Status**: Accepted
- **Date**: 2026-12-16
- **Context**:
  - `role_module.role_slug` y `user_role.role_slug` referenciaban `role.slug` (`UNIQUE` global), impidiendo que dos tenants creen roles personalizados con el mismo nombre/slug.
  - Los planes comerciales cambian rápido en etapa temprana (`module_access`).
- **Decision**:
  - Migrar FKs a `role_id` desde la Etapa 1 y reemplazar `user_role` por `tenant_user_role`.
  - Mantener `Plan.module_access` en JSONB validado por esquema Pydantic para habilitar nuevos flags sin migraciones DDL por cada feature, evaluado en `PlanGuard` por encima del RBAC.

---

## ADR-005 — Infraestructura Producción vs Staging/CI (Oracle VPS Nativo + Neon + GitHub Actions sin Docker local)

- **Status**: Accepted
- **Date**: 2026-12-16
- **Context**:
  - Producción apunta a Oracle Cloud Free Tier VPS (4 GB RAM, sin Docker) y existe entorno gratuito en Render (`Dockerfile` con `--workers 2`) + Neon Free Tier.
  - SQLite en memoria no valida PostgreSQL RLS ni `pg_advisory_xact_lock`, pero correr Docker/Testcontainers en local o VPS de 4 GB consume demasiada RAM.
- **Decision**:
  - **Producción**: PostgreSQL 16 + FastAPI + Nginx (+ Redis en Etapa 6) corriendo nativos con `systemd` en Oracle VPS (con backup diario `pg_dump` externo).
  - **Staging/Demo**: Render Free (`render.yaml`) + Neon Free.
  - **Testing**: Dual-DB sin Docker — SQLite para unitarios rápidos + `TEST_DATABASE_URL` (Postgres local `uyuni_test` o branch de Neon en dev, y `services: postgres:16` en GitHub Actions) con rol no-superuser para `tests/security_pg/`.

---

## ADR-006 — Outbox Transaccional e Idempotencia POS desde Etapa 5

- **Status**: Accepted
- **Date**: 2026-12-16
- **Context**:
  - Un Event Bus síncrono con handlers escribiendo en DB dentro de la transacción acopla fallos y complica commits; además `POST /commerce/sales` necesita protección contra reintentos de red en tiendas antes de depender de Redis.
- **Decision**:
  - Adelantar `Idempotency-Key` (respaldado en tabla `idempotency_record`, `TTL = 24h`) a Etapa 5 junto con la adaptación de ventas.
  - Usar patrón **Outbox Transaccional** con eventos Pydantic tipados en la misma transacción `UnitOfWork` para efectos secundarios asíncronos (emails, borrado en Cloudinary, exportaciones), procesados por `ARQ` en Etapa 6.

---

## ADR-007 — CI Base y Estrategia Dual de Testing sin Docker

- **Status**: Accepted | **Version**: 1.0 | **Superseded by**: —
- **Date**: 2026-12-16
- **Context**:
  - SQLite in-memory no valida RLS ni `pg_advisory_xact_lock`, y el VPS de producción (Oracle Free Tier, 4 GB RAM) ni la máquina de desarrollo usan Docker.
- **Decision**:
  - Mantener unitarios rápidos en SQLite in-memory (`tests/unit/`, `tests/api/`) y correr la suite `tests/security_pg/` contra PostgreSQL real vía `TEST_DATABASE_URL` (Postgres local `uyuni_test` o branch de Neon en dev, y `services: postgres:16` gratis en GitHub Actions con rol sin `BYPASSRLS`), junto con `ruff`, `mypy` y `pip-audit` en `.github/workflows/ci.yml`.
- **Consequences**:
  - (+) Cero consumo Docker en local/VPS y validación real de RLS en cada PR.
  - (-) Exige mantener compatibilidad de migraciones/tests con ambos dialectos cuando aplique.

---

## ADR-008 — Rotación de Claves JWT en Monolito (`SECRET_KEY_PREVIOUS` + `TOKEN_EPOCH`)

- **Status**: Accepted | **Version**: 1.0 | **Superseded by**: —
- **Date**: 2026-12-16
- **Context**:
  - Montar `RS256 + /.well-known/jwks.json` añade complejidad de gestión de llaves RSA que solo se justifica cuando múltiples microservicios verifican JWT de forma descentralizada.
- **Decision**:
  - En el monolito modular FastAPI se mantiene `HS256` agregando `SECRET_KEY_PREVIOUS` (ventana de transición al rotar secretos sin desconectar usuarios) y `TOKEN_EPOCH` (kill-switch global ante incidentes). Si en el futuro se extraen microservicios, este ADR será reemplazado por `RS256/EdDSA + JWKS`.
- **Consequences**:
  - (+) Cero fricción operativa hoy; rotación segura en 5 líneas de código.
  - (-) Si aparecen microservicios consumidores de JWT, requerirá migrar a firma asimétrica.

---

## ADR-009 — Motor de Colas (`ARQ`) y Feature Gating Ligero sin Servidor Externo

- **Status**: Accepted | **Version**: 1.0 | **Superseded by**: —
- **Date**: 2026-12-16
- **Context**:
  - El VPS Oracle Free Tier cuenta con 4 GB de RAM y un equipo pequeño. Levantar servidores adicionales (Unleash/Flagsmith o Celery + RabbitMQ) consume memoria y mantenimiento innecesarios en etapa temprana.
- **Decision**:
  - Elegir **`ARQ`** sobre Redis como único motor de colas asíncronas y cron jobs en Etapa 6.
  - Resolver feature gating y rollout por tenant usando `Plan.module_access` + `tenant.settings` (JSONB) sin servidores externos de feature flags.
- **Consequences**:
  - (+) Huella mínima de RAM (<150 MB Redis + worker) y arquitectura simple acorde a KISS.
  - (-) Sin UI externa de targeting fino por usuario (suficiente para B2B SaaS por plan/tenant).

---

## ADR-010 — Retención de Logs, Archivado y Anonimización Fiscal en Offboarding

- **Status**: Accepted | **Version**: 1.0 | **Superseded by**: —
- **Date**: 2026-12-16
- **Context**:
  - `audit_log` y `user_log_login` crecen linealmente; por otro lado, al dar de baja un tenant pueden existir comprobantes de venta con obligación tributaria histórica frente a la necesidad de eliminar datos personales.
- **Decision**:
  - Mantener ventana caliente configurable (`90–180 días`) para logs de acceso/login con archivado/limpieza periódica (y particionado mensual cuando el volumen lo requiera).
  - En Etapa 7 (purga tras 30 días de gracia), eliminar assets y datos operativos, anonimizando PII en registros fiscales cuando corresponda conservar montos/fechas, y registrar `purge_summary` verificable en `audit_log`.
- **Consequences**:
  - (+) Mantiene tablas de auditoría acotadas y cumple trazabilidad operativa sin borrar contabilidad histórica.
  - (-) Requiere separar claramente campos PII de métricas/montos en exportación y purga.
