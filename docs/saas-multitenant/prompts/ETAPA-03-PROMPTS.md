# Prompts — Etapa 3: Autenticación Multi-Tenant, Refresh Rotation e Invitaciones

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 3** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md`.
2. Inspecciona `app/auth/` completo (`routers.py`, `service.py`, `schemas.py`, `utils.py`, `dependencies.py`) y `app/models/user.py`.

### Alcance exacto de esta Etapa 3
1. **Tabla y modelo `refresh_token` (Alembic + import en `alembic/env.py`)**:
   - Columnas: `id`, `user_id`, `tenant_id` (nullable para platform admins), `token_hash` (SHA-256 indexado), `is_revoked`, `expires_at`, `replaced_by_id` (self-FK), `ip_address`, `user_agent`, `created_at`.
   - Mantener compatibilidad limpia o migrar el flujo actual de `user_revoked_token`.
2. **Login Multi-Tenant (`POST /api/auth/login`)**:
   - Autenticar por `email` (manteniendo soporte temporal de `username` para no romper tu cliente actual en producción).
   - Mantener lockout tras 5 intentos fallidos (`failed_login_attempts`, `locked_until`) y registro en `user_log_login` (con `tenant_id` si aplica).
   - Consultar membresías activas en `tenant_user` JOIN `tenant`, seleccionar `initial_tenant_id` (o `preferred_tenant_slug`), generar `access_token` (claims: `sub`, `email`, `tenant_id`, `is_platform_admin`, `mfa_verified`, `jti`) y `refresh_token`.
   - Devolver `access_token`, `refresh_token`, `user`, `active_tenant` y `tenants[]`.
3. **Cambio de contexto (`POST /api/auth/switch-tenant`)**:
   - Validar membresía activa en `tenant_user` y `tenant.is_active == True` para el `tenant_id` destino.
   - Emitir nuevo `access_token` con el nuevo `tenant_id` y actualizar/rotar el `refresh_token` asociado a ese nuevo `tenant_id`.
4. **Refresh Rotation con preservación de `tenant_id` (`POST /api/auth/refresh`)**:
   - **CRÍTICO**: Preservar el `tenant_id` guardado en el `refresh_token` (nunca resetear al primer tenant de la lista).
   - Validar que `tenant_user.is_active` y `tenant.is_active` sigan activos al momento de rotar.
   - Si el `refresh_token` presentado ya estaba `is_revoked == True`: detectar reuso, revocar toda la familia/sesiones activas afectadas, registrar en `audit_log` y devolver `401`.
5. **Logout (`POST /api/auth/logout` y `POST /api/auth/logout-all`)**: revocar token actual o todas las sesiones del usuario.
6. **Invitaciones (`POST /api/tenancy/invitations`, `POST /api/auth/accept-invitation`)**:
   - Generación de token aleatorio guardado como `token_hash` (SHA-256) con expiración.
   - Aceptación tanto para usuario nuevo (crea `user` + `tenant_user`) como para usuario ya existente (crea `tenant_user` en el nuevo emprendimiento).
7. **Tests completos**: login multi-tenant, `switch-tenant` + `/refresh` manteniendo el Tenant B, detección de reuso de refresh token, lockout, usuario desactivado en `tenant_user` bloqueado en `/refresh`, aceptación de invitaciones (usuario nuevo y existente).

### Restricciones
- NO implementes aún `PlanGuard` ni RBAC por tenant completo (Etapa 4), aunque prepara los modelos/hooks limpiamente.
- NO almacenes tokens en texto plano en DB ni los loguees en `structlog`.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Security & Auth Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la implementación de la **Etapa 3** sin editar código aún.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md`

### Checklist estricto de Auditoría (Etapa 3)
1. **Bug clásico de `switch-tenant` + `/refresh`**:
   - Verifica en código y tests: si un usuario pertenece a Tenant A y Tenant B, hace `switch-tenant` a Tenant B y luego llama `/refresh`, ¿el nuevo `access_token` sigue teniendo `tenant_id = Tenant B`?
2. **Seguridad de Tokens y Sesiones**:
   - ¿Se guarda solo `SHA-256` (`token_hash`) del `refresh_token` y del token de invitación (nunca en texto plano)?
   - ¿Al detectar reuso de un `refresh_token` ya revocado se invalida toda la cadena/familia de tokens?
   - ¿Al desactivar a un usuario en `tenant_user`, el endpoint `/refresh` falla aunque el `refresh_token` no haya expirado?
3. **Lockout y Enumeración**:
   - ¿El login devuelve un mensaje genérico (`Invalid credentials`) tanto si el email no existe como si el password falla, evitando enumeración de usuarios?
   - ¿El incremento de `failed_login_attempts` y `locked_until` es seguro frente a concurrencia?
4. **Compatibilidad**:
   - ¿Los usuarios existentes del Tenant #1 siguen autenticando sin problemas?
5. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers / Riesgos de seguridad**
- **Resultados exactos de los checks**
```
