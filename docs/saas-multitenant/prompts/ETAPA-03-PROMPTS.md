# Prompts — Etapa 3: Autenticación Multi-Tenant, Refresh Rotation e Invitaciones

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 3** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md`.
2. Inspecciona `app/auth/` completo (`routers.py`, `service.py`, `schemas.py`, `utils.py`, `dependencies.py`), `app/models/user.py` y `app/core/config.py`.

### Alcance exacto de esta Etapa 3
1. **Tabla y modelo `refresh_token` (Alembic + import en `alembic/env.py`)**:
   - Columnas: `id`, `user_id`, `tenant_id` (nullable), `token_hash` (SHA-256 indexado), `is_revoked`, `expires_at`, `replaced_by_id` (self-FK), `ip_address`, `user_agent`, `created_at`.
2. **Login Multi-Tenant (`POST /api/auth/login`)**:
   - Autenticar por `email` (manteniendo compatibilidad temporal con `username`).
   - Lockout tras 5 intentos fallidos persistiendo el contador aunque retorne `401`, y bitácora en `user_log_login` (`tenant_id` nullable en fallos).
   - Emitir `access_token` (`sub`, `email`, `tenant_id`, `is_platform_admin`, `mfa_verified`, `jti`) + `refresh_token` ligado a `(user_id, initial_tenant_id)`.
3. **Cambio de contexto (`POST /api/auth/switch-tenant`)**:
   - Validar membresía activa en `tenant_user` y `tenant.is_active == True`, emitir nuevo `access_token` y actualizar/rotar `refresh_token` con el nuevo `tenant_id`.
4. **Rotación Atómica de Refresh Token (`POST /api/auth/refresh`)**:
   - **CRÍTICO**: Preservar el `tenant_id` del `refresh_token` actual.
   - Bloquear la fila (`with_for_update()`) dentro de la transacción para evitar race conditions en llamadas `/refresh` concurrentes.
   - Validar que `tenant_user.is_active` y `tenant.is_active` sigan activos; si `is_revoked == True`, revocar toda la familia, auditar en `audit_log` y responder `401`.
5. **Logout (`POST /api/auth/logout`, `POST /api/auth/logout-all`)**.
6. **Invitaciones Single-Use Atómicas (`POST /api/tenancy/invitations`, `POST /api/auth/accept-invitation`)**:
   - Guardar solo `token_hash` (SHA-256) y consumir la invitación atómicamente (`UPDATE ... WHERE accepted_at IS NULL AND expires_at > now() RETURNING ...` + comparación constant-time si aplica) para usuario nuevo o existente.
7. **Configuración MFA, Rotación JWT sin fricción y Refactor SRP**:
   - Declarar `APP_ENCRYPTION_KEY: str | None = None`, `SECRET_KEY_PREVIOUS: str | None = None` y `TOKEN_EPOCH: int = 1` en `app/core/config.py` (`Settings`) y `.env.example`.
   - En `decode_token` / validación JWT: aceptar firma con `SECRET_KEY` o `SECRET_KEY_PREVIOUS` (para rotación sin downtime) y validar `token_epoch`.
   - Separar `AuthService` (`app/auth/service.py`, 507 líneas) siguiendo SRP en `SessionService` (login/lockout/refresh/logout/switch-tenant), `UserProfileService` (perfil/avatar/password) e `InvitationService`, sin romper contratos HTTP.
   - Actualizar `AuditMiddleware` (`app/core/audit/middleware.py`) para leer `sub` como `user_id` UUID y extraer `tenant_id` del JWT.
8. **Tests completos**: preservación de `tenant_id` en `/refresh`, concurrencia en `/refresh`, detección de reuso, lockout persistente, usuario desactivado bloqueado, invitación single-use, rotación con `SECRET_KEY_PREVIOUS` y rechazo por `TOKEN_EPOCH`.

### Restricciones
- NO implementes aún `PlanGuard` ni CRUD completo de roles custom (Etapa 4).
- NO guardes tokens en texto plano ni los loguees.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Security & Auth Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 3** sin editar código todavía.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/03-ETAPA-AUTH-ENTERPRISE-Y-SESIONES.md`

### Checklist estricto de Auditoría (Etapa 3)
1. **Preservación de Contexto y Race Conditions**:
   - ¿`switch-tenant` → `/refresh` conserva el `tenant_id` del tenant destino?
   - ¿`/refresh` bloquea la fila (`with_for_update()`) evitando que 2 peticiones paralelas giren el mismo token?
2. **Invitaciones y Tokens Single-Use**:
   - ¿Los tokens se almacenan solo como hash SHA-256?
   - ¿`accept-invitation` consume el registro de forma atómica (impidiendo doble aceptación concurrente)?
3. **Lockout y Enumeración**:
   - ¿El login retorna error genérico (`Invalid credentials`) sin filtrar si el email existe?
   - ¿El incremento de intentos fallidos persiste bajo UnitOfWork aunque retorne `401`?
4. **Separación de Llaves**:
   - ¿La futura clave de cifrado de secretos (`APP_ENCRYPTION_KEY`) está separada de la clave JWT?
5. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers / Riesgos**
- **Resultados exactos de checks**
```
