# 03 — Convenciones del proyecto: AGENTS.md, .agents/, skills, personas

> El estándar `AGENTS.md` + `.agents/` es vendor-agnostic: funciona igual en Kilo Code, Claude Code, OpenCode, Agy, Cursor, Roo Code, Copilot, Windsurf, etc. Este capítulo explica cómo estructurarlo bien.

## Por qué existe este estándar

Antes de 2024, cada tool tenía su propio archivo de reglas:
- Cursor: `.cursorrules`
- Claude Code: `CLAUDE.md`
- GitHub Copilot: `.github/copilot-instructions.md`
- Codeium: `.codeiumignore` + settings
- Windsurf: `.windsurfrules`

Esto era insostenible: tenías que mantener 5 archivos sincronizados. La comunidad convergió en 2024-2025 en un estándar único: **`AGENTS.md` en la raíz del repo + carpeta `.agents/` para configuración extendida**.

Hoy, todas las tools modernas leen `AGENTS.md` por defecto. Kilo Code, Claude Code, OpenCode y Agy además leen `.agents/` para skills, personas y memory bank.

## Anatomía del estándar

```mermaid
graph TB
    subgraph "Raíz del repo"
        R[AGENTS.md]
    end
    subgraph ".agents/"
        A1[README.md]
        A2[skills/]
        A3[personas/]
        A4[memory/]
        A5[plans/]
    end
    subgraph "Always-loaded"
        R
        A1
        A2[skills/*/SKILL.md<br/>solo frontmatter]
        A3[persona activa]
    end
    subgraph "On-demand por @"
        A4[memory/*.md]
        A5[plans/archive/*.md]
    end

    R -.apunta a.-> A1
    A1 -.documenta.-> A2
    A1 -.documenta.-> A3
    A1 -.documenta.-> A4
```

## AGENTS.md: el archivo siempre-cargado

Es lo único que TODAS las tools leen por defecto. Debe ser:

- **Corto**: 50-100 líneas (~1.5-2K tokens)
- **Denso en reglas**: pocas explicaciones, mucha directiva
- **No duplica** lo que ya está en `.agents/memory/`

### Estructura recomendada

```markdown
# <Proyecto> - Project Instructions

## Stack
<1-2 líneas con tech stack>

## Architecture
<Diagrama ASCII de capas + 3-5 bullets>

## Mandatory Standards
1. <regla inquebrantable 1>
2. <regla inquebrantable 2>
...

## Commands
- `/test` → ...
- `/lint` → ...

## Response Rules
- Ultra-concise, no greetings
- Show only diffs, not full files
- Use grep before reading full files

## Context Budget
- This file always-loaded (~2K tokens)
- `.agents/memory/*` is reference under `@`
- `.agents/plans/archive/` is historical
```

### Lo que NO debe ir en AGENTS.md

- **Historial de cambios** (va en `.agents/memory/progress.md`)
- **Detalle de endpoints o schemas** (va en `.agents/memory/techContext.md`)
- **Patrones de diseño extensos** (va en `.agents/memory/systemPatterns.md`)
- **Personas detalladas** (van en `.agents/personas/`)
- **Planes arquitecturales históricos** (van en `.agents/plans/archive/`)

Si metes todo eso en AGENTS.md, terminas con 200+ líneas y 5K+ tokens por request. Esa fue tu fuga principal.

## .agents/skills/: workflows ejecutables

Un skill es un workflow estándar que el agente puede invocar. Tiene:

- **Frontmatter** (YAML): siempre cargado, ~30-50 tokens
- **Cuerpo** (Markdown): cargado solo cuando se invoca, ~200-500 tokens

### Anatomía de un SKILL.md

```markdown
---
description: Runs pytest with venv
steps: 1
permission:
  bash: allow
---

Ejecuta los tests del proyecto:

\`\`\`bash
venv/bin/pytest $ARGUMENTS -q --tb=short --disable-warnings
\`\`\`

Si todos pasan, informa el resultado. No los vuelvas a correr en modo verbose.
```

El frontmatter (`description`, `steps`, `permission`) es lo único que ve el agente siempre. Cuando el agente decide "voy a usar el skill test", carga el cuerpo y ejecuta.

### Skills recomendados

Para un backend Python típico:

| Skill | Comando | Cuándo |
|---|---|---|
| `test` | `venv/bin/pytest` | Después de cualquier cambio |
| `lint` | `venv/bin/ruff check --fix && venv/bin/ruff format` | Antes de commit |
| `typecheck` | `venv/bin/mypy app/` | Para cambios con tipos complejos |
| `migrate` | `venv/bin/alembic upgrade head` | Después de cambiar modelos |

No crees skills para cosas que solo haces una vez al año. Skills son para repetir.

## .agents/personas/: roles especializados

Una persona es un "rol" que asume el agente. Define:
- Identidad ("Eres un Senior Backend Architect...")
- Competencias
- Restricciones
- Estilo de respuesta

### Persona primaria vs subagente

```mermaid
graph LR
    P1[Persona: code.md<br/>mode: primary] --> |siempre activa| A1[Agente principal]
    P2[Persona: architect.md<br/>mode: subagent] --> |invocación explícita| A2[Subagente architect]
    A1 --> |delega| A2
    A2 --> |devuelve resumen| A1
```

- **Persona primary**: se carga en el agente principal. Una sola activa a la vez.
- **Persona subagent**: se invoca explícitamente. El agente principal delega, recibe respuesta, continúa.

### Cuándo crear una persona nueva

NO crees personas para cada módulo. Crea personas cuando:
- Hay un rol genuinamente distinto (arquitecto vs coder vs reviewer)
- El system prompt sería muy distinto entre tareas
- Quieres que un subagente tenga permisos distintos (read-only, etc.)

Para Uyuni Backend, dos personas bastan: `code` (primary) y `architect` (subagent).

## .agents/memory/: banco de referencia

Aquí vive la documentación densa que el agente necesita **solo a veces**:

| Archivo | Contenido | Cuándo cargarlo |
|---|---|---|
| `techContext.md` | Stack, env vars, project structure, API endpoints, DB schema | Cuando la tarea toca infraestructura, endpoints, schemas |
| `systemPatterns.md` | Patrones arquitectónicos, RBAC, audit, AI assistant | Cuando la tarea toca arquitectura o patrones |
| `businessContext.md` | Personas, workflows de negocio, reglas de pricing | Cuando la tarea toca reglas de negocio |
| `progress.md` | Estado actual slim | Cuando necesitas saber qué está hecho y qué falta |

### Cómo cargar memoria con @

En Kilo Code y la mayoría de tools:

```
@.agents/memory/techContext.md explica cómo está estructurado el módulo commerce
```

El agente carga ese archivo en el contexto (una sola vez, como retrieved context), lee, responde.

### Anti-patrón: memory bank siempre cargado

Si tu tool está configurada para "auto-include `.agents/memory/*`", estás pagando 8-12K tokens en CADA request. Es el anti-patrón que generó tu consumo alto.

**Fix**: en Kilo Code → Settings → "Always include" → solo `AGENTS.md`. Quita cualquier entrada `.agents/memory/*`.

## .agents/plans/: documentos históricos

Los planes son decisiones arquitectónicas ya tomadas. NO deben estar en contexto activo.

**Estructura**:

```
.agents/plans/
└── archive/
    ├── README.md
    ├── 1776174314502-sunny-knight.md
    └── ...
```

Carga con `@.agents/plans/archive/<file>` SOLO cuando necesitas recordar el razonamiento original de una decisión.

## El contrato de carga

Tu `.agents/README.md` debe documentar explícitamente qué se carga cuándo. Ejemplo:

```markdown
## Context Loading Contract

| Layer | Loaded when? | Approx tokens |
|---|---|---|
| AGENTS.md | Always | ~1.8K |
| .agents/skills/*/SKILL.md frontmatter | Always | ~200 |
| .agents/personas/code.md | When mode=code | ~500 |
| .agents/personas/architect.md | When subagent invoked | ~540 |
| .agents/memory/techContext.md | @mention only | ~2K |
| .agents/memory/systemPatterns.md | @mention only | ~2.4K |
| .agents/memory/businessContext.md | @mention only | ~2.5K |
| .agents/memory/progress.md | @mention only | ~500 |
| .agents/plans/archive/* | @mention only | varies |
```

Esto te permite razonar sobre tu presupuesto de contexto.

## Reglas para escribir buen AGENTS.md

### Regla 1: Inmutable > explicación

**Malo**:
> "Try to use the venv when running Python tools. This is because we want to isolate dependencies..."

**Bueno**:
> "All Python commands MUST use `venv/bin/<tool>`. Never bare `pytest`, `ruff`, `mypy`, `alembic`."

### Regla 2: Ejemplo concreto > abstracto

**Malo**:
> "Follow the repository pattern consistently"

**Bueno**:
> "All data access goes through `BaseRepository[T]` subclasses. Never use `session.query()` directly in services or routers. See `app/modules/commerce/products/repository.py` for reference."

### Regla 3: Lista numerada > párrafo

Las reglas numeradas son más fáciles de referenciar ("violaste la regla 3") y más densas.

### Regla 4: Negrita para lo crítico

Resalta lo que NO se puede violar:

> **Never** `create_all()` in production. Use Alembic migrations.

### Regla 5: Siempre indica el "dónde"

No des reglas sin decir dónde aplican:

> "Singular table naming across all modules (`user`, `commerce_product`, `audit_log`, etc.). FKs must reference singular names."

## Checklist de mantenimiento

Cada mes, revisa:

- [ ] ¿`AGENTS.md` sigue siendo < 100 líneas?
- [ ] ¿`.agents/memory/*` no se cargan automáticamente?
- [ ] ¿`.agents/plans/archive/` tiene todos los planes históricos?
- [ ] ¿Cada skill tiene frontmatter limpio (< 50 tokens)?
- [ ] ¿Las personas reflejan roles reales que usas?
- [ ] ¿El contrato de carga en `.agents/README.md` está actualizado?

## Siguiente paso

Continúa con [**04-canonical-workflows.md**](04-canonical-workflows.md) para ver cómo se combinan modos, skills, personas y memoria en workflows concretos.
