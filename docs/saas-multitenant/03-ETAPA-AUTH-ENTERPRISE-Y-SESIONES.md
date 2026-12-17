# Etapa 3: Autenticación Multi-Tenant, Refresh Rotation e Invitaciones

> **Objetivo**: Evolucionar `app/auth/` para soportar usuarios pertenecientes a múltiples emprendimientos (`tenant_user`), `switch-tenant`, rotación atómica de refresh tokens (sin race conditions) y onboarding single-use por invitación.  
> **Dependencias**: Etapas 1, 1.5 y 2.

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `003-authentication`**:
  - JWT con claims: `sub`, `email`, `tenant_id`, `is_platform_admin`, `mfa_verified`, `jti`.
  - Tabla `refresh_token` con `token_hash` (SHA-256), `is_revoked`, `replaced_by_id`, `expires_at` y revocación de familia por reuso.
  - Lockout progresivo tras 5 intentos fallidos + `switch-tenant` + logout global.
- **Mejorado y endurecido frente a huecos de concurrencia y seguridad**:
  1. **Preservar `tenant_id` al rotar el Refresh Token**: `refresh_token` guarda el `tenant_id` de la sesión; `/refresh` mantiene ese mismo `tenant_id` en lugar de resetear al primer tenant del usuario.
  2. **Fix Concurrencia en `/refresh` (Refresh Rotation Race)**: Adquirir lock de fila (`SELECT ... FOR UPDATE`) sobre el registro de `refresh_token` dentro de la transacción de rotación para que dos requests simultáneos (ej. dos pestañas refrescando al mismo milisegundo) no disparen falsa alarma ni emitan dos tokens válidos.
  3. **Tokens de Invitación y Reset Single-Use Atómicos**: Usar actualización atómica `UPDATE ... WHERE token_hash = :h AND accepted_at IS NULL AND expires_at > now() RETURNING ...` (y comparación `hmac.compare_digest` cuando aplique), garantizando que una invitación nunca pueda aceptarse dos veces en paralelo.
  4. **Cifrado de Secretos MFA y Rotación JWT sin fricción**:
     - Declarar `APP_ENCRYPTION_KEY: str | None = None` en `app/core/config.py` y `.env.example` (clave rotativa Fernet/AES-GCM independiente de `SECRET_KEY` del JWT) para el futuro `mfa_secret_encrypted`.
     - Declarar `SECRET_KEY_PREVIOUS: str | None = None` y `TOKEN_EPOCH: int = 1` en `Settings` para rotar `SECRET_KEY` (`HS256`) sin invalidar tokens activos de golpe (y tener kill-switch global con `token_epoch`).
  5. **Refactor SRP de `AuthService` (`app/auth/service.py`)**:
     - Hoy `AuthService` (507 líneas) mezcla 7 responsabilidades (login/lockout/refresh/logout, perfil/avatar, password, creación de usuarios y menú RBAC). Separar limpiamente en `SessionService`, `UserProfileService` e `InvitationService` manteniendo compatibilidad de routers.
     - Actualizar `AuditMiddleware` (`app/core/audit/middleware.py`) para leer `sub` como `user_id` UUID y extraer `tenant_id` del nuevo JWT.

---

## 2. Contrato de JWT y Flujos Clave

### 2.1 Payload del Access Token (TTL corto: 15 min)
```json
{
  "sub": "uuid-user",
  "email": "dueno@emprendimiento.com",
  "tenant_id": "uuid-tenant-activo",
  "is_platform_admin": false,
  "mfa_verified": false,
  "jti": "uuid-token",
  "exp": 1734380000
}
```

### 2.2 Flujo de Login (`POST /api/auth/login`)
1. Buscar usuario por `email` (o `username` temporal en transición) insensible a mayúsculas.
2. Verificar `is_active == True` y lockout (`locked_until`).
3. Verificar password con `bcrypt`; si falla, incrementar `failed_login_attempts` en transacción dedicada (para que persista pese al `401`) y registrar en `user_log_login` (`tenant_id = NULL`).
4. Consultar membresías activas (`tenant_user` JOIN `tenant`).
5. Emitir `access_token` + `refresh_token` asociado a `(user_id, initial_tenant_id)` y registrar login exitoso en `user_log_login` (`tenant_id = initial_tenant_id`).

### 2.3 Cambio de Tenant (`POST /api/auth/switch-tenant`)
- Valida membresía activa (`tenant_user.is_active == True` y `tenant.is_active == True`).
- Emite nuevo `access_token` con el nuevo `tenant_id` y rota/actualiza el `refresh_token` a ese `tenant_id`.

### 2.4 Rotación Atómica de Refresh Token (`POST /api/auth/refresh`)
1. Hashear token recibido (SHA-256).
2. En transacción, ejecutar `SELECT ... FROM refresh_token WHERE token_hash = :h FOR UPDATE` (en SQLite en tests, transacción estándar).
3. Si `is_revoked == True`: **robo/reuso detectado** → revocar familia completa, auditar en `audit_log`, devolver `401`.
4. Si expiró (`expires_at < now`) → `401`.
5. Si `tenant_id` no es nulo, validar que `tenant_user.is_active == True` y `tenant.is_active == True`.
6. Crear nuevo `refresh_token` con el **mismo `tenant_id`**, marcar el actual `is_revoked = True` y `replaced_by_id = nuevo.id`.

### 2.5 Invitaciones Single-Use (`tenant_invitation`)
- `POST /api/tenancy/invitations`: valida cuota `Plan.max_users` (Etapa 4), genera token aleatorio, guarda `token_hash` (SHA-256) y `expires_at`.
- `POST /api/auth/accept-invitation`:
  - Consume atómicamente la invitación (`UPDATE ... WHERE token_hash = :h AND accepted_at IS NULL AND expires_at > now()`), garantizando uso único.
  - Crea `user` (si no existe) + `tenant_user` + asignación de rol en la misma transacción.

---

## 3. Rollback Runbook (Etapa 3)

1. La tabla nueva `refresh_token` convive sin destruir `user_revoked_token` hasta estabilizar clientes.
2. Si un despliegue falla en login/refresh: revertir código manteniendo compatibilidad temporal con el flujo anterior y, si hubo tokens comprometidos, invalidar `refresh_token` (`UPDATE refresh_token SET is_revoked = true`).

---

## 4. Criterios de Aceptación

- [ ] `switch-tenant` a Tenant B seguido de `/refresh` mantiene `tenant_id = Tenant B`.
- [ ] Dos llamadas concurrentes a `/refresh` con el mismo token no generan dos tokens válidos ni condiciones de carrera.
- [ ] Reusar un token ya rotado revoca la familia completa y devuelve `401`.
- [ ] Aceptar una invitación dos veces en paralelo solo tiene éxito una vez (atómico single-use).
- [ ] Usuarios existentes del Tenant #1 siguen autenticando sin fricción.
