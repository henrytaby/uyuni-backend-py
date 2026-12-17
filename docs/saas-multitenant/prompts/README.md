# Kit de Prompts y Seguimiento (Flujo Multi-Chat por Etapas)

Esta carpeta contiene **dos prompts autocontenidos por cada etapa** para que trabajes con chats limpios e independientes (sin saturar la ventana de contexto de la IA ni mezclar implementación con revisión):

1. **Chat A — Implementación**: Toma el spec de la etapa, lee los archivos actuales, implementa los cambios y corre `pytest` / `mypy` / `ruff`.
2. **Chat B — Code Review & Auditoría**: En un chat **nuevo y separado** (sin sesgo de haber escrito el código), revisa el `git diff`, valida seguridad/SOLID/Alembic/RLS contra el checklist de la etapa y emite veredicto `APROBADO` o `CON OBSERVACIONES`.

---

## Cómo usar este flujo paso a paso

1. Antes de iniciar una etapa, crea una rama git dedicada (ej. `git checkout -b feat/saas-etapa-01`).
2. Abre un **Chat A (Implementación)**, copia y pega el bloque **"Prompt de Implementación"** del archivo `ETAPA-0X-PROMPTS.md`.
3. Cuando el Chat A termine y reporte sus pruebas en verde, revisa brevemente qué archivos tocó y **abre un Chat B nuevo (Review)** pegando el **"Prompt de Review"** del mismo archivo.
4. Si el Chat B encuentra *blockers* o mejoras críticas, vuelve al Chat A (o abre uno nuevo) con esa lista puntual para corregirlos, y vuelve a correr el Review.
5. Cuando el Chat B dé **`APROBADO`**, marca la etapa en la tabla de seguimiento abajo, haz `git commit` / merge y pasa recién a la siguiente etapa.

---

## Tablero de Seguimiento de Etapas

> Actualiza esta tabla conforme vayas completando cada etapa.

| Etapa | Archivo de Prompts | Rama Sugerida | Estado Impl. | Estado Review | Fecha / Notas |
|---|---|---|---|---|---|
| **01** Modelo SaaS y Migración Datos | [ETAPA-01-PROMPTS.md](./ETAPA-01-PROMPTS.md) | `feat/saas-etapa-01` | ⬜ Pendiente | ⬜ Pendiente | |
| **02** Aislamiento ORM + PostgreSQL RLS | [ETAPA-02-PROMPTS.md](./ETAPA-02-PROMPTS.md) | `feat/saas-etapa-02` | ⬜ Pendiente | ⬜ Pendiente | |
| **03** Auth Multi-Tenant y Sesiones | [ETAPA-03-PROMPTS.md](./ETAPA-03-PROMPTS.md) | `feat/saas-etapa-03` | ⬜ Pendiente | ⬜ Pendiente | |
| **04** RBAC por Tenant + Plan Gating | [ETAPA-04-PROMPTS.md](./ETAPA-04-PROMPTS.md) | `feat/saas-etapa-04` | ⬜ Pendiente | ⬜ Pendiente | |
| **05** Módulos Commerce + Clean Arch | [ETAPA-05-PROMPTS.md](./ETAPA-05-PROMPTS.md) | `feat/saas-etapa-05` | ⬜ Pendiente | ⬜ Pendiente | |
| **06** Redis, Idempotencia, Colas y SRE | [ETAPA-06-PROMPTS.md](./ETAPA-06-PROMPTS.md) | `feat/saas-etapa-06` | ⬜ Pendiente | ⬜ Pendiente | |

**Leyenda**: ⬜ Pendiente | 🟡 En progreso | 🔍 En Review | ✅ Aprobada
