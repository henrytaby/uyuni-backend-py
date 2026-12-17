# Etapa 3: Autenticación Multi-Tenant, Refresh Rotation e Invitaciones

> **Objetivo**: Evolucionar `app/auth/` para soportar usuarios pertenecientes a múltiples emprendimientos (`tenant_user`), cambio de contexto seguro (`switch-tenant`), rotación de refresh tokens con detección de robo y onboarding por invitación.  
> **Dependencias**: Etapas 1 y 2.

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `003-authentication`**:
  - JWT con claims explícitos: `sub` (user_id), `email`, `tenant_id`, `is_platform_admin`, `mfa_verified`, `jti`.
  - Tabla `refresh_token` con `token_hash` (SHA-256), `is_revoked`, `replaced_by_id`, `expires_at` y detección de reuso que revoca toda la familia de tokens si un refresh token ya usado vuelve a presentarse.
  - Lockout progresivo tras 5 intentos fallidos (`failed_login_attempts`, `locked_until`) — `uyuni-backend-py` ya tiene los campos en `user`, consolidar la lógica limpia.
  - Endpoint `POST /api/auth/switch-tenant` para cambiar de empresa sin volver a ingresar contraseña.
  - Logout de sesión actual y logout global (`revokeAllForUser`).
- **Mejorado respecto a NestJS (bugs/brechas corregidas)**:
  1. **Preservar `tenant_id` al rotar el Refresh Token**: En el prototipo NestJS, `rotateToken()` re-consultaba membresías y elegía `activeMemberships[0]`, haciendo que un usuario en el Tenant B regresara accidentalmente al Tenant A al refrescar el token. En FastAPI, `refresh_token` almacena `tenant_id` (y `user_agent` / `ip_address`) y al rotar verifica que la membresía en **ese mismo `tenant_id`** siga activa.
  2. **Compatibilidad de transición para tu frontend actual**: Permitir login con `email` (estándar SaaS) y aceptar temporalmente `username` si el cliente actual todavía lo envía, devolviendo en la respuesta el listado de `tenants` disponibles y el `active_tenant`.
  3. **Invitaciones y Recuperación de Cuenta**: Flujos completos desde el inicio (invitación por token SHA-256 con expiración, aceptación de usuario nuevo o existente, y reset password con revocación automática de sesiones).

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
- **Nota importante**: No incrustar permisos pesados ni listas de roles largas en el JWT; los permisos se resuelven en servidor (con caché Redis en Etapa 6) para que cualquier cambio de rol surta efecto inmediato sin esperar a que expire el JWT.

### 2.2 Flujo de Login (`POST /api/auth/login`)
1. Buscar usuario por `email` (o `username` en periodo de transición) ignorando mayúsculas/minúsculas.
2. Verificar `is_active == True` y validar lockout (`locked_until`).
3. Verificar password con `bcrypt` (si falla: incrementar `failed_login_attempts` atómicamente y bloquear 15 min al llegar a 5 intentos; registrar en `user_log_login`).
4. Consultar membresías activas (`tenant_user` JOIN `tenant` donde ambos `is_active = True` y `tenant.payment_state != 'SUSPENDIDO'` o informar estado).
5. Determinar `initial_tenant_id`:
   - Si el request incluye `preferred_tenant_slug` y tiene acceso → usar ese.
   - Si no, usar el último tenant o el primero activo (`default`).
   - Si es `is_platform_admin` sin membresías de tenant → emitir token sin `tenant_id` (solo válido para rutas `/platform/*`).
6. Crear registro en `refresh_token` asociado a `(user_id, tenant_id)` y devolver `access_token`, `refresh_token` (o cookie `HttpOnly` según preferencia del frontend), `user` y `tenants[]`.

### 2.3 Cambio de Tenant (`POST /api/auth/switch-tenant`)
- Input: `{ "tenant_id": "..." }` (o `tenant_slug`).
- Valida en DB que exista `tenant_user` con `is_active = True` y `tenant.is_active = True`.
- Emite nuevo `access_token` con el nuevo `tenant_id` y rota el `refresh_token` actualizando su `tenant_id` (así un refresh futuro se mantiene en el tenant seleccionado).

### 2.4 Rotación de Refresh Token (`POST /api/auth/refresh`)
1. Hashear el token recibido (SHA-256) y buscar en `refresh_token`.
2. Si `is_revoked == True`: **alerta de robo/reuso** → recorrer cadena `replaced_by_id` o revocar toda la familia/sesiones del usuario en ese `tenant_id`, registrar evento en `audit_log` y responder `401`.
3. Si expiró (`expires_at < now`): responder `401`.
4. Si tiene `tenant_id`, validar que `tenant_user` sigue activo (`is_active == True`) y `tenant.is_active == True` (Bounded Revocation Window).
5. En transacción atómica: crear nuevo `refresh_token` con el **mismo `tenant_id`**, marcar el anterior `is_revoked = True` y `replaced_by_id = nuevo.id`, emitir nuevo `access_token`.

### 2.5 Invitaciones y Registro de Miembros (`tenant_invitation`)
- `POST /api/tenancy/invitations`: Admin del tenant invita un `email` con un `role_id` / `role_slug` (validando cuota `Plan.max_users` primero). Genera token aleatorio (enviado por email/link) y guarda su `token_hash` con expiración de 48–72h.
- `POST /api/auth/accept-invitation`:
  - Si el `email` **ya tiene cuenta** en `user`: valida contraseña o sesión actual y crea su `tenant_user` + asignación de rol en ese tenant (un solo usuario puede gestionar varias empresas con la misma contraseña).
  - Si el `email` **no tiene cuenta**: solicita nombre y contraseña, crea `user`, crea `tenant_user`, asigna rol y marca invitación como aceptada en una transacción atómica.

### 2.6 Preparación para MFA (TOTP) y SSO (OIDC)
- Dejar en `user`: `mfa_enabled: bool`, `mfa_secret_encrypted: str | None` (para fase posterior con `pyotp`, aprovechando el claim `mfa_verified` del JWT).
- Mantener la lógica de autenticación detrás de un servicio desacoplado (`AuthService` + `TokenService` + `InvitationService`) para enchufar SSO/OIDC por tenant a futuro sin reescribir endpoints.

---

## 3. Criterios de Aceptación de la Etapa 3

- [ ] Un usuario perteneciente a 2 tenants hace login, cambia al Tenant B con `switch-tenant`, ejecuta `/refresh` y **sigue en el Tenant B**.
- [ ] Reusar un `refresh_token` ya rotado revoca la familia completa y devuelve `401`.
- [ ] Al desactivar a un usuario en `tenant_user`, no puede hacer `/refresh` para ese tenant (y `TenantGuard` bloquea su access token).
- [ ] El login actual de tu negocio (`Tenant #1`) sigue funcionando sin romper tu frontend durante la transición.
- [ ] Flujo completo de invitación → aceptación (usuario nuevo y usuario existente) probado end-to-end.
