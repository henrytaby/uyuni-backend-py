# AI Agents Configuration & Workspace Standard (`.agents/`)

This directory defines the cross-platform, vendor-agnostic AI agent configuration for the **Uyuni Backend** project. Works as an interoperable standard across modern AI coding assistants (Cursor, Gemini CLI, Antigravity, Claude Code, Copilot, Roo Code, Windsurf, Qwen, Kilo Code, etc.).

## Context Loading Contract (CRITICAL)

To keep token cost predictable, this repo follows a strict **always-loaded vs on-demand** split:

| Layer | Loaded when? | Approx tokens |
|---|---|---|
| `AGENTS.md` (root) | **Always** (every request) | ~1.8K |
| `.agents/skills/*/SKILL.md` (frontmatter only) | **Always** (metadata only) | ~200 |
| `.agents/personas/code.md` | When Kilo Code mode = `code` | ~500 |
| `.agents/personas/architect.md` | When invoked as subagent | ~540 |
| `.agents/memory/techContext.md` | `@.agents/memory/techContext.md` | ~2K |
| `.agents/memory/systemPatterns.md` | `@.agents/memory/systemPatterns.md` | ~2.5K |
| `.agents/memory/businessContext.md` | `@.agents/memory/businessContext.md` | ~2.5K |
| `.agents/memory/progress.md` | `@.agents/memory/progress.md` | ~500 |
| `.agents/memory/archive/*` | Explicit `@` only | varies |
| `.agents/plans/archive/*` | Explicit `@` only (historical) | varies |

**Rule**: never add `.agents/memory/*` to "always include" / "project rules" / "system prompt" sections of any AI tool. They are reference material, loaded with `@` when the task requires it.

## Directory Structure

```
.agents/
├── README.md                          # This file
├── skills/                            # Executable standardized agent skills
│   ├── test/SKILL.md                  # Pytest execution workflow
│   ├── lint/SKILL.md                  # Ruff linting & formatting workflow
│   ├── typecheck/SKILL.md             # Mypy type-checking workflow
│   └── migrate/SKILL.md               # Alembic database migration workflow
├── personas/                          # Specialized agent personas and sub-agents
│   ├── code.md                        # Primary Senior Backend Developer persona
│   └── architect.md                   # Database & Software Architecture subagent
├── memory/                            # Persistent Memory Bank (reference under @)
│   ├── techContext.md                 # Tech stack, env vars, project structure, API, DB schema
│   ├── systemPatterns.md              # DDD-lite, Repository, RBAC, Audit, AI Assistant patterns
│   ├── businessContext.md             # Project brief + product context + developer persona
│   ├── progress.md                    # Current status only (slim)
│   └── archive/
│       └── progress-history.md        # Full historical change log (Phases 1-5, Nov 2026 detail)
└── plans/
    └── archive/                       # Historical planning docs (never auto-loaded)
        ├── 1776174314502-sunny-knight.md
        ├── 1778856093470-cosmic-squid.md
        ├── 1783393494555-stack-recommendation-from-scratch-saas.md
        └── README.md
```

## Skills

Standardized agent skills with YAML frontmatter and execution steps. Only the frontmatter description is always-loaded; the body loads on invocation.

- `test/SKILL.md` — runs `venv/bin/pytest $ARGUMENTS`
- `lint/SKILL.md` — runs `venv/bin/ruff check --fix` + `venv/bin/ruff format` on `app/` and `tests/`
- `typecheck/SKILL.md` — runs `venv/bin/mypy app/ --ignore-missing-imports`
- `migrate/SKILL.md` — runs `venv/bin/alembic upgrade head` or `venv/bin/alembic revision --autogenerate`

## Personas

- `code.md` — **Primary agent**: Senior Backend Developer with full edit/bash permissions. Handles coding, testing, migrations, linting.
- `architect.md` — **Sub-agent**: Architecture and database design specialist. Read-heavy with restricted edits. Invoked for strategic and structural decisions only.

## Conventions & Rules

1. **Virtual Environment**: all execution commands MUST use the project venv at `venv/bin/<tool>`.
2. **Quality Gates**:
   - `venv/bin/pytest` passes with 0 failures
   - `venv/bin/ruff check app/ tests/` and `venv/bin/ruff format app/ tests/` clean
   - `venv/bin/mypy app/ --ignore-missing-imports` passes without errors
3. **Single Source of Truth**: the root [`AGENTS.md`](../AGENTS.md) is the primary entry point and points to this directory.
4. **Token budget**: total always-loaded context (AGENTS.md + skill frontmatters) ≤ 2.2K tokens. Memory bank files are NOT auto-loaded.
