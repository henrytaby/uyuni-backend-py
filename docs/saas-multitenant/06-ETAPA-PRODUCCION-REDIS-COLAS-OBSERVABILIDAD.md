# Etapa 6: Hardening Enterprise — Redis, Colas, Observabilidad y Versionado

> **Objetivo**: Preparar la plataforma para producción multi-worker (`--workers 2` en `Dockerfile` o múltiples procesos `systemd`), alta disponibilidad, colas en segundo plano sobre Outbox y observabilidad SRE.  
> **Dependencias**: Etapas 1 a 5.

---

## 1. Piezas Estándar de la Industria (Compatible con VPS 4 GB RAM y Render)

### 1.1 Redis Centralizado (`redis.asyncio` / `redis`)
Con `--workers 2` en [`Dockerfile`](../../../Dockerfile#L32), los procesos no comparten memoria RAM. Redis resuelve esto consumiendo ~30–128 MB RAM (`maxmemory 128mb`):
- **Caché distribuida de `TenantGuard` y `PermissionChecker`**:
  - Claves `tenant_member:{tenant_id}:{user_id}` y `rbac_perms:{tenant_id}:{user_id}` (TTL 60–300s).
  - Invalidación inmediata al desactivar `tenant_user`, cambiar rol o modificar `role_module`.
- **Rate Limiting distribuido por Tenant y Plan**:
  - Endpoints públicos (`/auth/login`, `/public/...`): por IP + email.
  - Endpoints autenticados: por `tenant_id` escalado según `plan.tier_level` (ej. Free 120 req/min, Pro 600 req/min, Enterprise 2000 req/min).
- **Aceleración de `Idempotency-Key`**:
  - Opcionalmente cachear en Redis sobre el respaldo durable de `idempotency_record` (Etapa 5).
- **Fallback gracioso y configuración**: Declarar `REDIS_URL: str | None = None` en `app/core/config.py` y `.env.example`. Si `REDIS_URL` no está definido en desarrollo local/SQLite tests, operar contra PostgreSQL / modo directo sin exigir instalar Redis en la laptop de desarrollo.

### 1.2 Colas Asíncronas (`ARQ` sobre Redis)
Worker separado (`systemd` en Oracle VPS) con **`ARQ`** (elegido por ligereza sobre Redis y asyncio frente a Celery/Taskiq) consumiendo eventos del **Outbox Transaccional** (Etapa 5):
- Procesar `pending_asset_deletion` en Cloudinary con reintentos exponenciales.
- Envío de emails de invitación / alertas de morosidad / recibos.
- Limpieza periódica (`cron`) de `refresh_token` expirados, `idempotency_record` vencidos (`> IDEMPOTENCY_RECORD_TTL_HOURS`) y `user_log_login` antiguos (`90–180 días` calientes). *(Nota: el archivado/rotación de `audit_log` se ejecuta con rol de mantenimiento o particionado fuera del rol runtime de la app, ya que `audit_log` es append-only por trigger + `REVOKE`).*

### 1.3 Pool Tuning, Security Headers, Graceful Shutdown y Observabilidad SRE
1. **Pool DB configurable (`app/core/config.py` + `app/core/db.py`)**:
   - Declarar `DB_POOL_SIZE: int = 5` y `DB_MAX_OVERFLOW: int = 10` (con `--workers 2`, evita saturar límites de Neon Free Tier y sigue siendo ampliable en Oracle VPS).
2. **Security HTTP Headers + Graceful Shutdown**:
   - Middleware ligero agregando `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin` y `Strict-Transport-Security` en producción.
   - En `lifespan()`, asegurar cierre ordenado de pools DB y cliente Redis al recibir `SIGTERM` con `--workers 2`.
3. **`structlog` enriquecido**:
   - Inyectar automáticamente `request_id`, `tenant_id`, `user_id`, `route`, `duration_ms`, `status_code` desde `ContextVar`.
   - Redactar estrictamente `password`, `token`, `refresh_token`, `access_token`, `api_key`, `mfa_secret`.
4. **Health Probes compatibles con [`render.yaml`](../../../render.yaml#L10)**:
   - `GET /health/live`: `200 OK` sin consultar DB.
   - `GET /health/ready`: valida PostgreSQL (`SELECT 1`) + Redis (`PING` si `REDIS_URL` está configurado); devuelve `503` si falla.
   - Mantener `GET /health` funcionando según [`render.yaml`](../../../render.yaml#L10) (`healthCheckPath: /health`) para no romper deploys ni UptimeRobot.
5. **OpenTelemetry (opcional)**: instrumentación FastAPI + SQLAlchemy propagando `tenant.id` en cada span.

### 1.4 Versionado de API (`/api/v1`) y CORS Estricto
- Exponer routers bajo `/api/v1/...` para contratos OpenAPI consumidos por Angular (`ng-openapi-gen`).
- Mantener compatibilidad temporal en `/api/...` con header `Deprecation: true` durante la transición del frontend.
- Actualizar `.env.example` y [`render.yaml`](../../../render.yaml#L17-L18) para restringir `BACKEND_CORS_ORIGINS` en producción.

---

## 2. Rollback Runbook (Etapa 6)

1. Si Redis cae o presenta errores en producción: el cliente de caché debe degradar de forma segura (*fail-safe*): `TenantGuard` y `PermissionChecker` consultan directamente PostgreSQL (no dejan pasar sin validar!).
2. Si el worker `ARQ` se detiene: los eventos permanecen seguros en la tabla Outbox / `pending_asset_deletion` sin perderse y se procesan al reiniciar el worker.

---

## 3. Criterios de Aceptación

- [ ] Con `--workers 2`, revocar un `tenant_user` en el worker 1 invalida inmediatamente el acceso en el worker 2.
- [ ] Si Redis está apagado en local, los tests pasan y `TenantGuard` sigue validando contra DB (fail-safe, nunca fail-open).
- [ ] `/health`, `/health/live` y `/health/ready` responden correctamente.
- [ ] `structlog` nunca imprime contraseñas, tokens ni secretos en logs JSON.
