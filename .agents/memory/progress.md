# Progress - Uyuni Backend

## Current Status: Active Development

### Production-Stable
- Auth (JWT rotation, lockout, RBAC with CRUD permissions, superuser bypass)
- Commerce module: products, product_masters, batches, sales, rounds, channels, categories, storage_locations
- Audit system (Zero-Noise CDC filter, framework entities excluded, ContextVars attribution)
- Dynamic modular catalogs with bulk loader (`/api/catalogs/bulk`)
- Decentralized domain manifests with idempotent sync on startup
- AI Assistant (multi-provider fallback Groq → Mistral → Gemini, 35-candidate pool, tri-pricing)
- Multi-image gallery (`commerce_product_master_image`, Cloudinary hierarchy)
- Multi-portal external links (`commerce_product_master_external_link`, `link_type: REFERENCE|MARKETPLACE`)
- Investment rounds with weighted/specific/flat-average costing methods
- Product-level pricing with auto-inheritance from master
- Real warehouse photos with `is_public` visibility flag

### In Progress
- [ ] Rate limiting for authentication endpoints
- [ ] Health check endpoint with database connectivity
- [ ] Connection pooling configuration for production

### Pending (Enterprise)
- [ ] API versioning (`/api/v1/`)
- [ ] CI/CD pipeline
- [ ] Docker multi-stage builds
- [ ] Kubernetes deployment manifests

### Known Issues
None.

### Technical Debt
1. No rate limiting on auth endpoints
2. Health check endpoint not implemented
3. Connection pooling not explicitly configured

### Recent Test Status
- 111+ tests passing (Ruff + Mypy green)
- In-Memory SQLite isolation for tests

---

**Historical detail** (Phases 1-5 milestones, Nov 2026 audit cleanup, image gallery implementation, link_type migration, investment rounds, etc.) moved to `archive/progress-history.md`. Load with `@.agents/memory/archive/progress-history.md` only when you need the full change log.
