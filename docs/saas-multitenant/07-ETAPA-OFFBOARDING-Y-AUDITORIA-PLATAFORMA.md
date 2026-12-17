# Etapa 7: Offboarding, Retención/Exportación de Datos y Auditoría de Plataforma

> **Objetivo**: Cerrar el ciclo de vida completo de un cliente B2B SaaS (onboarding self-service, exportación de datos del tenant, offboarding con retención y purga controlada, y auditoría de acciones de `is_platform_admin`).  
> **Dependencias**: Etapas 1 a 6.

---

## 1. Administración y Auditoría de Plataforma (`is_platform_admin`)

Los superadministradores de la plataforma (`is_platform_admin = True`) pueden operar en soporte o gestión SaaS (`Plan`, `Tenant`, `payment_state`), pero **nunca de forma invisible**:
1. **Endpoints dedicados (`/api/v1/platform/...`)**:
   - CRUD de `Plan` y gestión de `Tenant` (alta de emprendimiento, cambio de plan, actualización de `payment_state`: `ACTIVO | MOROSO | SUSPENDIDO`).
   - Consulta de métricas agregadas por tenant (usuarios activos vs `max_users`, SKUs vs `max_products`, consumo MB vs `storage_limit_mb`, consultas IA del mes).
   - Consulta de `audit_log` filtrable por `tenant_id`.
2. **Auditoría y gobierno de soporte cross-tenant**:
   - Toda petición donde un `platform_admin` opere en contexto de un tenant (`support_tenant_id` o bypass RLS) **debe** exigir motivo explícito (`X-Support-Reason` obligatorio en mutaciones/soporte) y registrar evento inmutable en `audit_log` (`action = PLATFORM_SUPPORT_ACCESS`) con `actor_id`, `tenant_id`, `reason` e IP, usando sesión acotada en tiempo.
   - Bloqueo por defecto de `DELETE` destructivos de negocio por parte de un `platform_admin` (solo lectura/soporte, o endpoints explícitos de offboarding).

---

## 2. Exportación de Datos del Tenant (Portabilidad / Cumplimiento)

- Endpoint `POST /api/v1/tenancy/export` (solo `is_owner` del tenant o `is_platform_admin`):
  - Encola un job asíncrono en `ARQ` (Etapa 6) que genera un paquete JSON/CSV comprimido (`.zip`) con los datos del **tenant actual exclusivamente** (productos, fichas maestras, lotes, rondas, ventas, categorías, tareas).
  - Sube el paquete temporalmente a storage privado (o descarga firmada con expiración corta, ej. 24h) y notifica por email al dueño.
  - Garantiza por RLS que ningún dato de otro tenant pueda incluirse en la exportación.

---

## 3. Offboarding, Retención y Purga Controlada

Cuando un emprendimiento cancela su cuenta:
1. **Fase 1 — Desactivación / Gracia (ej. 30 días)**:
   - `tenant.is_active = False` (o `offboarding_requested_at = now()`, `purge_scheduled_at = now() + 30 days`).
   - Se revocan todos los `refresh_token` asociados a ese `tenant_id` y se invalida su caché en Redis (`TenantGuard` bloquea acceso inmediato).
   - Los datos permanecen intactos durante el periodo de gracia por si el cliente decide reactivar o descargar su exportación.
2. **Fase 2 — Purga Definitiva (solo tras ventana de retención)**:
   - Proceso administrativo/worker explícito (`purge_expired_tenants`) que:
     1. Verifica `purge_scheduled_at <= now()` y ausencia de retención legal.
     2. Elimina objetos físicos en Cloudinary/storage bajo `uyuni/{tenant_id}/...`.
     3. Ejecuta borrado ordenado respetando FKs; para registros de ventas/comprobantes con obligación tributaria vigente, **anonimiza la PII** (reemplazar datos identificables por hash conservando montos/fechas e ID técnico) **preservando la traza mínima de auditoría de plataforma**.
     4. Emite un registro verificable de purga (`purge_summary` en `audit_log` con conteo 0 por tabla tenant-scoped y lista de prefijos borrados en Cloudinary) y nunca se ejecuta automáticamente desde un `DELETE` HTTP inmediato del usuario.

---

## 4. Rollback Runbook (Etapa 7)

- Los endpoints de `/platform/*` son aditivos; la exportación es solo lectura.
- Durante la Fase 1 de offboarding (gracia de 30 días), revertir una cancelación accidental es tan simple como restaurar `tenant.is_active = True` y limpiar `purge_scheduled_at = NULL`.

---

## 5. Criterios de Aceptación

- [ ] Toda acción de `is_platform_admin` sobre un tenant deja rastro inmutable en `audit_log`.
- [ ] Un `is_owner` puede solicitar la exportación de sus datos y el archivo generado contiene 0 registros de otros tenants.
- [ ] Desactivar un tenant revoca sus sesiones activas de inmediato y agenda purga diferida (sin borrado físico irreversible inmediato).
- [ ] Existe test E2E verificando el ciclo completo: crear tenant → operar → exportar → offboarding → reactivación en periodo de gracia.
