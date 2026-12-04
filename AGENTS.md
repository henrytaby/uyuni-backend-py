# Uyuni Backend - Project Instructions

## Stack
FastAPI (Python 3.14.6) · SQLModel (SQLAlchemy 2.0 + Pydantic v2) · PostgreSQL (prod) / SQLite (dev/test) · JWT auth · Alembic · structlog · Ruff + Mypy + pytest

## Architecture
```
Routers (API) → Services (logic) → Repositories (data) → Models (entities)
```
- **DDD-lite, flat hierarchy**: each domain module = `routers.py` + `service.py` + `repository.py` + `models.py` + `schemas.py`
- Root module routers act as unified aggregators
- Generic `BaseRepository[T]` with CRUD interface

## Mandatory Standards (non-negotiable)

1. **venv prefix**: every Python tool runs as `venv/bin/pytest`, `venv/bin/ruff`, `venv/bin/mypy`, `venv/bin/alembic`. Never bare tool names.
2. **Singular table naming**: all tables strictly singular (`user`, `role`, `commerce_product`, `audit_log`, etc.). Foreign keys must reference singular names (`user.id`, `module.slug`).
3. **Unified Declarative Filtering**: all list/count/report endpoints reuse `app/core/filters.py` (`BaseFilterParams`, `ListQueryMixin`, `SortQueryMixin`, `FilterSpec`) with `Annotated[..., Query()]` and a `filter_fields` whitelist on the repository. Never duplicate `if filter_x: extra_filters.append(...)` between `get_all()` and `count()`.
4. **Alembic only**: never `create_all()` in production. All models must be imported in `alembic/env.py`.
5. **Clean Code**: SOLID/DRY/KISS, complete type hints, structlog (never `print()`), custom exception hierarchy (`NotFoundException`, `BadRequestException`, `UnauthorizedException`, `ForbiddenException`, `InternalServerErrorException`).
6. **In-Memory SQLite** for tests.

## Commerce Domain (White-Label Retail / ERP)
- **Modules** (`app/modules/commerce/`): `products`, `product_masters`, `batches`, `sales`, `rounds`, `channels`, `categories`, `storage_locations`, `assistant` (AI copilot).
- **Tri-Pricing**:
  - `published_price` (P. Publicado): customer-facing sale price.
  - `minimum_price` (Piso Regateo): strict floor. `published == minimum` means **Precio Fijo** (no discounts).
  - `official_price` (P. Lista): Bolivia market benchmark for savings argument.
- **Atomic sales**: never sell below `minimum_price` without explicit confirmation; product status → `vendido` in the same transaction.
- **AI Assistant**: 35-candidate pool with real stock + synonym expansion; UI cards sync only with items cited by the LLM.

## Unified Catalog Hub Pattern (UI/UX Mandatory)
Low-frequency reference data (categories, channels, etc.) NEVER clutters the sidebar. Consolidate into a single `Catálogos` route rendered with PrimeNG tabs (`p-tabs`). Sidebar is reserved for high-frequency transactional workflows (Sales, Products, Batches).

## Commands (skills, all venv-prefixed)
- `/test` → `venv/bin/pytest $ARGUMENTS`
- `/lint` → `venv/bin/ruff check --fix app/ tests/ && venv/bin/ruff format app/ tests/`
- `/typecheck` → `venv/bin/mypy app/ --ignore-missing-imports`
- `/migrate` → `venv/bin/alembic upgrade head` (or `revision --autogenerate -m "..."`)

## Response Rules
- Ultra-concise: no greetings, no obvious explanations.
- Show only the diff or the modified function, never repeat unchanged code.
- Before reading full files, use grep/glob to locate relevant lines only.

## Tests
- Always run: `venv/bin/pytest <file> -q --tb=short --disable-warnings`.
- If all pass, stop and report. Never re-run in verbose mode or to check warnings.

## Angular 21 (frontend sibling repo `uyuni-frontend-ng`)
- Standalone Components only (no NgModules).
- Signals (`signal`, `computed`, `input()`, `output()`, `model()`).
- Native control flow (`@if`, `@for`, `@switch`), never `*ngIf`/`*ngFor`.
- `inject()` instead of constructor.

## Context Budget (for AI agents working on this repo)
- This file (`AGENTS.md`) is always-loaded. Keep it < 2K tokens.
- `.agents/memory/*` is **reference under `@`**, NOT auto-loaded. Cite with `@.agents/memory/techContext.md` only when the task needs it.
- `.agents/plans/archive/` is historical, never auto-loaded.
- `.agents/skills/*/SKILL.md` descriptions are always-loaded; bodies load on invocation only.
