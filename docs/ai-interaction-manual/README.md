# Manual de Interacción con IA para Desarrollo de Software

> Guía didáctica, vendor-agnostic, para usar agentes de IA (Kilo Code, Claude Code, OpenCode, Agy, Cursor, Roo Code, etc.) en todo el ciclo de vida del desarrollo de software.
>
> Los ejemplos están anclados al proyecto **Uyuni Backend** (FastAPI + SQLModel + PostgreSQL) pero los patrones aplican a cualquier repositorio que siga el estándar `AGENTS.md` + `.agents/`.

## A quién va dirigido

- **Devs seniors** que ya usan IA pero quieren sistematizar su workflow
- **Leads técnicos** que necesitan establecer pautas para su equipo
- **Devs juniors/mids** que quieren aprender a interactuar con IA sin quemar tokens ni generar código mediocre
- **Cualquiera** que use Kilo Code, Claude Code, OpenCode, Agy u otro agente sobre un repo con `AGENTS.md`

## Cómo leer este manual

Lee en orden la **Parte I** (fundamentos) una vez. Después usa los **casos** (Parte II) como recetario: salta al que necesites, aplícalo, vuelve cuando cambies de tarea. La **Parte III** es referencia rápida.

## Estructura

### Parte I — Fundamentos (léelo todo una vez)

1. [**01-foundations.md**](01-foundations.md) — Modelo mental: cómo funciona un agente de IA por dentro
2. [**02-context-economics.md**](02-context-economics.md) — Economía del contexto: tokens, ventana, costos
3. [**03-project-conventions.md**](03-project-conventions.md) — Convenciones del proyecto: `AGENTS.md`, `.agents/`, skills, personas
4. [**04-canonical-workflows.md**](04-canonical-workflows.md) — Workflows canónicos con diagramas (Ask/Code/Agent/Subagent)

### Parte II — Casos de uso por escenario (recetario)

5. [**05-case-document-module.md**](05-case-document-module.md) — Documentar un módulo completo
6. [**06-case-new-feature.md**](06-case-new-feature.md) — Construir un nuevo feature (flujo TDD)
7. [**07-case-bug-resolution.md**](07-case-bug-resolution.md) — Resolver un bug
8. [**08-case-architectural-work.md**](08-case-architectural-work.md) — Trabajo arquitectónico con subagentes
9. [**09-case-code-review.md**](09-case-code-review.md) — Revisar código existente
10. [**10-case-security-audit.md**](10-case-security-audit.md) — Auditoría de seguridad y fix
11. [**11-case-optimization.md**](11-case-optimization.md) — Optimización de performance
12. [**12-case-testing.md**](12-case-testing.md) — Escribir tests
13. [**13-iteration-and-evolution.md**](13-iteration-and-evolution.md) — Iterar, refactorizar, gestionar deuda

### Parte III — Referencia

14. [**14-prompt-templates.md**](14-prompt-templates.md) — Plantillas de prompts reutilizables
15. [**15-anti-patterns.md**](15-anti-patterns.md) — Qué NO hacer (y por qué falla)
16. [**16-cheatsheet.md**](16-cheatsheet.md) — Chuleta de una página

## Convenciones del manual

- **Bloques de código con `>`** son prompts para copiar-pegar al agente.
- **Bloques con `$`** son comandos de terminal.
- **Diagramas Mermaid** están listos para renderizar en GitHub, GitLab, VS Code (con extensión Mermaid), Obsidian, etc.
- **"Agente"** = cualquier AI coding assistant (Kilo Code, Claude Code, etc.) a menos que se especifique uno.
- **"Tú"** = el desarrollador humano que dirige al agente.

## Principios rectores

Estos 5 principios aparecen una y otra vez. Memorízalos:

1. **Contexto es dinero** — cada token que entra al agente se paga (en tiempo, costo o ambos). Cargar contexto irrelevante esquemáticamente destruye calidad.
2. **Una tarea, un chat** — los chats infinitos acumulan ruido. Cierra y abre nuevo.
3. **Pregunta antes de actuar, edita después** — modo Ask para explorar, modo Code/Agent para ejecutar.
4. **Diferencia delegar de duplicar** — un subagente reduce tu contexto pero agrega una llamada LLM. Úsalo cuando el ahorro neto es positivo.
5. **El agente es un junior brillante sin memoria** — sabe patrones, no conoce tu proyecto. Tu trabajo es darle contexto, no esperar que lo adivine.

## Estado del manual

Versión 1.0 — Diciembre 2026. Ejemplos basados en el proyecto Uyuni Backend.

Si aplicas el manual y encuentras casos que no están cubiertos, documéntalos como nuevos archivos en esta carpeta siguiendo el mismo formato.
