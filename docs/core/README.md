# Ecosistema Core (Identidad, Usuarios y Seguridad) — Guía Maestra

Bienvenido a la documentación oficial del dominio **Core** del sistema **Uyuni Backend**. Este dominio actúa como el núcleo de seguridad, gestión de cuentas de usuario, control de acceso basado en roles (RBAC granular), auditoría de sesiones y registro de manifiestos declarativos de navegación.

---

## 🎯 Propósito del Dominio

El dominio `core` resuelve los siguientes desafíos arquitecturales de nivel empresarial:

1. **Gestión Integral de Identidad:** Control de cuentas de usuario (`user`), perfiles, verificación de email y bloqueo reactivo ante ataques de fuerza bruta (`failed_login_attempts`, `locked_until`).
2. **Control de Accesos Basado en Roles (RBAC Granular):** Desacoplamiento entre usuarios y roles a través de `user_role`, con asignación de permisos CRUD y alcance global (`scope_all`) sobre cada módulo vía `role_module`.
3. **Auditoría de Inicios de Sesión (Login History):** Trazabilidad exhaustiva de cada intento de acceso (`user_log_login`) registrando dirección IP, agente de usuario/dispositivo, fecha/hora y estado (éxito o fallo), sin exponer credenciales sensibles.
4. **Catálogos Dinámicos de Sistema:** Exposición de proveedores de datos (`CoreRolesProvider`) para alimentar selectores y combos en el frontend de forma instantánea (`GET /api/catalogs/roles` y `/api/catalogs/bulk`).
5. **Manifiestos Descentralizados:** Sincronización idempotente de grupos, módulos y rutas en el arranque del servidor sin requerir scripts SQL manuales.
6. **Borrado Seguro de Assets (Outbox):** Cola persistente (`pending_asset_deletion`) para eliminar imágenes de Cloudinary sin acoplar la disponibilidad del proveedor externo a la transacción de negocio.
7. **Gestión de Media:** Subida genérica de imágenes a Cloudinary (`POST /api/core/media/upload`) y administración/purga de la cola de borrado (`/api/core/media/pending-deletions*`) para superusuarios.

---

## 📚 Índice de la Documentación

La documentación se encuentra organizada en 5 volúmenes especializados:

| Documento | Audiencia | Contenido Principal |
| :--- | :--- | :--- |
| **[01. Arquitectura y Seguridad](./01_ARCHITECTURE.md)** | Arquitectos, Tech Leads, Backend Devs | Patrón DDD-Lite, flujo de autenticación, ciclo de vida de usuarios, validaciones y sincronización de permisos. |
| **[02. Diccionario de Base de Datos](./02_DATABASE_DICTIONARY.md)** | DBAs, Fullstack Devs, Auditores | Diagrama Entidad-Relación (ERD) en estricto singular y diccionario de identidad, RBAC, auditoría, navegación y cola de borrado de assets. |
| **[03. Guía de Integración Frontend (Usuarios)](./03_FRONTEND_INTEGRATION_GUIDE.md)** | Frontend Devs (Angular, PrimeNG) | Arquitectura de UI con pestañas (`p-tabs`), contratos TypeScript, consumo de endpoints REST de administración (`/api/core/users`). |
| **[04. Guía de Integración Frontend (Mi Perfil)](./04_SELF_SERVICE_PROFILE_GUIDE.md)** | Frontend Devs (Angular, PrimeNG) | Endpoints de autoservicio (`/api/auth/me`), cambio de contraseña (`change-password`), contratos TypeScript y diseño de tarjetas. |
| **[05. Borrado de Assets en Cloudinary](./05_ASSET_DELETION_GUIDE.md)** | Backend Devs, DevOps, Frontend Devs | Patrón Outbox (`pending_asset_deletion`), drenado por request (`BackgroundTasks`), purga administrativa (`/api/core/media/pending-deletions*`), script CLI y comportamiento en UI. |

---

## 🧩 Resumen de Submódulos y Directorios

El dominio Core está ubicado en `app/modules/core/`:

```text
app/modules/core/
├── __init__.py         # Inicialización e importación de proveedores de catálogo
├── constants.py        # Slug RBAC del módulo (USERS = "users")
├── manifest.py         # Manifiesto declarativo (Grupo: Configuración, Módulo: Usuarios)
├── routers.py          # Enrutador agregador unificado (/api/core)
├── catalogs/           # Proveedores de catálogos dinámicos
│   ├── __init__.py     # Registro de "roles" y "core_roles" en global_registry
│   └── providers.py    # CoreRolesProvider (slug, name, icon, description)
├── media/              # Submódulo de gestión de imágenes y cola Cloudinary
│   ├── repository.py   # PendingAssetDeletionRepository (filtros y paginación)
│   ├── routers.py      # POST /upload y /pending-deletions* (superusuario)
│   └── schemas.py      # MediaUploadResponse y schemas de pending_asset_deletion
└── users/              # Submódulo transaccional de usuarios
    ├── __init__.py
    ├── models.py       # (Entidades importadas de app.models.user)
    ├── schemas.py      # UserCreate, UserUpdate, UserRead, UserReadDetailed, UserLogLoginRead
    ├── repository.py   # UserRepository con selectinload para carga optimizada de roles
    ├── service.py      # UserService (validaciones, hashing bcrypt, roles y logs de login)
    └── routers.py      # Endpoints REST (/api/core/users)
```

Servicios de infraestructura Core reutilizados por otros dominios (fuera de `app/modules/core/`):

```text
app/core/storage/asset_deletion.py      # Outbox de borrado de assets en Cloudinary
app/models/pending_asset_deletion.py    # Modelo de la cola (tabla pending_asset_deletion)
scripts/process_asset_deletions.py      # Worker de reintentos para cron/job programado
```

---

## 🧭 Menú Frontend y Jerarquía de Navegación

En el frontend de gestión (Angular), el módulo Core se ubica bajo el grupo **Configuración**:

| Módulo | Ruta | Icono PrimeNG / Lucide | Tipo | Propósito |
| :--- | :--- | :--- | :--- | :--- |
| **Usuarios** | `/users` (o `/configuration/users`) | `pi pi-user` / `LucideUser` | Gestión Administrativa | CRUD de cuentas, asignación de roles y visor de historial de accesos. |

---

## 🛠️ Stack Tecnológico

- **Framework:** FastAPI con Python 3.14.6
- **Modelado / ORM:** SQLModel (SQLAlchemy 2.0 + Pydantic v2)
- **Base de Datos:** PostgreSQL en producción (`DATABASE_URL`), SQLite en memoria para tests
- **Hashing de Contraseñas:** Bcrypt con salting automático
- **Carga Eager:** `selectinload` de SQLAlchemy para resolver relaciones `User -> UserRole -> Role` en una sola consulta
- **Estándar de Nombres:** **Singular Table Naming Convention** (`user`, `role`, `user_role`, `user_log_login`, `role_module`, `module_group`, `module`)

