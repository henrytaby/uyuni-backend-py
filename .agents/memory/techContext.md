# Technical Context - Uyuni Backend

> Reference document. Load with `@.agents/memory/techContext.md` when the task touches env vars, project structure, API endpoints, database schema, deployment, or testing commands.

## Tech Stack
- **Framework**: FastAPI (Python 3.14.6) with Pydantic v2
- **ORM**: SQLModel (SQLAlchemy 2.0 async + Pydantic v2)
- **DB**: PostgreSQL (prod) / SQLite (dev/test)
- **Auth**: JWT (PyJWT) + bcrypt, access/refresh token rotation
- **Migrations**: Alembic (never `create_all()` in prod)
- **Logging**: structlog (context-aware, request tracing)
- **Quality**: Ruff (lint+format), Mypy (types), pytest + pytest-asyncio

## Dev Setup
```bash
python3.14 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
venv/bin/alembic upgrade head
venv/bin/uvicorn app.main:app --reload
```
All Python tools MUST run with `venv/bin/` prefix: `venv/bin/pytest`, `venv/bin/ruff`, `venv/bin/mypy`, `venv/bin/alembic`, `venv/bin/python`. Never bare names.

## Environment Variables

| Variable | Description | Default |
|---|---|---|
| `PROJECT_NAME` | Application name | `"Uyuni-BackEnd"` |
| `VERSION` | API version | `"v1"` |
| `PORT` | Server port | `8000` |
| `ENVIRONMENT` | Runtime environment | `"local"` |
| `BACKEND_CORS_ORIGINS` | Allowed CORS origins | `[]` |
| `DATABASE_URL` | PostgreSQL connection string | **Required** |
| `SECRET_KEY` | JWT signing key | **Required** |
| `ALGORITHM` | JWT algorithm | **Required** |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime (minutes) | **Required** |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token lifetime (days) | **Required** |
| `SECURITY_LOGIN_MAX_ATTEMPTS` | Failed attempts before lockout | `5` |
| `SECURITY_LOCKOUT_MINUTES` | Account lockout duration (minutes) | `15` |
| `TIME_ZONE` | UTC offset | **Required** |
| `ENABLE_ACCESS_AUDIT` | Enable HTTP access logging to DB (`audit_log`) | `False` |
| `ENABLE_DATA_AUDIT` | Enable CDC audit logging for data mutations | `True` |
| `ENABLE_ACCESS_LOGS` | Master switch for access logging | `True` |
| `ACCESS_LOGS_ONLY_ERRORS` | Only log 4xx/5xx responses | `False` |
| `AUDIT_EXCLUDED_PATHS` | Paths excluded from audit | `[...]` |
| `AUDIT_LOG_EXCLUDE_STATUS_CODES` | Status codes excluded from audit log | `[404]` |
| `AUDIT_LOG_INCLUDED_METHODS` | HTTP methods included in audit log | `["GET","POST","PUT","PATCH","DELETE"]` |

## Project Structure
```
uyuni-backend-py/
├── app/
│   ├── auth/              # Auth module (routers, service, utils, permissions, dependencies, schemas)
│   ├── core/              # Core utilities
│   │   ├── audit/         # Audit logging system
│   │   ├── catalogs/      # Dynamic catalogs registry
│   │   ├── manifests/     # Domain manifest registry
│   │   ├── storage/       # Cloudinary + asset deletion
│   │   ├── config.py      # Settings (Pydantic BaseSettings)
│   │   ├── db.py          # Async engine + session
│   │   ├── exceptions.py  # CustomException hierarchy
│   │   ├── handlers.py    # Global exception handlers
│   │   ├── logging.py     # structlog configuration
│   │   ├── repository.py  # BaseRepository[T]
│   │   ├── filters.py     # Unified Declarative Filtering (MANDATORY)
│   │   ├── network.py     # IP extraction, request context
│   │   ├── transactions.py
│   │   └── routers.py     # Health check
│   ├── models/            # Core SQLModel entities (user, role, module, audit, mixins)
│   ├── modules/           # Domain modules
│   │   ├── commerce/      # Commerce domain
│   │   ├── core/          # Core business domain (users)
│   │   └── tasks/         # Task management
│   ├── util/
│   └── main.py
├── alembic/               # Migrations
├── tests/                 # Test suite (conftest.py + test_*.py + auth/)
├── docs/                  # Documentation
├── seeds/                 # DB seed scripts (users, modules)
└── scripts/               # Utility scripts (sync_siger, sync_sheets_novabox, archive_audit, etc.)
```

## API Endpoints

### Auth (`/auth`)
- `POST /auth/login` — login
- `POST /auth/refresh` — refresh access token
- `POST /auth/logout` — logout (token blacklist)
- `GET /auth/me` — current user info
- `PUT /auth/role` — set active role

### Commerce (`/commerce`)
- `/commerce/products` — product SKUs CRUD, pricing overrides, status transitions, real warehouse images (`/images`)
- `/commerce/product-masters` — master product catalog definitions, multi-image gallery, multi-portal external links
- `/commerce/batches` — import batches and landed cost control
- `/commerce/sales` — atomic sales and items
- `/commerce/categories` — product categories CRUD
- `/commerce/channels` — sales channels CRUD
- `/commerce/storage-locations` — storage locations CRUD
- `/commerce/rounds` — investment rounds CRUD + metrics + recalculate
- `/commerce/catalogs` — dynamic catalogs hub
- `/commerce/assistant/chat` — AI copilot

### Core (`/core`)
- `/core/users` — user accounts CRUD, search, count

### Tasks (`/tasks`)
- `/tasks/tasks` — task CRUD

### Dynamic Catalogs (`/api/catalogs`)
- `GET /api/catalogs/{name}` — dynamic selector
- `POST /api/catalogs/bulk` — high-performance batch loader

## Database Schema (Singular Table Naming — MANDATORY)

### Core
- `user` — accounts & authentication
- `role` — user roles
- `user_role` — user-role mappings
- `role_module` — role-permission mappings
- `module` — system modules
- `module_group` — system module groups
- `user_revoked_token` — blacklisted revoked tokens
- `user_log_login` — login security audit
- `task` — operational tasks
- `audit_log` — CDC change records

### Commerce
- `commerce_product` — individual SKUs (physical units per batch, `published_price`, `minimum_price`, `cost_price`, `condition`, `merma`)
- `commerce_product_master` — master definitions (`item_number` auto-generated, `published_price`, `minimum_price`, `official_price`, marketing, specs)
- `commerce_product_master_image` — multi-photo gallery (Cloudinary, `image_type: CATALOG|REAL|MARKETING|BANNER`, `is_public`, `is_cover`, `sort_order`)
- `commerce_product_master_external_link` — multi-portal links (`link_type: REFERENCE|MARKETPLACE`, auto `detect_portal`, `is_public`, `is_primary`)
- `commerce_batch` — import containers & boxes (`costing_method: WEIGHTED_RETAIL|SPECIFIC_ITEM|FLAT_AVERAGE`)
- `commerce_sale` — sales transactions
- `commerce_sale_item` — items sold per transaction
- `commerce_category` — product categories
- `commerce_channel` — sales channels
- `commerce_storage_location` — storage locations (renamed from `live_basket`)
- `commerce_investment_round` — investment rounds
- `pending_asset_deletion` — outbox for async asset cleanup

## Deployment Options
- **Vercel Serverless**: `vercel.json` routing, env vars via dashboard, migrations run separately.
- **Render**: `render.yaml`, SPA rewrites, Brotli, IP extraction.
- **VPS Ubuntu**: Certbot (rate-limit mitigation), Cloudflare, ZeroSSL.
- **Docker**: `Dockerfile` provided.

Production checklist: Alembic migrations only, connection pooling, proper CORS, HTTPS, rate limiting, monitoring/alerting.

## Testing
```bash
venv/bin/pytest                                  # all tests
venv/bin/pytest --cov=app                        # with coverage
venv/bin/pytest tests/test_rbac.py               # specific file
venv/bin/pytest tests/test_commerce.py -q --tb=short --disable-warnings
```
- `tests/conftest.py` — fixtures and test config
- `tests/test_*.py` — integration tests
- `tests/auth/` — auth-specific tests

## Reference Documentation
- `docs/RBAC_GUIDE.md` · `docs/AUTHENTICATION_GUIDE.md` · `docs/AUTH_ANALYSIS.md`
- `docs/ALEMBIC_GUIDE.md` · `docs/AUDIT_GUIDE.md`
- `docs/CORE_MODULE_GUIDE.md` · `docs/COMMERCE_MODULE_GUIDE.md`
- `docs/DESIGN_PATTERNS_GUIDE.md` · `docs/SOLID_GUIDE.md` · `docs/QUERY_SYSTEM_GUIDE.md`
- `docs/DEVELOPER_GUIDE.md` · `docs/CODE_STANDARDS_REVIEW.md` · `docs/QUALITY_GUIDE.md`
- `docs/EXCEPTION_HANDLING_GUIDE.md` · `docs/OBSERVABILITY_GUIDE.md`
- `docs/FRONTEND_AUTH_GUIDE.md` · `docs/TESTING_GUIDE.md`
- `docs/PROJECT_ANALYSIS.md` · `docs/PROJECT_ANALYSIS_REVIEW.md`
- `docs/commerce/*` · `docs/core/*` · `docs/sales/*` · `docs/deployment/*` · `docs/manuales/*` · `docs/developer_guide/*`

## Utility Scripts
- `scripts/archive_audit.py` — archive and prune old audit logs (cold storage)
- `scripts/demo_audit.py` — audit system demo
- `scripts/reset_db_schema.py` — reset DB schema
- `scripts/sync_siger.py` — ETL sync from Siger
- `scripts/sync_sheets_novabox.py` — ETL sync from Google Sheets
- `scripts/replicate_local_to_neon.py` — replicate local DB to Neon
- `scripts/migrate_to_product_masters.py` — migration helper
- `scripts/upload_catalog_images.py` — bulk image upload
- `scripts/process_asset_deletions.py` — process pending asset deletion outbox
