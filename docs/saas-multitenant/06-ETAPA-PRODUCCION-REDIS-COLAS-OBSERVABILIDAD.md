# Etapa 6: Hardening Enterprise — Redis, Idempotencia, Colas, Observabilidad y Versionado

> **Objetivo**: Preparar la plataforma para producción multi-cliente de alta disponibilidad, escalado horizontal (múltiples réplicas), tolerancia a fallos de red y observabilidad SRE.  
> **Dependencias**: Etapas 1 a 5 (aunque Redis puede introducirse gradualmente desde la Etapa 4 si ya desplegarás más de 1 réplica).

---

## 1. Piezas Estándar de la Industria (Sin Reinventar la Pólvora)

### 1.1 Redis Centralizado (`redis.asyncio` / `redis`)
Reemplaza cualquier estado en memoria de proceso para permitir escalar a 2+ contenedores/workers:
- **Caché de `TenantGuard` y RBAC**:
  - Clave `tenant_member:{tenant_id}:{user_id}` (TTL 60–300s) + `rbac_perms:{tenant_id}:{user_id}`.
  - **Invalidación activa**: Al desactivar un `tenant_user`, cambiar su rol, modificar `role_module` o suspender un `tenant`, borrar las claves afectadas inmediatamente (`DEL` / pubsub o pattern por tenant).
- **Rate Limiting por Tenant y Tier de Plan**:
  - En SaaS B2B, varios empleados de la misma oficina comparten IP pública (NAT). Limitar solo por IP castiga injustamente a un cliente entero.
  - Configurar `slowapi` o rate limiter custom sobre Redis con llave combinada:
    - Endpoints públicos (`/auth/login`, `/public/...`): por IP + email.
    - Endpoints autenticados: por `tenant_id` (con cuota escalada según `plan.tier_level`: Free = 120 req/min, Pro = 600 req/min, Enterprise = 2000 req/min).

### 1.2 Idempotencia en Mutaciones Críticas (`Idempotency-Key`)
*Estándar usado por Stripe/PayPal y definido en la Constitución del proyecto NestJS.*
- **Dónde aplicarlo**:
  - `POST /api/v1/commerce/sales` (evitar cobrar o registrar 2 veces la misma venta si falló el Wi-Fi del POS y el frontend reintenta).
  - `POST /api/v1/tenancy/tenants` y cambios de plan/pagos.
  - `POST /api/v1/tenancy/invitations`.
- **Cómo funciona**:
  1. Si el request trae header `Idempotency-Key: <uuid>`, calcular hash `(tenant_id, user_id, method, path, body_hash, key)`.
  2. Consultar en Redis (o tabla `idempotency_record` con TTL 24h):
     - Si está `IN_PROGRESS` → devolver `409 Conflict` (evita doble ejecución concurrente).
     - Si está `COMPLETED` con mismo `body_hash` → devolver exactamente el mismo HTTP status y JSON guardado sin volver a tocar DB.
     - Si mismo key pero diferente `body_hash` → devolver `422 Unprocessable Entity`.

### 1.3 Colas Asíncronas y Tareas en Background (`ARQ` o `Taskiq` sobre Redis)
*Equivalente en Python a BullMQ de NestJS, mucho más ligero que Celery para FastAPI.*
- **Mover fuera del request HTTP**:
  - Envío de emails (invitaciones a tenant, reset password, alertas de morosidad).
  - Borrado físico diferido en Cloudinary (`pending_asset_deletion`).
  - Generación de reportes/exportaciones pesadas o sincronización programada de Google Sheets (`sync_sheets`).
  - Limpieza periódica (`cron`) de `refresh_token` expirados e `idempotency_record` vencidos.
- **Patrón Outbox en DB** (para operaciones críticas): Si se registra una venta o se elimina un asset, guardar la intención en la misma transacción DB y que el worker la procese con reintentos exponenciales (*exponential backoff*).

### 1.4 Observabilidad SRE y Health Checks
1. **Logging estructurado (`structlog`)**:
   - Enriquecer automáticamente cada línea de log JSON con `request_id`, `tenant_id`, `user_id`, `route`, `duration_ms` y `status_code` leyendo desde `ContextVar`.
   - Redactar campos sensibles (`password`, `token`, `refresh_token`, `api_key`) antes de loguear.
2. **Health Probes reales**:
   - `GET /health/live`: proceso vivo (`200 OK`, sin dependencias externas).
   - `GET /health/ready`: verifica conexión real a PostgreSQL (`SELECT 1`) y Redis (`PING`); devuelve `503 Service Unavailable` si alguno cae (para Nginx / Docker / Kubernetes).
3. **OpenTelemetry (opcional al escalar)**:
   - `opentelemetry-instrumentation-fastapi` + `opentelemetry-instrumentation-sqlalchemy` + `opentelemetry-instrumentation-redis` agregando atributo `tenant.id` a cada span para diagnosticar rápidamente qué tenant genera queries lentas.

### 1.5 Versionado de API (`/api/v1`) y Compatibilidad Frontend
- Exponer rutas bajo `/api/v1/...` (estándar evolutivo para contratos OpenAPI consumidos por Angular `openapi-generator` / `ng-openapi-gen`).
- Durante el periodo de transición, mantener alias o redirección controlada en `/api/...` si tu frontend actual en producción aún apunta sin `/v1`, con header `Deprecation` para retirarlo limpiamente después.

---

## 2. Checklist de Lanzamiento SaaS (Production Readiness Gate)

- [ ] **Seguridad**: `CORS` restringido a dominios productivos, headers de seguridad (`X-Content-Type-Options`, `X-Frame-Options`, HSTS en Nginx), secrets rotados, usuario DB de aplicación sin `SUPERUSER` ni `BYPASSRLS`.
- [ ] **Aislamiento**: Suite anti-fugas y RLS Coverage Gate pasando en CI contra PostgreSQL real en cada PR.
- [ ] **Resiliencia**: `Idempotency-Key` activo en ventas POS; `/health/ready` validando Postgres + Redis; backups automáticos diarios (`pg_dump` / snapshots Neon) con prueba de restauración mensual.
- [ ] **Operación**: Panel/endpoints de `PlatformAdmin` para crear planes, suspender tenants morosos, auditar `audit_log` por tenant y monitorear cuotas.
