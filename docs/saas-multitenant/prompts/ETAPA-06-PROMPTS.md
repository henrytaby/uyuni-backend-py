# Prompts — Etapa 6: Hardening Enterprise (Redis, Colas, Observabilidad y Versionado)

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 6** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md`.
2. Inspecciona `app/core/config.py`, `app/core/logging.py`, `app/core/tenancy/guards.py`, `app/auth/permissions.py`, `app/core/storage/asset_deletion.py`, `app/main.py`, `Dockerfile` y `render.yaml`.

### Alcance exacto de esta Etapa 6
1. **Redis Centralizado (`app/core/cache/`) compatible con `--workers 2`**:
   - Declarar `REDIS_URL: str | None = None` en `app/core/config.py` (`Settings`) y `.env.example`.
   - Cliente Redis (`redis.asyncio` / `redis`) con degradación segura a PostgreSQL si `REDIS_URL` no está configurado o si Redis no responde momentáneamente (**nunca fail-open** en seguridad).
   - Distribuir caché de `TenantGuard` y `PermissionChecker` en Redis con invalidación inmediata ante cambios de membresía, rol o permisos.
   - Rate Limiting distribuido en Redis: por IP+email en `/auth/login`, y por `tenant_id` escalado según `plan.tier_level` en endpoints autenticados.
2. **Worker de Colas `ARQ` sobre Redis consumiendo Outbox**:
   - Usar **`ARQ`** (elegido en ADR-009) para procesar `pending_asset_deletion` en Cloudinary, envío de emails pendientes y limpieza periódica (`cron`) de `refresh_token`, `idempotency_record` vencidos (`> 24h`) y `user_log_login` antiguos (el archivado de `audit_log` se documenta aparte con rol de mantenimiento por ser append-only).
   - Documentar el servicio `systemd` adicional del worker para Oracle VPS.
3. **Pool DB Configurable, Security Headers, Graceful Shutdown y Observabilidad SRE**:
   - Declarar `DB_POOL_SIZE: int = 5` y `DB_MAX_OVERFLOW: int = 10` en `app/core/config.py` / `app/core/db.py`.
   - Agregar middleware de Security HTTP Headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `HSTS` en prod) y cierre ordenado de pools DB/Redis en `lifespan()`.
   - Enriquecer `structlog` con `request_id`, `tenant_id`, `user_id` y redacción estricta de secretos (`password`, `token`, `refresh_token`, `access_token`, `api_key`, `mfa_secret`).
   - Exponer `GET /health/live` (200 sin DB) y `GET /health/ready` (verifica Postgres `SELECT 1` + Redis `PING` si habilitado, 503 si falla), **manteniendo `GET /health` compatible con `render.yaml`**.
4. **API Versioning (`/api/v1`) y Config**:
   - Exponer routers bajo `/api/v1/...` manteniendo compatibilidad temporal en `/api/...` con header `Deprecation: true`.
   - Actualizar `.env.example` (`REDIS_URL`, `MIGRATION_DATABASE_URL`, `APP_ENCRYPTION_KEY`, etc.) y advertir sobre `BACKEND_CORS_ORIGINS` en `render.yaml`.
5. **Tests**:
   - Invalidación de caché de `TenantGuard`/RBAC, degradación segura sin Redis, `/health`, `/health/live`, `/health/ready`, redacción de logs y `/api/v1` + compatibilidad `/api`.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Principal SRE & SaaS Security Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 6** sin editar archivos aún.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md`
- `Dockerfile` y `render.yaml`

### Checklist estricto de Auditoría (Etapa 6)
1. **Multi-Worker (`--workers 2`) y Degradación Segura**:
   - ¿Queda algún estado crítico de seguridad o caché en memoria local de proceso?
   - ¿Si Redis falla, `TenantGuard` y `PermissionChecker` consultan PostgreSQL (fail-safe) en lugar de dejar pasar?
2. **Logs, Secretos y Health Probes**:
   - ¿`structlog` redacta contraseñas, JWTs, refresh tokens y API keys?
   - ¿`/health` sigue respondiendo para `render.yaml` + UptimeRobot, además de `/health/live` y `/health/ready`?
3. **Outbox y Workers**:
   - ¿Los jobs en background son idempotentes ante reintentos?
4. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports`, `venv/bin/ruff check` y valida `.env.example`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers / Hallazgos**
- **Resultados exactos de checks**
```
