# 05. Borrado de Assets en Cloudinary — Guía de Arquitectura, Operación e Integración

Esta guía explica cómo funciona el borrado de imágenes almacenadas en **Cloudinary** cuando se eliminan registros de la base de datos (fichas maestras, imágenes de galería, productos físicos, etc.).

Está dirigida a:

- **Backend developers** que agregan o modifican flujos de eliminación.
- **DevOps / operaciones** que operan la purga en Render (incluyendo `plan: free`) o mediante cron.
- **Frontend developers** que implementan la UI de catálogo/galería y el panel administrativo de limpieza.

---

## 🎯 1. Resumen ejecutivo

El sistema **no acopla el borrado físico en Cloudinary al éxito de la transacción SQL**. En su lugar combina el patrón **Outbox** con drenado asíncrono por request (`BackgroundTasks`) y purga administrativa:

1. Dentro de la misma transacción que elimina el registro en la base de datos, se **encola** el `public_id` del asset en la tabla `pending_asset_deletion`.
2. Si la transacción SQL confirma, el asset ya no se referencia desde la API.
3. Inmediatamente después de responder HTTP `200`, FastAPI `BackgroundTasks` ejecuta `process_pending()` **filtrado únicamente por los `public_ids` de ese request**.
4. Si Cloudinary falla o cae la red en ese instante, la fila permanece en `pending_asset_deletion` (`attempts += 1`) para que el superusuario la revise o purgue desde los endpoints `/api/core/media/pending-deletions*` (o mediante el script `scripts/process_asset_deletions.py`).

**Ventajas:**
- Un fallo temporal de Cloudinary no revierte la eliminación en base de datos ni devuelve error al usuario.
- Funciona en **Render `plan: free`** sin requerir un Cron Job pago.
- Cada request procesa únicamente sus propios `public_ids`, evitando choques entre usuarios concurrentes.

---

## 🧩 2. Componentes

| Componente | Ruta | Responsabilidad |
| :--- | :--- | :--- |
| Modelo de cola | `app/models/pending_asset_deletion.py` | Representa una solicitud persistente de borrado de un `public_id`. |
| Servicio Outbox y runner | `app/core/storage/asset_deletion.py` | `enqueue()`, `process_pending()`, `retry_row()`, `discard_row()`, `summary()` y `schedule_enqueued_asset_deletions()`. |
| Servicio de Cloudinary | `app/core/storage/cloudinary_service.py` | `delete_image(public_id)` ejecuta el borrado real contra Cloudinary. |
| API Admin de Media | `app/modules/core/media/routers.py`, `repository.py`, `schemas.py` | Endpoints exclusivos para superusuarios (`/api/core/media/pending-deletions*`) para listar, purgar, reintentar y descartar. |
| Routers de Commerce | `app/modules/commerce/products/routers.py`, `app/modules/commerce/product_masters/routers.py` | Disparan `schedule_enqueued_asset_deletions()` vía `BackgroundTasks` al completar eliminaciones. |
| Flujos que encolan | `app/modules/commerce/product_masters/service.py`, `app/modules/commerce/products/service.py` | Encolan los `public_id` al eliminar fichas, imágenes o productos (y en rollback de subidas). |
| Script CLI | `scripts/process_asset_deletions.py` | Drena hasta 500 filas pendientes desde consola o cron externo. |
| Migración | `alembic/versions/6ed0e09971b2_add_pending_asset_deletion_outbox.py` | Crea la tabla `pending_asset_deletion` y su índice. |

---

## 🗄️ 3. Modelo de datos

Tabla: **`pending_asset_deletion`** (nombre singular, estándar del proyecto).

| Columna | Tipo | Nulo | Descripción |
| :--- | :--- | :---: | :--- |
| `id` | `UUID` | No | PK UUIDv7. |
| `public_id` | `VARCHAR(255)` | No | Identificador del recurso en Cloudinary. Indexado. |
| `reason` | `VARCHAR(100)` | No | Origen de la solicitud. Default: `asset_deleted`. |
| `attempts` | `INTEGER` | No | Cantidad de intentos fallidos de borrado. Default: `0`. |
| `last_error` | `VARCHAR(500)` | Sí | Último error registrado por el procesador. |
| `created_at` | `TIMESTAMP` | Sí | Auditoría de creación (define prioridad FIFO dentro del mismo `attempts`). |
| `updated_at` | `TIMESTAMP` | Sí | Auditoría de última modificación. |
| `created_by_id` | `UUID` | Sí | FK a `user.id` (auditoría CDC). |
| `updated_by_id` | `UUID` | Sí | FK a `user.id` (auditoría CDC). |

> La tabla no tiene una restricción `UNIQUE` sobre `public_id`. `enqueue()` deduplica contra las filas ya existentes, aunque dos transacciones concurrentes podrían insertar el mismo ID. Como `delete_image()` es idempotente (`"ok"` y `"not found"` se tratan como éxito), no genera inconsistencias.

---

## 🔄 4. Flujo completo

```mermaid
sequenceDiagram
    autonumber
    participant UI as Frontend
    participant API as FastAPI (Router + Service)
    participant DB as PostgreSQL
    participant Q as pending_asset_deletion
    participant BG as BackgroundTasks
    participant CLD as Cloudinary

    UI->>API: DELETE producto / ficha / imagen(es)
    API->>API: reset_enqueued_tracking(session)
    API->>DB: BEGIN
    API->>DB: DELETE registro(s)
    API->>Q: enqueue(public_ids) + tracking en session.info
    API->>DB: COMMIT
    API->>BG: schedule_enqueued_asset_deletions(public_ids)
    API-->>UI: 200 OK (respuesta inmediata)

    Note over BG,CLD: Ejecución asíncrona en sesión independiente (solo sus public_ids)
    loop 1 fila por transacción (FOR UPDATE SKIP LOCKED LIMIT 1)
        BG->>Q: SELECT ... WHERE public_id IN (...) AND attempts < 5 LIMIT 1
        BG->>CLD: delete_image(public_id)
        alt Cloudinary confirma ("ok" o "not found")
            BG->>Q: DELETE fila + COMMIT
        else Fallo de red o rechazo
            BG->>Q: attempts += 1, last_error = "..." + COMMIT
        end
    end
```

### Ciclo de vida de una fila

```mermaid
stateDiagram-v2
    [*] --> Pendiente: enqueue() [attempts = 0]
    Pendiente --> Eliminada: delete_image() == True
    Pendiente --> Pendiente: delete_image() == False [attempts < 5]
    Pendiente --> Abandonada: attempts >= MAX_ATTEMPTS (5)
    Abandonada --> Eliminada: Admin retry / purge (include_abandoned=true)
    Pendiente --> Eliminada: Admin discard_row()
    Abandonada --> Eliminada: Admin discard_row()
    Eliminada --> [*]
```

- **`MAX_ATTEMPTS = 5`:** tras 5 fallos, la fila pasa a estado **abandonada** (`attempts >= 5`) y deja de bloquear las corridas automáticas o del script.
- **Orden de procesamiento:** `attempts ASC, created_at ASC` (drena primero las recuperables más antiguas).
- **Caso especial en `add_images()`:** si las imágenes ya se subieron a Cloudinary pero falla la persistencia en BD, `_discard_uploaded_assets()` hace `enqueue(..., reason="product_master_image_orphan")` y `commit()`. Como el request lanza una excepción HTTP, `BackgroundTasks` no se ejecuta en ese fallo y esas filas quedan en cola para purga administrativa o script.

---

## ⚙️ 5. Configuración y Operación

### 5.1 Variables de entorno

En `.env` o en el panel del proveedor:

```bash
CLOUDINARY_CLOUD_NAME=tu_cloud_name
CLOUDINARY_API_KEY=tu_api_key
CLOUDINARY_API_SECRET=tu_api_secret
```

- Si falta **cualquiera** de las tres, `CloudinaryService.is_configured()` devuelve `False`.
- Con Cloudinary sin configurar:
  - Las subidas fallan con `400` (servicio no configurado).
  - Los borrados devuelven `False` y las filas se acumulan en `pending_asset_deletion`.

### 5.2 Migración de base de datos

```bash
venv/bin/alembic upgrade head
```

### 5.3 Ejecución automática, concurrencia y purga de rezagados

#### A. Drenado inmediato por request (Render `plan: free` compatible)
Todos los endpoints de eliminación de `products` y `product_masters` (ítem completo, foto individual de galería y `bulk-delete`) registran `BackgroundTasks`:

- Cada request consume únicamente los `public_ids` que él mismo encoló en `session.info`.
- `process_pending_asset_deletions(public_ids=...)` abre una sesión independiente sobre `app.core.db.engine` y procesa solo esos `public_ids`.
- Si falla la conexión con Cloudinary, la fila permanece en `pending_asset_deletion` sin afectar la respuesta al usuario ni interferir con otros requests.

#### B. Concurrencia entre workers y usuarios
1. **Aislamiento por `public_ids`:** si el Usuario A elimina un producto con 4 fotos y el Usuario B elimina otro con 5 fotos al mismo tiempo, cada `BackgroundTasks` consulta únicamente sus propios `public_ids`.
2. **Bloqueo fila a fila en PostgreSQL:** `process_pending()` toma **1 fila por transacción** (`SELECT ... LIMIT 1 FOR UPDATE SKIP LOCKED`), mantiene el bloqueo mientras consulta a Cloudinary y hace `commit()` inmediato de esa fila antes de pedir la siguiente. Esto evita que un `commit()` temprano libere locks de otras filas del lote frente a otro worker concurrente. (En SQLite de desarrollo/test el lock es no-op).
3. **Idempotencia:** `cloudinary_service.delete_image()` trata tanto `"ok"` como `"not found"` como éxito.

#### C. Purga administrativa vía API (para rezagados)
Para reintentar los registros que quedaron en `pending_asset_deletion` por fallos de red/Cloudinary (sin pagar Cron Jobs en Render), existe una suite de endpoints en `/api/core/media/pending-deletions*` protegida por `require_superuser` (`401` sin sesión, `403` si el usuario no es superusuario):

- `GET /api/core/media/pending-deletions`: listado paginado (`offset`, `limit`, `sort_by`, `sort_order`), búsqueda (`search` en `public_id`, `reason`, `last_error`), filtros (`reason`, `abandoned=true|false`) y métricas (`pending_count`, `abandoned_count`).
- `POST /api/core/media/pending-deletions/process`: purga toda la cola pendiente (`limit`, `include_abandoned=true|false`). Retorna `processed_deleted`, `remaining_total`, `remaining_pending` y `remaining_abandoned`.
- `POST /api/core/media/pending-deletions/{id}/retry`: reintenta inmediatamente una fila específica (incluidas filas abandonadas).
- `DELETE /api/core/media/pending-deletions/{id}`: descarta manualmente una fila sin llamar a Cloudinary (p. ej. si ya se borró desde la consola web de Cloudinary).

#### D. Script CLI (respaldo manual, cron tradicional o Render Cron Job)
El script inicial sigue disponible para ejecución manual o programada (procesa hasta **500** filas recuperables con `attempts < 5` y registra `pending_asset_deletions_processed`):

```bash
venv/bin/python -m scripts.process_asset_deletions
```

Ejemplo de cron tradicional cada 10 minutos (servidores con shell persistente):

```cron
*/10 * * * * cd /opt/uyuni/uyuni-backend-py && venv/bin/python -m scripts.process_asset_deletions >> logs/asset_deletions.log 2>&1
```

> **Nota sobre Render:** En Render `plan: free` no hay `crontab` ni servicios `type: cron` gratuitos. Con el esquema `BackgroundTasks` + purga administrativa por API no necesitas cron; si más adelante migras a un plan pago con servicio `type: cron`, el `dockerCommand` recomendado es `python -m scripts.process_asset_deletions`.

---

## 👨‍💻 6. Uso para desarrolladores

### 6.1 Encolar desde un servicio y agendar en el router

`enqueue()` **no hace commit**. Debe llamarse dentro de la misma transacción que elimina el registro de negocio, y el router agenda el `BackgroundTasks` después del retorno exitoso del servicio:

```python
# En el servicio (dentro de atomic):
public_ids = [img.public_id for img in imagenes if img.public_id]

with atomic(
    self.session,
    "No se pudo eliminar el registro por un conflicto de datos.",
):
    deleted = self.repository.delete(id, commit=False)
    if deleted:
        AssetDeletionService(self.session).enqueue(
            public_ids,
            reason="product_master_deleted",
        )
```

```python
# En el router:
AssetDeletionService.reset_enqueued_tracking(session)
service = ProductMasterService(session)
success = service.delete(id)
if not success:
    raise NotFoundException("Ficha maestra no encontrada")
schedule_enqueued_asset_deletions(background_tasks, session)
return {"message": "Ficha maestra eliminada exitosamente"}
```

Reglas:

1. **Encolar dentro de la transacción de borrado.** Si la transacción hace rollback, la fila también desaparece y `schedule_enqueued_asset_deletions` no llega a ejecutarse.
2. **Aislar el tracking en el router** con `reset_enqueued_tracking(session)` antes y `schedule_enqueued_asset_deletions(background_tasks, session)` después de confirmar el servicio.
3. **Nunca invocar `process_pending()` dentro de un `atomic()`** porque realiza `commit()` por cada fila.
4. **Encolar `public_id`, no URLs.** El `public_id` es el identificador estable de Cloudinary.

### 6.2 Métodos de `AssetDeletionService`

- `enqueue(public_ids, reason="asset_deleted") -> int`: ignora vacíos, deduplica, omite existentes en cola y registra los IDs en `session.info` para el request actual. No confirma la transacción.
- `process_pending(limit=100, *, include_abandoned=False, public_ids=None) -> int`: procesa 1 fila por transacción con `FOR UPDATE SKIP LOCKED` en PostgreSQL; omite `attempts >= MAX_ATTEMPTS` salvo `include_abandoned=True`; si `public_ids` se pasa, filtra solo esos assets.
- `retry_row(row_id) -> tuple[bool, PendingAssetDeletion | None]`: reintenta una fila específica (aun si superó `MAX_ATTEMPTS`).
- `discard_row(row_id) -> None`: elimina el registro de la cola sin llamar a Cloudinary.
- `summary() -> dict[str, int]`: devuelve `{"total": ..., "pending": ..., "abandoned": ...}`.

### 6.3 Reasons utilizados actualmente

| Reason | Origen |
| :--- | :--- |
| `product_master_deleted` | Eliminación completa de una ficha maestra y todas sus imágenes. |
| `product_master_image_deleted` | Eliminación individual o masiva de imágenes de una ficha (también usada al borrar fotos individuales de un producto físico). |
| `product_master_image_orphan` | Rollback tras una subida parcial: se limpian assets ya subidos a Cloudinary. |
| `product_deleted` | Eliminación de un producto físico y sus imágenes reales. |
| `product_image_deleted` | Eliminación masiva de imágenes de un producto físico. |

---

## 🩺 7. Operación y monitoreo

### 7.1 Diagnóstico rápido (API Admin o SQL)

Desde API (superusuario):
- `GET /api/core/media/pending-deletions` para ver totales (`pending_count`, `abandoned_count`) y últimos errores.
- `GET /api/core/media/pending-deletions?abandoned=true` para inspeccionar filas que superaron los 5 intentos.

Desde SQL:

```sql
-- Total pendiente vs. abandonado
SELECT
    count(*) FILTER (WHERE attempts < 5) AS pendientes,
    count(*) FILTER (WHERE attempts >= 5) AS abandonadas
FROM pending_asset_deletion;

-- Filas más antiguas
SELECT id, public_id, reason, attempts, last_error, created_at
FROM pending_asset_deletion
ORDER BY created_at ASC
LIMIT 50;
```

### 7.2 Troubleshooting

| Síntoma | Causa probable | Acción |
| :--- | :--- | :--- |
| `attempts` sube y `last_error = "Cloudinary no confirmó la eliminación"` | Credenciales inválidas, corte de red o Cloudinary sin configurar. | Verificar `CLOUDINARY_*`, conectividad y logs `cloudinary_delete_failed`; luego purgar con `POST /api/core/media/pending-deletions/process`. |
| Quedan filas con `attempts >= 5` (`is_abandoned=true`) | Superaron `MAX_ATTEMPTS` por fallos repetidos. | Revisar `last_error` y ejecutar `POST /api/core/media/pending-deletions/{id}/retry` o `process?include_abandoned=true`. |
| El borrado devuelve `200` pero la imagen sigue visible | El background task falló y quedó pendiente, o hay caché de CDN/navegador. | Consultar `GET /api/core/media/pending-deletions`; invalidar caché si aplica. |
| Se quiere conservar el asset o ya se borró en Cloudinary | Registro obsoleto o prueba. | Descartar con `DELETE /api/core/media/pending-deletions/{id}`. |

---

## 🖥️ 8. Comportamiento para Frontend

### 8.1 Flujos normales de usuario (Productos / Fichas / Galería)
Cuando un usuario elimina un ítem o imágenes de la **Galería Multimedia**:
1. El backend elimina el registro en BD, responde `200 OK` de inmediato y limpia Cloudinary en segundo plano.
2. El frontend **no debe mostrar errores de Cloudinary** si el `DELETE` o `bulk-delete` respondió `2xx`.
3. Actualizar el estado local inmediatamente removiendo el ítem o imagen borrada.

### 8.2 Panel Administrativo de Purga (solo superusuarios)
Los endpoints bajo `/api/core/media/pending-deletions*` permiten construir una vista administrativa para superusuarios:
- Mostrar contador de `pending_count` y `abandoned_count`.
- Listar filas filtrando por `abandoned` o buscando por `public_id` / `last_error`.
- Botón **"Purgar pendientes"** → `POST /api/core/media/pending-deletions/process` (con opción de incluir abandonadas `include_abandoned=true`).
- Acciones por fila: **Reintentar** (`POST .../retry`) y **Descartar** (`DELETE .../{id}`).

---

## 🧪 9. Pruebas

```bash
venv/bin/pytest tests/test_media.py tests/test_commerce.py -q --tb=short --disable-warnings
```

Cobertura relevante:
- **`tests/test_media.py`:**
  - `test_pending_asset_deletions_requires_superuser`: valida `401`/`403` si no es superusuario.
  - `test_pending_asset_deletions_admin_flow`: listado, filtros (`abandoned`, `search`), descarte manual, purga general, reintento de fila abandonada y `404`.
  - `test_gallery_image_deletes_trigger_background_cloudinary_cleanup`: verifica limpieza automática en background al borrar imágenes individuales o en lote en `products` y `product-masters`.
  - `test_user_deletion_only_processes_own_public_ids_leaving_others_for_admin_purge`: verifica que cada request solo procesa sus propios `public_ids` y deja los rezagados para la purga administrativa.
- **`tests/test_commerce.py`:**
  - `test_asset_deletion_outbox_retries_and_clears_on_success` y `test_asset_deletion_outbox_abandons_after_max_attempts`: reintentos, límite `MAX_ATTEMPTS` y descarte en éxito.
  - `test_product_master_delete_protection_and_cloudinary_cleanup` y `test_product_delete_protection_and_cloudinary_cleanup`: borrado completo de ficha y producto con limpieza de assets.
  - `test_add_images_persists_orphan_cleanup_when_db_fails`: persistencia en outbox ante fallo de BD durante subida.

---

## ⚠️ 10. Buenas prácticas

- **No invocar `process_pending()` dentro de `atomic()`:** confirma por fila, por lo que debe correr después del commit de negocio.
- **No descartar filas sin verificar:** usar `DELETE /api/core/media/pending-deletions/{id}` solo si el asset ya fue eliminado manualmente en Cloudinary o si se decide conservarlo.
- **Auditoría:** la tabla hereda `AuditMixin`, por lo que los cambios quedan registrados por los hooks de auditoría.

---

## 📚 11. Referencias

- [`app/core/storage/asset_deletion.py`](../../app/core/storage/asset_deletion.py)
- [`app/models/pending_asset_deletion.py`](../../app/models/pending_asset_deletion.py)
- [`app/core/storage/cloudinary_service.py`](../../app/core/storage/cloudinary_service.py)
- [`app/modules/core/media/routers.py`](../../app/modules/core/media/routers.py)
- [`scripts/process_asset_deletions.py`](../../scripts/process_asset_deletions.py)
- [`tests/test_media.py`](../../tests/test_media.py)
- [`tests/test_commerce.py`](../../tests/test_commerce.py)
- [`alembic/versions/6ed0e09971b2_add_pending_asset_deletion_outbox.py`](../../alembic/versions/6ed0e09971b2_add_pending_asset_deletion_outbox.py)
- [`02. Diccionario de Base de Datos`](./02_DATABASE_DICTIONARY.md)
