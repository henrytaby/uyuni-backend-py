# Prompts — Etapa 6: Hardening Enterprise (Redis, Idempotencia, Colas y SRE)

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 6** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md`.
2. Inspecciona `app/core/config.py`, `app/core/logging.py`, `app/core/tenancy/guards.py`, `app/auth/permissions.py`, `app/core/storage/asset_deletion.py`, `app/main.py`, `Dockerfile` y `render.yaml`.

### Alcance exacto de esta Etapa 6
1. **Redis Centralizado (compatible con `--workers 2` y fallback gracioso si `REDIS_URL` no está configurado en local/test)**:
   - Cliente Redis (`redis.asyncio` / `redis`) en `app/core/cache/`.
   - Mover caché de membresías (`TenantGuard`) y permisos efectivos (`PermissionChecker`) a Redis con invalidación inmediata al modificar `tenant_user`, `tenant_user_role`, `role` o `role_module` (vía eventos del EventBus de Etapa 5).
   - Rate Limiting distribuido sobre Redis: por IP+email en `/auth/login`, y por `tenant_id` escalado según `plan.tier_level` en endpoints autenticados.
2. **Idempotencia (`Idempotency-Key`)**:
   - Implementar middleware/dependency de idempotencia respaldado en Redis (y/o tabla fallback) para mutaciones críticas: `POST .../commerce/sales`, `POST .../tenancy/invitations` y endpoints de alta/plan de tenants.
   - Validar conflictos de payload (`422`), ejecución concurrente (`409`) y replay exacto de respuesta en reintentos con el mismo `Idempotency-Key`.
3. **Colas Asíncronas (`ARQ` o `Taskiq` sobre Redis)**:
   - Worker separado ejecutable en `systemd` para:
     - Procesar `pending_asset_deletion` en Cloudinary.
     - Envío de emails de invitación / notificaciones.
     - Limpieza periódica de `refresh_token` expirados.
4. **Observabilidad SRE y Health Probes**:
   - Enriquecer `structlog` con `request_id`, `tenant_id`, `user_id` y redacción estricta de secretos (`password`, `token`, `refresh_token`, `api_key`).
   - Exponer `GET /health/live` (200 sin DB) y `GET /health/ready` (verifica Postgres `SELECT 1` + Redis `PING` si habilitado, 503 si falla), manteniendo `/health` compatible con `render.yaml`.
5. **API Versioning (`/api/v1`)**:
   - Exponer routers bajo `/api/v1/...` manteniendo compatibilidad temporal con `/api/...` (con header `Deprecation: true`) para no romper clientes actuales durante la transición.
6. **Tests**:
   - Idempotencia en ventas (doble POST con mismo `Idempotency-Key` no vende ni cobra dos veces; payload distinto da `422`).
   - Invalidación de caché al revocar membresía o cambiar rol.
   - `/health/live` y `/health/ready`.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría Final (Copiar en un Chat B nuevo)

```text
Actúa como **Principal SRE & SaaS Security Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 6** y realiza la revisión final de producción sin editar archivos aún.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/00-MASTER-PLAN.md`
- `docs/saas-multitenant/06-ETAPA-PRODUCCION-REDIS-COLAS-OBSERVABILIDAD.md`
- `Dockerfile` y `render.yaml`

### Checklist estricto de Auditoría Final
1. **Multi-Worker & Redis (`--workers 2` en `Dockerfile`)**:
   - ¿Existe algún estado crítico en memoria de proceso que se desincronice entre workers en producción?
   - ¿La invalidación de caché en Redis ocurre al desactivar un `tenant_user` o cambiar permisos?
2. **Idempotencia en POS**:
   - ¿La llave de idempotencia está scopenada por `(tenant_id, user_id, method, path, idempotency_key)` para que dos tenants usando el mismo UUID no colisionen?
   - ¿Reintentar `POST /commerce/sales` con el mismo `Idempotency-Key` devuelve la venta original sin duplicar `commerce_sale` ni descontar stock dos veces?
3. **Logging, Secretos y Healthchecks**:
   - ¿`structlog` redacta passwords, JWTs, refresh tokens y API keys de IA?
   - ¿`/health` sigue funcionando para `render.yaml` además de `/health/live` y `/health/ready`?
   - ¿`render.yaml` y `.env.example` documentan todas las nuevas variables (`REDIS_URL`, `MIGRATION_DATABASE_URL`, etc.)?
4. **Verificación completa**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports`, `venv/bin/ruff check` y revisa el workflow `.github/workflows/ci.yml`.

### Formato de salida
- **Estado**: `LISTO PARA PRODUCCIÓN` o `RECHAZADO (pendientes)`
- **Checklist de despliegue en Oracle Free Tier VPS (systemd + Nginx + Postgres + Redis) y Render**
- **Resultados exactos de checks**
```
