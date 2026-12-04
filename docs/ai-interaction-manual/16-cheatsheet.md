# 16 — Chuleta de referencia rápida

> Una página. Imprímela, pégala junto al monitor. Lo esencial.

## Árbol de decisión: ¿qué modo uso?

```mermaid
flowchart TD
    Start[Tarea] --> Q1{¿Edito código?}
    Q1 -- No --> ASK[Ask]
    Q1 -- Sí --> Q2{¿Cuántos archivos?}
    Q2 -- 1-2 --> Q3{¿Patrón claro?}
    Q3 -- Sí --> CODE[Code]
    Q3 -- No --> ASK
    Q2 -- 3+ --> Q4{¿Secuenciales?}
    Q4 -- Sí --> AGENT[Agent]
    Q4 -- No --> SUB[Subagentes paralelos]
    ASK --> Q5{¿Tarea arquitectónica?}
    Q5 -- Sí --> SUBA[Subagente architect]
    Q5 -- No --> ASK
```

## Las 5 reglas de oro

1. **Contexto es dinero**. Siempre-loaded < 2.5K tokens.
2. **Una tarea, un chat**. Cierra cuando termines.
3. **Pregunta antes, edita después**. Ask para plan, Code/Agent para ejecutar.
4. **Test antes que implementación**. TDD-ish con IA.
5. **Verifica SIEMPRE**. Lee diffs, corre tests, no confíes en "ya está".

## Estructura de un buen prompt

```markdown
[Contexto: qué archivos cargar con @]

[Objetivo: qué quieres lograr en 1 frase]

[Restricciones: qué NO hacer, quépatrón seguir]

[Output esperado: código / análisis / plan]

[Verificación: cómo saber que terminó bien]
```

## Tamaño esperado por tarea

| Tarea | Tokens/chat | Chats esperados |
|---|---|---|
| Pregunta simple | 5-20K | 1 |
| Fix puntual | 20-50K | 1 |
| Feature pequeño | 50-150K | 1-2 |
| Feature mediano | 100-300K | 2-4 |
| Bug complejo | 80-200K | 1-3 |
| Arquitectura (subagente) | 30-80K principal + 50K subagente | 2-3 |
| Auditoría | 30-80K | 2-3 |
| Documentar módulo | 30-60K | 2-3 |

Si estás 2x por encima, revisa fugas de contexto.

## Checklist antes de cada chat

- [ ] ¿Tengo la tarea en 1 frase?
- [ ] ¿Sé qué archivos cargar con `@`?
- [ ] ¿Sé qué modo usar (Ask/Code/Agent)?
- [ ] ¿Cerré chats anteriores relacionados?
- [ ] ¿Tengo tabs innecesarios abiertos? Ciérralos.

## Checklist antes de cada commit

- [ ] Leí el diff completo
- [ ] Corrí tests yo mismo (no confío en el agente)
- [ ] Corrí ruff y mypy
- [ ] Mensaje de commit sigue conventional commits
- [ ] Un commit = un cambio conceptual

## Comandos esenciales (Uyuni Backend)

```bash
# Tests
venv/bin/pytest tests/<file>.py -q --tb=short --disable-warnings
venv/bin/pytest --cov=app.modules.<module>

# Quality
venv/bin/ruff check --fix app/ tests/
venv/bin/ruff format app/ tests/
venv/bin/mypy app/ --ignore-missing-imports

# DB
venv/bin/alembic upgrade head
venv/bin/alembic revision --autogenerate -m "<message>"

# Server
venv/bin/uvicorn app.main:app --reload
```

## Tipos de commit

| Tipo | Cuándo |
|---|---|
| `feat` | Nuevo feature o endpoint |
| `fix` | Bug fix |
| `docs` | Solo documentación |
| `refactor` | Cambio sin alterar comportamiento |
| `test` | Agregar/cambiar tests |
| `chore` | Mantenimiento (deps, configs) |
| `perf` | Optimización de performance |
| `style` | Formato, nombres, sin lógica |

## Configuración de Kilo Code (cheatsheet)

```jsonc
{
  "compaction": { "threshold_percent": 30 },
  "indexing": {
    "enabled": true,
    "searchMaxResults": 15,
    "searchMinScore": 0.40,
    "provider": "ollama",
    "model": "nomic-embed-text"
  },
  "watcher": {
    "ignore": [
      "**/.agents/plans/**",
      "**/.agents/memory/archive/**",
      "**/node_modules/**", "**/dist/**", "**/.angular/**",
      "**/venv/**", "**/__pycache__/**",
      "**/alembic/versions/**"
    ]
  }
}
```

Settings UI:
- Always include: solo `AGENTS.md`
- Auto-include open files: OFF
- Include file tree: OFF
- Active persona: `code` (architect como subagente)

## Los 10 prompts más usados

### 1. Explorar módulo
```
Lee <files>. Dame: endpoints, reglas de negocio, queries no triviales, dependencias. Sé conciso.
```

### 2. Fix puntual
```
En <file:line>, cambia <X> a <Y>. No toques nada más. Test en <test_file>.
```

### 3. Feature nuevo
```
Implementa <feature>. Sigue patrón de <reference>. Test con SQLite in-memory.
```

### 4. Bug repro
```
Bug: <síntoma>. Lee <files>. Genera script repro en scripts/. No escribas fix.
```

### 5. Diagnóstico
```
<bug>. Lee <files>. Diagnóstico: archivo:línea + causa + fix mínimo + test regresión.
```

### 6. Code review
```
Revisa <module> por 5 dimensiones (seguridad, correctness, performance, maintainability, tests). Issue: severidad, ubicación, descripción, fix.
```

### 7. Subagente architect
```
@memory/techContext.md @memory/systemPatterns.md
Investiga <problema>. Output: estado actual, opciones, recomendación, plan.
```

### 8. Documentar módulo
```
Genera docs/<module>/NN_NAME.md con estructura: Overview, Architecture (mermaid), Endpoints, Business Rules, Data Model, Examples.
```

### 9. Test TDD
```
Crea <test_file> con tests para <module> (no implementes todavía). Cubre: happy path, 404, 403, 400, edge cases.
```

### 10. Optimización
```
<endpoint> tarda <X>ms. Identifica cuello: Router/Service/Repo/Serialization. Logging temporal de timing. No fixes todavía.
```

## Mapa del manual

```mermaid
mindmap
  root((Manual IA))
    Fundamentos
      01-foundations
      02-context-economics
      03-project-conventions
      04-canonical-workflows
    Casos
      05-document-module
      06-new-feature
      07-bug-resolution
      08-architectural-work
      09-code-review
      10-security-audit
      11-optimization
      12-testing
      13-iteration
    Referencia
      14-prompt-templates
      15-anti-patterns
      16-cheatsheet
```

## Cuando algo no funciona

| Problema | Causa probable | Fix |
|---|---|---|
| Agente "se confunde" | Contexto saturado | Chat nuevo, carga con `@` |
| Tests pasan pero bug sigue | Tests cosméticos | Verifica que test falle sin el fix |
| Agente inventa comportamientos | No cargó contexto | Sé explícito con `@archivo` |
| P95 latencia alta | Contexto enorme | Baja compaction, cierra tabs |
| Tasa de fallo > 20% | Provider free saturado | Cambia provider o modelo |
| Diff enorme inesperado | Refactor disfrazado | Prohíbe refactor en prompt |
| Coverage alta pero bugs | Happy-path tests | Agrega edge cases |

## Métricas a monitorear (FreeLLMAPI dashboard)

| Métrica | Saludable | Peligro |
|---|---|---|
| Tokens/req entrada | < 15K | > 30K |
| Tasa de éxito | > 90% | < 80% |
| P95 latencia | < 15s | > 30s |
| Ratio input/output | < 10:1 | > 50:1 |

## Filosofía en 3 frases

1. **El agente es tan bueno como el contexto que le des.**
2. **Una tarea, un chat, un commit.**
3. **Verifica siempre, confía nunca.**

---

Volver al [README del manual](README.md).
