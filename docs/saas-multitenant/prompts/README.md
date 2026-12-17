# Kit de Prompts y Seguimiento (Flujo Multi-Chat por Etapas)

Esta carpeta contiene **dos prompts autocontenidos por cada etapa** para trabajar con chats limpios e independientes.

> 📘 **¿Primera vez usando este flujo en Git?** Lee primero el **[Manual Paso a Paso de Git](../GIT-WORKFLOW-MANUAL.md)** (explica qué ramas crear, cuándo hacer commit/PR, cómo hacer hotfixes en `main` y el cutover final a producción).

1. **Chat A — Implementación**: Toma el spec de la etapa, lee los archivos actuales, implementa exactamente el alcance de esa etapa y corre `pytest` / `mypy` / `ruff`.
2. **Chat B — Code Review & Auditoría**: En un chat **nuevo y separado** (sin sesgo de haber escrito el código), audita el `git diff`, migraciones, seguridad/SOLID/RLS contra el checklist y emite `APROBADO` o `RECHAZADO`.

---

## Cómo usar este flujo paso a paso

1. Crea una rama git por etapa (ej. `git checkout -b feat/saas-etapa-01`).
2. Abre un **Chat A (Implementación)**, copia y pega el **Prompt 1** de `ETAPA-0X-PROMPTS.md`.
3. Cuando el Chat A termine con pruebas en verde, abre un **Chat B nuevo (Review)** pegando el **Prompt 2** del mismo archivo.
4. Si Chat B reporta *blockers*, corrígelos en Chat A y re-audita en Chat B.
5. Con **`APROBADO`**, actualiza la tabla abajo, haz `commit` / merge y pasa a la siguiente etapa.

---

## Tablero de Seguimiento de Etapas

| Etapa | Archivo de Prompts | Rama Sugerida | Estado Impl. | Estado Review | Fecha / Notas |
|---|---|---|---|---|---|
| **01** Modelo SaaS, `role_id` y Backfill | [ETAPA-01-PROMPTS.md](./ETAPA-01-PROMPTS.md) | `feat/saas-etapa-01` | ⬜ Pendiente | ⬜ Pendiente | Incluye Fix B3 y B4 |
| **01B (1.5)** `UnitOfWork` y Transacciones | [ETAPA-01B-PROMPTS.md](./ETAPA-01B-PROMPTS.md) | `feat/saas-etapa-01b-uow` | ⬜ Pendiente | ⬜ Pendiente | Incluye Fix B1 (pre-requisito RLS) |
| **02** Aislamiento ORM Bulk DML + RLS | [ETAPA-02-PROMPTS.md](./ETAPA-02-PROMPTS.md) | `feat/saas-etapa-02-rls` | ⬜ Pendiente | ⬜ Pendiente | Incluye Fix B2 + Startup Guard `BYPASSRLS` |
| **03** Auth Multi-Tenant y Sesiones | [ETAPA-03-PROMPTS.md](./ETAPA-03-PROMPTS.md) | `feat/saas-etapa-03-auth` | ⬜ Pendiente | ⬜ Pendiente | Locks en `/refresh` e invitaciones |
| **04** RBAC por Tenant + Plan Gating | [ETAPA-04-PROMPTS.md](./ETAPA-04-PROMPTS.md) | `feat/saas-etapa-04-rbac` | ⬜ Pendiente | ⬜ Pendiente | `PlanGuard` + `QuotaService` |
| **05** Módulos Commerce + Idempotencia POS | [ETAPA-05-PROMPTS.md](./ETAPA-05-PROMPTS.md) | `feat/saas-etapa-05-commerce` | ⬜ Pendiente | ⬜ Pendiente | Incluye Fix B5 + Outbox |
| **06** Redis, Colas, SRE y `/api/v1` | [ETAPA-06-PROMPTS.md](./ETAPA-06-PROMPTS.md) | `feat/saas-etapa-06-sre` | ⬜ Pendiente | ⬜ Pendiente | Multi-worker (`--workers 2`) |
| **07** Offboarding y Auditoría Plataforma | [ETAPA-07-PROMPTS.md](./ETAPA-07-PROMPTS.md) | `feat/saas-etapa-07-ops` | ⬜ Pendiente | ⬜ Pendiente | Exportación, retención y soporte |

**Leyenda**: ⬜ Pendiente | 🟡 En progreso | 🔍 En Review | ✅ Aprobada
