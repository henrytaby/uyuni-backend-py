# Prompts — Etapa 7: Offboarding, Exportación y Auditoría de Plataforma

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 7** del plan de evolución a SaaS Multi-Tenant.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/07-ETAPA-OFFBOARDING-Y-AUDITORIA-PLATAFORMA.md`.
2. Inspecciona los módulos actuales de `tenancy`, `audit`, `core/storage` y el worker de colas (Etapa 6).

### Alcance exacto de esta Etapa 7
1. **Administración y Auditoría de Plataforma (`/api/v1/platform/...`)**:
   - Endpoints protegidos por `require_platform_admin`: gestión de `Plan`, `Tenant` (`payment_state`, cambio de plan), métricas de uso vs cuotas por tenant y consulta de `audit_log`.
   - Interceptor/dependency de auditoría obligatoria: cualquier acceso de soporte cross-tenant de `is_platform_admin` exige `X-Support-Reason` en mutaciones y registra registro inmutable en `audit_log`.
2. **Exportación de Datos del Tenant (`POST /api/v1/tenancy/export`)**:
   - Solo permitido para `is_owner` o `is_platform_admin`.
   - Ejecuta job en worker (`ARQ`) bajo `TenantContext` estricto generando un ZIP (JSON/CSV) con las entidades del tenant actual (nunca incluyendo secretos ni datos de otros tenants).
3. **Offboarding con Ventana de Retención (`30 días`) y Anonimización Fiscal**:
   - Agregar campos `offboarding_requested_at` y `purge_scheduled_at` en `tenant` (migración Alembic).
   - Al solicitar baja: marcar `is_active = False`, programar `purge_scheduled_at`, revocar todos los `refresh_token` de ese `tenant_id` e invalidar caché en Redis.
   - Implementar tarea/comando administrativo `purge_expired_tenants` (con `--dry-run` por defecto) que borra archivos en Cloudinary (`uyuni/{tenant_id}/`), anonimiza PII en comprobantes fiscales si aplica retención tributaria, purga el resto y emite `purge_summary` verificable en `audit_log`.
4. **Tests**:
   - Auditoría automática de acciones de `is_platform_admin`.
   - Exportación de datos verificando aislamiento 100% (cero registros de otro tenant).
   - Ciclo de offboarding → revocación inmediata de sesiones → reactivación en periodo de gracia → purga simulada (`dry-run` y real en test).

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Principal Security & Compliance Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la **Etapa 7** sin editar código todavía.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/07-ETAPA-OFFBOARDING-Y-AUDITORIA-PLATAFORMA.md`

### Checklist estricto de Auditoría (Etapa 7)
1. **Gobierno de `is_platform_admin`**:
   - ¿Todas las acciones de soporte dejan registro inmutable en `audit_log`?
   - ¿Un usuario normal o `is_owner` de un tenant tiene bloqueado el acceso a `/api/v1/platform/*` (`403`)?
2. **Exportación Segura**:
   - ¿La exportación excluye `password_hash`, `token_hash` y secretos, y garantiza aislamiento por `tenant_id`?
3. **Offboarding Seguro**:
   - ¿Desactivar un tenant revoca inmediatamente sus `refresh_token` e invalida caché en Redis?
   - ¿Existe protección contra borrado físico accidental inmediato (ventana de gracia + `--dry-run`)?
4. **Verificación**:
   - Ejecuta `venv/bin/pytest`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers / Hallazgos**
- **Resultados exactos de checks**
```
