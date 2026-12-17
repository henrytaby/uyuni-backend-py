# Etapa 2: Aislamiento Multi-Tenant Automático (SQLAlchemy + PostgreSQL RLS)

> **Objetivo**: Garantizar por arquitectura (no por disciplina manual del programador) que ninguna consulta o escritura pueda filtrar o modificar datos de otro tenant.  
> **Dependencias**: Etapa 1 (`tenant_id` presente en los modelos y tablas).  
> **Principio clave**: *Defense in Depth* — Capa 1 en Python/ORM (`ContextVar` + SQLAlchemy hooks) + Capa 2 en PostgreSQL (`FORCE ROW LEVEL SECURITY`).

---

## 1. Qué Tomamos de `uyuni-backend-nestjs-saas` y Qué Mejoramos

- **Tomado de `002-multi-tenancy-core` (`tenant-scoped.extension.ts`, `tenant-context-source.ts`, `tenant.guard.ts`)**:
  - **Context Provenance estricto**: `tenant_id` SOLO se extrae del JWT ya validado criptográficamente (nunca de headers `X-Tenant-Id`, query params ni body — previene CWE-290).
  - **Fail-Closed en ORM**: Si un modelo tiene columna `tenant_id` y no está registrado en `TENANT_SCOPED_MODELS` ni en `NULLABLE_TENANT_MODELS`, lanzar error en el arranque o en ejecución. Si no hay `tenant_id` en el contexto y el usuario no es `is_platform_admin`, rechazar la operación (`UnauthorizedException`).
  - **Anti-leakage Gate en CI**: Tests automatizados contra **PostgreSQL real** (`TEST_DATABASE_URL` + GitHub Actions) demostrando que Tenant A nunca lee, actualiza ni borra registros de Tenant B.
- **Mejorado respecto a NestJS**:
  - En SQLAlchemy 2.0, `with_loader_criteria` aplica el filtro `tenant_id` incluso en relaciones cargadas con `selectinload`/`joinedload`, donde Prisma a veces exige trabajo extra.
  - No necesitamos envolver cada `SELECT` simple en una transacción manual extra solo para `SET LOCAL` si gestionamos la transacción por request (`get_session` hace `BEGIN` + `SET LOCAL` una sola vez por request HTTP, reduciendo round-trips a DB).
  - Agregamos un **test automático de cobertura RLS** en PostgreSQL que falla si alguien crea una tabla nueva con `tenant_id` y olvida crear su `CREATE POLICY`.

---

## 2. Diseño Técnico por Capas

### 2.1 Contexto por Request (`app/core/tenancy/context.py`)
Extender el patrón que ya usas en `app/core/audit/context.py` usando `contextvars.ContextVar`:

- `tenant_id_cv: ContextVar[uuid.UUID | None]`
- `user_id_cv: ContextVar[uuid.UUID | None]`
- `is_platform_admin_cv: ContextVar[bool]`
- `scope_all_cv: ContextVar[bool]` (inyectado por RBAC en Etapa 4)
- `bypass_tenant_cv: ContextVar[bool]` (exclusivo para tareas de sistema/seeds/login pre-tenant)

**Regla de limpieza**: El middleware o dependency de sesión **siempre** resetea los `ContextVar` con `token` en un bloque `try ... finally` para evitar contaminación entre requests reutilizados en workers async.

### 2.2 Capa 1 — SQLAlchemy Hooks (`app/core/tenancy/orm_hooks.py`)
1. **Verificación en arranque (Fail-Closed Registry Check)**:
   - Al iniciar la app, inspeccionar `SQLModel.metadata.tables`.
   - Toda tabla que tenga columna `tenant_id` **debe** estar clasificada en `TENANT_SCOPED_MODELS` o `NULLABLE_TENANT_MODELS`; si falta alguna, abortar el startup (`RuntimeError`).
2. **Lecturas (`do_orm_execute`)**:
   - Interceptar `execute_state.is_select` (cuando no sea `bypass_tenant` ni `is_platform_admin`).
   - Verificar que `tenant_id_cv.get()` exista; si falta y la query toca un modelo tenant-scoped → lanzar `UnauthorizedException`.
   - Aplicar `with_loader_criteria(model, lambda cls: cls.tenant_id == tenant_id, include_aliases=True)` a todos los modelos tenant-scoped involucrados.
   - Si el modelo soporta `scope_all == False` (RBAC `OWN`) y `created_by_id` existe, aplicar también `cls.created_by_id == user_id` en el repositorio/criterio.
3. **Escrituras (`before_flush`)**:
   - Para objetos en `session.new`: si el modelo es tenant-scoped, exigir `tenant_id` en contexto y asignarlo automáticamente (si el objeto traía otro `tenant_id` diferente al del contexto, **lanzar `ForbiddenException`** — anti-tampering).
   - Para objetos en `session.dirty` / `session.deleted`: validar que `obj.tenant_id == current_tenant_id` (a menos que sea `is_platform_admin`).

### 2.3 Capa 2 — PostgreSQL Row-Level Security (RLS)
1. **En `app/core/db.py` (`get_session` / `get_tenant_session`)**:
   - Al iniciar la transacción en PostgreSQL (`not sqlite`):
     ```sql
     SELECT set_config('app.tenant_id', :tenant_id, true);
     SELECT set_config('app.is_platform_admin', :is_admin, true);
     ```
   - El tercer parámetro `true` equivale a `SET LOCAL`: el valor muere automáticamente al hacer `COMMIT` o `ROLLBACK`, 100% seguro con PgBouncer / connection pools.
2. **Política estándar en migraciones Alembic para cada tabla tenant-scoped**:
   ```sql
   ALTER TABLE "<tabla>" ENABLE ROW LEVEL SECURITY;
   ALTER TABLE "<tabla>" FORCE ROW LEVEL SECURITY;

   CREATE POLICY tenant_isolation_policy ON "<tabla>"
     USING (
       current_setting('app.is_platform_admin', true) = 'true'
       OR tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
     )
     WITH CHECK (
       current_setting('app.is_platform_admin', true) = 'true'
       OR tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
     );
   ```
   - ⚠️ **Nota operativa clave**: En producción, el usuario de PostgreSQL que usa FastAPI **NO** debe ser `SUPERUSER` ni tener `BYPASSRLS`, porque `SUPERUSER` ignora incluso `FORCE ROW LEVEL SECURITY`. Crear un rol de aplicación específico (ej. `uyuni_app_user`) sin `BYPASSRLS`.

### 2.4 Integración con `BaseRepository[T]` (`app/core/repository.py`)
- En `BaseRepository`:
  - `get_all`, `count`, `get_by_id`, `update`, `delete` confían en el hook automático (nunca confían en que el dev recuerde filtrar `tenant_id`), y además `BaseRepository` aplica la política de `scope_all` (`ANY` vs `OWN`) leyendo `scope_all_cv` cuando el modelo tiene `created_by_id`.
  - Mantener `BaseFilterParams` + `FilterSpec` intactos (`AGENTS.md` #3), bloqueando explícitamente que el cliente pase `tenant_id` como filtro en `filter_fields`.

### 2.5 `TenantGuard` como Dependency de FastAPI (`app/core/tenancy/guards.py`)
- Igual que en NestJS (`TenantGuard`), validar en cada endpoint protegido que el usuario autenticado tenga una membresía **activa** (`tenant_user.is_active == True` y `tenant.is_active == True`) para el `tenant_id` del JWT.
- Esto cierra la ventana en la que un empleado despedido sigue usando un access token válido hasta que expire.
- Se respalda con caché TTL corto (local en Etapa 2, migrado a **Redis** con invalidación por evento en Etapa 6).

---

## 3. Estrategia Dual de Testing (SQLite rápido + PostgreSQL real sin Docker)

Hoy `uyuni-backend-py` corre `pytest` en SQLite in-memory. SQLite **no soporta RLS ni `set_config`**. Para evitar el consumo de RAM de Docker en desarrollo y VPS (4 GB RAM):

1. **Unit / Fast Integration (`tests/unit/`, `tests/api/`)**: Siguen corriendo en SQLite in-memory probando Capa 1 (ORM hooks + `ContextVar` + lógica de negocio) en segundos.
2. **Security & RLS Suite (`tests/security_pg/`)**: Se conecta a un PostgreSQL 16 real mediante `TEST_DATABASE_URL` (sin Testcontainers/Docker):
   - **En tu máquina local**: base dedicada `uyuni_test` en tu PostgreSQL local (o un *branch* gratuito de Neon) usando un rol de aplicación **sin `SUPERUSER` ni `BYPASSRLS`** (ej. `uyuni_app_test`) y rollback por transacción al final de cada test.
   - **En CI (GitHub Actions gratuito)**: workflow con `services: postgres:16` ejecutando `alembic upgrade head` y la suite completa en cada `push`/`PR`.
   - **Cobertura de la suite**:
     - **Anti-leakage**: Usuario de Tenant A intenta `GET`, `PATCH`, `DELETE`, búsqueda global (`BaseRepository`) y relaciones anidadas sobre IDs reales de Tenant B → debe recibir `404` / `[]`.
     - **Bypass test (Capa 2)**: Ejecutar SQL directo en la sesión de Postgres con `app.tenant_id = Tenant A` intentando leer filas de Tenant B → PostgreSQL devuelve 0 filas.
     - **RLS Coverage Gate**: Query contra `information_schema.columns` + `pg_class` + `pg_policies` verificando que **100% de las tablas con `tenant_id`** tienen `relrowsecurity = true`, `relforcerowsecurity = true` y al menos 1 policy activa.

---

## 4. Criterios de Aceptación de la Etapa 2

- [ ] Si una consulta a un modelo tenant-scoped se ejecuta sin `TenantContext`, falla cerrada (`UnauthorizedException`), jamás devuelve registros de otros tenants.
- [ ] Si un usuario intenta enviar `tenant_id` en un body JSON o query param apuntando a otro tenant, es ignorado o rechazado (`ForbiddenException`).
- [ ] El test de cobertura RLS en PostgreSQL pasa al 100% sobre todas las tablas creadas en Etapa 1.
- [ ] El usuario de app en PostgreSQL en desarrollo/staging/producción corre sin `SUPERUSER` ni `BYPASSRLS`.
