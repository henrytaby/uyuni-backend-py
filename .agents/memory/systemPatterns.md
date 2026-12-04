# System Patterns - Uyuni Backend

> Reference document. Load with `@.agents/memory/systemPatterns.md` when the task touches architecture, design patterns, audit, RBAC, or the AI assistant.

## Layered Architecture
```
Routers (API) → Services (logic) → Repositories (data) → Models (entities)
```
- Routers: HTTP handlers, validation, RBAC enforcement
- Services: business logic, orchestration, transactions
- Repositories: data access, queries (inherit `BaseRepository[T]`)
- Models: SQLModel entities + Pydantic DTOs

## Module Anatomy (DDD-lite)
Each domain module ships: `routers.py` (aggregator), `service.py`, `repository.py`, `models.py`, `schemas.py`. Root module routers aggregate children to expose a unified prefix.

## Design Patterns

### Repository Pattern
```python
class BaseRepository[T](Protocol):
    def get_by_id(self, id: int) -> T | None: ...
    def get_all(self, skip: int, limit: int) -> list[T]: ...
    def create(self, entity: T) -> T: ...
    def update(self, entity: T) -> T: ...
    def delete(self, id: int) -> bool: ...
```
- Separation of concerns, testability through mocking, consistent CRUD interface
- `limit = min(max(1, limit), 500)` enforced in `get_all` to prevent DoS

### Unified Declarative Filtering (MANDATORY)
All list/count/report endpoints reuse `app/core/filters.py`:
- `BaseFilterParams`, `ListQueryMixin`, `SortQueryMixin`, `FilterSpec`, `FilterOp`
- `Annotated[<Module>ListQuery, Query()]` / `Annotated[<Module>FilterParams, Query()]`
- Whitelist `filter_fields` on the `BaseRepository` subclass
- Supported ops: `eq`, `neq`, `in`, `gte`, `lte`, `gt`, `lt`, `ilike`, `is_null`, `date_from`, `date_to`
- Never duplicate `if filter_x: extra_filters.append(...)` between `get_all()` and `count()`
- `extra_filters` is reserved for relational subqueries/joins only

### Dependency Injection
FastAPI `Depends()` throughout. Services injected into routers, repositories into services, sessions into repositories.

### Dynamic Modular Catalogs
- Central `global_registry` maps slugs to `CatalogProvider` protocols
- Self-registration inside domain catalogs `__init__.py` (avoids cyclical imports)
- Dual endpoints:
  - `GET /api/catalogs/{name}` — individual selector
  - `POST /api/catalogs/bulk` — high-performance batch loader (single HTTP roundtrip)

### Decentralized Domain Manifests
Each module defines groups, modules, routes, icons, permissions in `manifest.py`. Central `ManifestRegistry` (`app/core/manifests/`) syncs idempotently on startup with automatic soft-deactivation (`is_active=False`) of removed items.

## Authentication Flow
```
Login → Validate Credentials → Check Lockout → Generate Tokens
         ↓                      ↓
    Failed Attempts         Lock Account (5 failures)
```
- **Token Rotation**: refresh tokens rotated (invalidated) on every use
- **Robust Logout**: tokens revoked via `UserRevokedToken` blacklist
- Account lockout after 5 failed attempts (`SECURITY_LOGIN_MAX_ATTEMPTS`), unlock after `SECURITY_LOCKOUT_MINUTES`

## RBAC System
```
User → Role → RoleModule → Module + Permissions (CRUD)
```
- `PermissionChecker` dependency verifies aggregated permissions from all user roles
- **Implicit Read**: assigning a module to a role grants read access
- **Superuser**: bypasses all RBAC key checks
- **Scope All (`scope_all`)**: in `RoleModule` and `UserModulePermission`, indicates whether the role grants access to all system records (`True`, Admin/Supervisor) or only records authored by/assigned to the user (`False`, Self/Own). Handled in `AuthService.get_role_menu` (`scope_all=rm.scope_all`).
- Active role selection via `X-Active-Role` header

## Unified Catalog Hub Pattern (UI/UX Mandatory)
Low-frequency reference data (categories, channels, live baskets, investment rounds) NEVER clutters the sidebar. Consolidate into a single `Catálogos` route rendered with PrimeNG tabs (`p-tabs`). Sidebar is reserved for high-frequency transactional workflows (Sales, Products, Batches, Product Masters).

## Commerce AI Assistant Pattern
```
POST /api/commerce/assistant/chat
  → extract_item_numbers & extract_search_terms (strip inquiry verbs & stop words)
  → semantic expansion (SYNONYM_GROUPS: domotica, auto, celular, etc.)
  → search_relevant_products (up to 35 candidates with available stock)
  → build_system_prompt (tri-pricing: P. Publicado, Piso Regateo, P. Lista)
  → call_llm (multi-provider fallback: Groq → Mistral → Gemini)
  → extract_cited_item_numbers (tolerates bold, hashes, tables)
  → ui_products filtered to only cited items
  → ChatAssistantResponse
```

### Tri-Pricing Protocol
1. `published_price` (`P. Publicado`): primary customer-facing sale price.
2. `minimum_price` (`Piso Regateo`): strict break-even floor. If `published_price == minimum_price`, alert "Precio Fijo (Sin regateo)".
3. `official_price` (`P. Lista`): external Bolivia market benchmark for savings arguments.

### Card Synchronization
UI cards in the frontend drawer strictly render products cited by the LLM response, avoiding pollution with discarded candidates.

## Audit System (CDC & Observability)
```
Request → Middleware (sets ContextVars user/IP) → Business Logic → SQLAlchemy Hooks (CDC) → audit_log
```
- **Zero-Noise CDC Filter** (`app/core/audit/hooks.py`): records `old` vs `new` diffs on `INSERT`/`UPDATE`/`DELETE`. Updates without effective attribute changes (`changes: null`) are auto-discarded.
- **Excluded Framework Entities**: `Module`, `ModuleGroup`, `RoleModule`, `UserLogLogin`, `UserRevokedToken`, `AuditLog` omitted from CDC to avoid noise on startup manifest syncs.
- **ContextVars Continuity**: `AuditMiddleware` always sets request context (`user_id`, `ip_address`, `username`, `user_agent`) so all data mutations have full attribution even when HTTP access logging is disabled.
- **Separation of Concerns**: HTTP access logging to DB disabled by default (`ENABLE_ACCESS_AUDIT=False`) to protect backups and performance; network traffic goes to stdout via structlog/Nginx.
- **Cold Storage**: `scripts/archive_audit.py` archives and prunes old logs.
- **Singular Table**: `audit_log`.

## Error Handling
Custom exception hierarchy (all extend `CustomException`):
- `NotFoundException` → 404
- `BadRequestException` → 400
- `UnauthorizedException` → 401
- `ForbiddenException` → 403
- `InternalServerErrorException` → 500 (with logging)

Global handlers registered in `app/core/handlers.py`.

## Testing Strategy
- **Unit Tests**: services, utilities
- **Integration Tests**: API endpoints
- **Security Tests**: auth, RBAC
- **In-Memory SQLite** for speed and isolation (`tests/conftest.py`)
- Fixtures: `db_session`, `test_user`, `auth_headers`

## Documentation Endpoints
- `/docs` — Swagger UI
- `/redoc` — custom CDN version (avoids errors)
- `/` — landing page
