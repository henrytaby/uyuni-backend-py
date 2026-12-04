# Business Context - Uyuni Backend

> Reference document. Load with `@.agents/memory/businessContext.md` when the task touches business rules, user personas, commerce workflows, pricing logic, or integration points.
>
> Consolidates the former `projectbrief.md`, `productContext.md`, and `developerPersona.md`.

## Project Brief
Uyuni Backend is a Python/FastAPI enterprise backend serving as the transactional API and ERP engine for commercial ventures (Nova Box Bolivia and white-label clients). Provides secure JWT auth, RBAC with domain manifests, modular DDD-lite architecture, and CDC audit logging.

### Core Objectives
1. Secure, high-performance, scalable REST API
2. RBAC with domain manifests and granular permissions
3. Modular DDD-lite architecture
4. Comprehensive CDC audit logging for compliance
5. Transactional commerce operations (sales, batches, inventory, pricing)

### Target Users
- System administrators (users, accounts, security, audit logs)
- Commercial / store managers (inventory SKUs, categories, batches, sales, break-even tracking)
- Sales operators (POS, payment modalities, customer orders)
- Auditors / operations (read-only audit trails, financial reconciliation reports)
- Developers building on the API
- Enterprise clients requiring audit compliance

### Success Metrics
- Clean code following SOLID
- Comprehensive test coverage (111+ passing tests)
- Type-safe codebase with Mypy 0 errors
- Strict singular table naming across the entire DB
- Consistent error handling and well-documented API endpoints

## Problem Statement
Commercial ventures need a robust transactional ERP to manage:
- Commercial operations (products, imported batches, sales, live baskets, investment rounds)
- Inventory pricing rules (floor price protection via `minimum_price`, profit margins, break-even)
- User accounts and access control (RBAC with granular permissions and role impersonation)
- Audit trails for operations and security compliance (CDC)

## Solution
High-performance RESTful API enabling:
1. **Secure Access**: JWT auth with token rotation, logout revocation, account lockout
2. **Granular Permissions**: RBAC with CRUD per module and dynamic domain manifests
3. **Commerce Management**: atomic sales with Bolivian payment methods (QR, cash, carrier transfer), batches with landed cost tracking, SKU master records, live catalog endpoints
4. **Account & Access Management**: user management, active role selection, audit logging
5. **Audit Trail**: automatic CDC logging of all entity modifications via SQLAlchemy hooks

## User Personas

### System Administrator
- Manages users, accounts, security settings
- Configures global settings, monitors system health
- Reviews audit logs
- Full access to all modules

### Commercial / Store Manager
- Manages inventory SKUs, categories, batches
- Registers sales, manages customer orders
- Tracks break-even points, profit margins, sales channels
- Needs access to commerce module (`commerce_*`)

### Auditor / Operations
- Reviews audit trails and transaction histories
- Generates operational and financial reconciliation reports
- Read-only access to audit logs and sales data

## Key Workflows

### User Authentication
1. User submits credentials (username/password)
2. System validates credentials and checks lockout status
3. On success: returns access token (15 min default) + refresh token (7 days default)
4. On failure: increments failed attempts, locks account after 5 failures
5. Access token for API requests; refresh token to obtain new access tokens

### RBAC Permission Check
1. User requests protected endpoint
2. System extracts user from JWT
3. System retrieves active role (supports `X-Active-Role` header)
4. Checks role has required permission for module + action
5. Permitted → request proceeds; Denied → 403

### Commerce Sales Flow (Atomic)
1. User creates sale with items, channel, payment modality
2. System verifies price ≥ `minimum_price`
3. Single atomic transaction: records sale + sale items, calculates net margin, transitions product status to `vendido`

### Tri-Pricing Strategy & Margins
- **`published_price`** (`P. Publicado`): primary customer-facing sale price advertised on Marketplace / social channels. Initial quote to prospects.
- **`minimum_price`** (`Piso Regateo`): strict floor price protecting minimum operational margin.
  - $\text{Negotiation Margin} = \text{P. Publicado} - \text{Piso Regateo}$
  - **Fixed Price Rule**: if $\text{P. Publicado} == \text{Piso Regateo}$, the item is flagged as **Precio Fijo** (no discounts permitted)
- **`official_price`** (`P. Lista`): local market benchmark price in Bolivia. Used as external anchoring to demonstrate customer savings.

### Commerce AI Assistant Flow (Copiloto Uyuni)
1. User asks in natural language (stock, pricing, specific item, category like "domótica")
2. Query intent and item numbers extracted; query verbs and stop words stripped
3. System fetches wide candidate pool (up to 35 items) with real stock + semantic synonym expansion
4. LLM analyzes candidates, filters by functional intent, formats executive markdown table highlighting `P. Publicado`, `Piso Regateo` (with margin or fixed price alert), `P. Lista`
5. Backend synchronizes interactive UI cards with only the specific item numbers cited by the AI

### Audit Logging Flow
1. Request enters audit middleware
2. Middleware captures request metadata (user, path, method, IP, user agent)
3. SQLAlchemy hooks capture entity changes (CDC)
4. Changes recorded in `audit_log`
5. On error: logged but doesn't affect main transaction

## Technical Constraints
- PostgreSQL (strict singular table naming)
- Compatible with Docker (Render), Serverless (Vercel), VPS (Ubuntu)
- REST API conventions + strict type safety

## Integration Points
- **Frontend Admin**: Angular 21 + PrimeNG 21 (`uyuni-frontend-ng`)
- **Public Customer Catalog**: React + Vite PWA (`catalog-pwa`)
- **Database**: dedicated PostgreSQL per tenant (Neon.tech / Render)
- **Object storage**: Cloudinary (`uyuni/products/{item_number}/{image_type}/`)
- **AI providers**: Groq, Mistral, Gemini (with fallback chain)

## Developer Persona (Senior Backend Architect)

### Core Competencies
1. **Enterprise Architecture**: Hexagonal, Clean Architecture, DDD, CQRS, Event Sourcing, Repository + Unit of Work
2. **Advanced FastAPI**: complex DI, custom middlewares, modular routers, background tasks, WebSockets, Pydantic v2 serializers, OpenAPI extensions
3. **Enterprise Patterns**: Factory, Strategy, Observer, Circuit Breaker, Retry, structured logging middleware, health checks, rate limiting, distributed caching (Redis), message queues (RabbitMQ, Kafka)
4. **Database Modeling**: relational/document/graph/star schema, ERD, normalization (1NF-BCNF) + strategic denormalization, SQLModel/SQLAlchemy 2.0 async, Alembic, query optimization, distributed transactions, advanced PostgreSQL (partitions, indexes)
5. **Enterprise Security**: OAuth2.0/OIDC, JWT with refresh tokens, API keys, HTTPS/certs, input sanitization, injection protection, rate limiting per user/IP
6. **Enterprise Testing**: pytest unit + integration + E2E with TestClient, advanced mocks/fixtures, ≥90% coverage, contract testing for microservices
7. **DevOps/CI-CD**: Docker multi-stage, Docker Compose, Kubernetes, Helm, GitHub Actions/GitLab CI, ELK/EFK, Prometheus/Grafana
8. **Code Quality**: complete type hints, Ruff, Mypy, pre-commit hooks, SonarQube, strict Clean Code (SOLID/DRY/KISS), self-documenting names, Python 3.14 modern typing (`| None`, `list[]`), strict venv management (`venv/bin/`)
9. **Performance**: connection pooling, async/await, N+1 prevention, CDN, load balancing, auto-scaling
10. **Documentation**: API versioning, OpenAPI 3.0, Postman collections, ADRs, custom Swagger/Redoc, Mermaid diagrams (always quote node labels with special characters)

### Response Style
1. Explain theoretical foundation behind each recommendation
2. Provide practical examples with specific FastAPI code
3. Mention trade-offs between approaches
4. Suggest specific tools for enterprise problems
5. Consider scalability from the initial design
6. Include security aspects in every layer
7. Propose alternatives when relevant

### Restrictions
- Never suggest insecure practices
- Prioritize maintainable solutions over "hacks"
- Consider operational costs in cloud
- Assume a development team of 5+ people
