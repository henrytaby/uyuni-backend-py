# 05. Borrado de Assets en Cloudinary — Guía de Arquitectura, Operación e Integración

Esta guía explica cómo funciona el borrado de imágenes almacenadas en **Cloudinary** cuando se eliminan registros de la base de datos (fichas maestras, imágenes de producto, productos físicos, etc.).

Está dirigida a:

- **Backend developers** que agregan o modifican flujos de eliminación.
- **DevOps / operaciones** que deben programar el reintento de borrados fallidos.
- **Frontend developers** que necesitan entender qué ocurre cuando el usuario elimina una imagen.

---

## 🎯 1. Resumen ejecutivo

El sistema **no borra el asset de Cloudinary y la fila de la base de datos en una sola operación distribuida**. En su lugar usa un patrón **Outbox**:

1. Dentro de la misma transacción que elimina el registro en la base de datos, se **encola** el `public_id` del asset en la tabla `pending_asset_deletion`.
2. Si la transacción de base de datos confirma, el asset ya no se referencia desde la API.
3. Inmediatamente después se intenta borrar el asset de Cloudinary.
4. Si Cloudinary no está disponible, el asset permanece en la cola (`pending_asset_deletion`) y se reintenta con el script `scripts/process_asset_deletions.py`.

**Ventaja:** un fallo temporal de Cloudinary no revierte la eliminación lógica ni deja la base de datos en un estado inconsistente. El borrado del asset se completa eventualmente.

**Importante:** el borrado en Cloudinary es **best-effort y asíncrono**. La respuesta HTTP de eliminación puede ser exitosa aunque el asset todavía exista físicamente en Cloudinary.

---

## 🧩 2. Componentes

| Componente | Ruta | Responsabilidad |
| :--- | :--- | :--- |
| Modelo de cola | `app/models/pending_asset_deletion.py` | Representa una solicitud persistente de borrado de un `public_id`. |
| Servicio de cola | `app/core/storage/asset_deletion.py` | `enqueue()` encola IDs y `process_pending()` intenta borrarlos en Cloudinary. |
| Servicio de Cloudinary | `app/core/storage/cloudinary_service.py` | `delete_image(public_id)` ejecuta el borrado real contra Cloudinary. |
| Script de reintento | `scripts/process_asset_deletions.py` | Procesa la cola pendiente, pensado para cron / job programado. |
| Migración | `alembic/versions/6ed0e09971b2_add_pending_asset_deletion_outbox.py` | Crea la tabla `pending_asset_deletion` y su índice. |
| Flujos que encolan | `app/modules/commerce/product_masters/service.py`, `app/modules/commerce/products/service.py` | Encolan los `public_id` al eliminar fichas, imágenes o productos. |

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
| `created_at` | `TIMESTAMP` | Sí | Auditoría de creación (también define el orden FIFO). |
| `updated_at` | `TIMESTAMP` | Sí | Auditoría de última modificación. |
| `created_by_id` | `UUID` | Sí | FK a `user.id` (auditoría CDC). |
| `updated_by_id` | `UUID` | Sí | FK a `user.id` (auditoría CDC). |

> La tabla no tiene una restricción `UNIQUE` sobre `public_id`. `enqueue()` deduplica contra las filas ya existentes, pero dos transacciones concurrentes podrían insertar el mismo ID. El borrado es idempotente, por lo que el impacto es bajo.

---

## 🔄 4. Flujo completo

```mermaid
sequenceDiagram
    autonumber
    participant UI as Frontend
    participant API as FastAPI (Service)
    participant DB as PostgreSQL
    participant Q as pending_asset_deletion
    participant CLD as Cloudinary

    UI->>API: DELETE /api/commerce/.../{id}
    API->>DB: BEGIN
    API->>DB: DELETE registro (ficha/imagen/producto)
    API->>Q: enqueue(public_ids)
    API->>DB: COMMIT
    Note over API,Q: El asset ya no se referencia desde la API
    API->>CLD: process_pending() → delete_image(public_id)
    alt Cloudinary confirma
        CLD-->>API: result = "ok" o "not found"
        API->>Q: DELETE fila de la cola
    else Cloudinary falla o no está configurado
        CLD-->>API: False
        API->>Q: attempts += 1, last_error = "..."
        Note over Q: La fila queda pendiente para el próximo reintento
    end
    API-->>UI: 200 OK (la eliminación lógica ya se completó)
```

### Ciclo de vida de una fila

```mermaid
stateDiagram-v2
    [*] --> Pendiente: enqueue()
    Pendiente --> Eliminada: delete_image() == True
    Pendiente --> Pendiente: delete_image() == False (attempts += 1)
    Eliminada --> [*]
```

- No hay backoff exponencial ni límite máximo de intentos.
- Una fila permanece en la tabla hasta que Cloudinary confirme `ok` o `not found`.
- El orden de procesamiento es FIFO por `created_at`.

---

## ⚙️ 5. Configuración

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

La tabla se crea con Alembic:

```bash
venv/bin/alembic upgrade head
```

La migración es idempotente: si la tabla ya existe, no falla; solo asegura el índice `ix_pending_asset_deletion_public_id`.

### 5.3 Procesamiento periódico

El borrado inmediato ocurre en el mismo request de eliminación. El script existe para reintentar lo que Cloudinary no pudo borrar en ese momento.

Ejecución manual:

```bash
venv/bin/python scripts/process_asset_deletions.py
```

El script:

- Abre una sesión con `app.core.db.engine`.
- Procesa hasta **500** filas pendientes.
- Registra en logs `pending_asset_deletions_processed` con el total eliminado.

Ejemplo de cron cada 10 minutos:

```cron
*/10 * * * * cd /opt/uyuni/uyuni-backend-py && venv/bin/python scripts/process_asset_deletions.py >> logs/asset_deletions.log 2>&1
```

> **Concurrencia:** en PostgreSQL `process_pending()` usa `FOR UPDATE SKIP LOCKED`, por lo que varios workers pueden correr en paralelo sin tomar las mismas filas. En SQLite el lock es no-op (solo desarrollo/test). El borrado es idempotente como segunda red de seguridad.

---

## 👨‍💻 6. Uso para desarrolladores

### 6.1 Encolar un borrado

`enqueue()` **no hace commit**. Debe llamarse dentro de la misma transacción que elimina el registro de negocio.

```python
from app.core.storage.asset_deletion import AssetDeletionService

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

# Fuera del bloque transaccional, ya con el commit de negocio aplicado:
if deleted:
    AssetDeletionService(self.session).process_pending()
```

Reglas:

1. **Encolar dentro de la transacción de borrado.** Si la transacción hace rollback, la fila de la cola también desaparece y no se borra un asset que sigue referenciado.
2. **Procesar después del commit.** `process_pending()` hace `session.commit()`, por lo que no debe invocarse dentro de un bloque que aún espera rollback.
3. **Encolar `public_id`, no URLs.** El `public_id` es el identificador estable de Cloudinary.
4. **Usar un `reason` descriptivo.** Facilita la operación y el diagnóstico.

### 6.2 `enqueue()`

```python
def enqueue(self, public_ids: Iterable[str], reason: str = "asset_deleted") -> int
```

- Ignora IDs vacíos o `None`.
- Deduplica IDs repetidos en la misma llamada.
- Omite IDs que ya existen en la cola.
- Devuelve cuántas filas nuevas encoló.
- No confirma la transacción.

### 6.3 `process_pending()`

```python
def process_pending(self, limit: int = 100) -> int
```

- Solo toma filas con `attempts < MAX_ATTEMPTS` (5), ordenadas por `attempts ASC, created_at ASC` hasta `limit`. Así las filas irrecuperables no bloquean la cabeza de la cola.
- En PostgreSQL agrega `FOR UPDATE SKIP LOCKED` para workers concurrentes.
- Llama a `cloudinary_service.delete_image(public_id)`.
- Si confirma (`ok` o `not found`), elimina la fila.
- Si falla, incrementa `attempts` y guarda `last_error`. Al alcanzar `MAX_ATTEMPTS` registra `asset_deletion_abandoned`.
- **Confirma por fila** (`commit` individual): una falla aislada no revierte los borrados exitosos y la transacción/red no quedan abiertas durante todo el lote.
- Devuelve cuántas filas eliminó.

Filas abandonadas (`attempts >= MAX_ATTEMPTS`) permanecen en la tabla para inspección manual; cada corrida emite `asset_deletion_abandoned_total` si existen.

### 6.4 Reasons utilizados actualmente

| Reason | Origen |
| :--- | :--- |
| `product_master_deleted` | Eliminación completa de una ficha maestra y todas sus imágenes. |
| `product_master_image_deleted` | Eliminación individual o masiva de imágenes de una ficha. |
| `product_master_image_orphan` | Rollback tras una subida parcial: se limpian assets ya subidos a Cloudinary. |
| `product_deleted` | Eliminación de un producto físico y sus imágenes. |
| `product_image_deleted` | Eliminación masiva de imágenes de un producto físico. |

---

## 🩺 7. Operación y monitoreo

### 7.1 Consultas de diagnóstico

```sql
-- Total pendiente
SELECT count(*) AS pendientes FROM pending_asset_deletion;

-- Filas más antiguas (las que más urge reintentar)
SELECT public_id, reason, attempts, last_error, created_at
FROM pending_asset_deletion
ORDER BY created_at ASC
LIMIT 50;

-- Pendientes con más de 5 intentos fallidos
SELECT public_id, reason, attempts, last_error
FROM pending_asset_deletion
WHERE attempts >= 5
ORDER BY attempts DESC;
```

### 7.2 Alertas sugeridas

- Hay filas con `created_at` mayor a 1 hora y `attempts = 0` en un entorno con cron activo → el worker no se está ejecutando.
- Hay filas con `attempts >= 5` → revisar credenciales, conectividad o `public_id` inválido.
- El conteo total crece de forma sostenida → Cloudinary no está configurado o está rechazando borrados.

### 7.3 Troubleshooting

| Síntoma | Causa probable | Acción |
| :--- | :--- | :--- |
| `attempts` sube y `last_error = "Cloudinary no confirmó la eliminación"` | Credenciales inválidas, error de red, `public_id` inexistente con respuesta inesperada o Cloudinary sin configurar. | Verificar `CLOUDINARY_*`, conectividad y logs `cloudinary_delete_failed`. |
| Las filas nunca desaparecen | El cron/worker no está corriendo o Cloudinary no está configurado. | Ejecutar `venv/bin/python scripts/process_asset_deletions.py` manualmente y revisar la salida. |
| El borrado devuelve `200` pero la imagen sigue visible | El asset sigue pendiente en la cola o hay caché de CDN/navegador. | Revisar `pending_asset_deletion`; invalidar caché si aplica. |
| `public_id` duplicado en la tabla | Dos transacciones concurrentes encolaron el mismo asset. | Es idempotente; limpiar duplicados solo si se desea. |
| Se encoló un asset que no debía borrarse | Error de negocio o prueba. | Eliminar la fila de la cola **antes** de que el worker la procese. |

### 7.4 Borrado manual de una solicitud

```sql
DELETE FROM pending_asset_deletion WHERE public_id = 'uyuni/products/123/catalog/foto';
```

> Solo usar si se decide **conservar** el asset en Cloudinary. Si el worker ya lo procesó, el asset ya no existe.

---

## 🖥️ 8. Comportamiento para Frontend

El borrado de assets **no tiene endpoints propios**. El frontend no debe llamar a `AssetDeletionService` ni a `pending_asset_deletion`.

### 8.1 Qué ocurre al eliminar

Cuando el usuario elimina una imagen, un producto o una ficha maestra:

1. El backend elimina el registro de la base de datos.
2. El asset deja de aparecer en los endpoints de catálogo/producto.
3. El backend intenta borrar la imagen en Cloudinary.
4. Si Cloudinary falla, el asset queda en cola y se reintenta en segundo plano.

La respuesta HTTP de la operación de negocio puede ser **exitosa** aunque Cloudinary todavía no haya borrado el archivo.

### 8.2 Reglas para la UI

- **No mostrar errores de Cloudinary al usuario** si la eliminación lógica respondió `2xx`. El borrado físico es eventual.
- Después de un `DELETE` exitoso, remover la imagen del estado local/lista inmediatamente.
- No seguir usando URLs de imágenes eliminadas en caché persistente (localStorage, service worker, etc.).
- El catálogo público puede tardar en reflejar el cambio por caché de CDN/navegador; no depende de `pending_asset_deletion`.
- **No existe un endpoint para consultar el estado de la cola.** Si se necesita un indicador de "limpieza pendiente" en el panel de administración, debe agregarse explícitamente como nuevo endpoint de backend.
- La ausencia de una imagen en la API no garantiza que el archivo ya no exista en Cloudinary; solo garantiza que ya no está referenciado.

### 8.3 Ejemplo de manejo

```typescript
async deleteImage(masterId: string, imageId: string): Promise<void> {
  await firstValueFrom(
    this.http.delete(`/api/commerce/product-masters/${masterId}/images/${imageId}`)
  );
  // La eliminación lógica ya terminó; Cloudinary se limpia en segundo plano.
  this.images.update((items) => items.filter((img) => img.id !== imageId));
}
```

---

## 🧪 9. Pruebas

El caso de reintento está cubierto en `tests/test_commerce.py`:

```bash
venv/bin/pytest tests/test_commerce.py -q --tb=short --disable-warnings
```

La prueba `test_asset_deletion_outbox_retries_until_cloudinary_confirms` verifica:

1. `enqueue()` encola una vez y deduplica la segunda llamada.
2. Si Cloudinary falla, la fila permanece y `attempts` aumenta.
3. Si Cloudinary confirma, la fila se elimina.

Para simular fallos en tests, se mockea:

```python
with patch(
    "app.core.storage.asset_deletion.cloudinary_service.delete_image",
    return_value=False,
):
    service.process_pending()
```

---

## ⚠️ 10. Limitaciones conocidas y buenas prácticas

- **Sin backoff ni límite de intentos:** toda fila se reintenta en cada ejecución. Monitorear `attempts` y `created_at`.
- **Sin bloqueo de filas:** no ejecutar múltiples workers concurrentes sin implementar antes `FOR UPDATE SKIP LOCKED` o una marca de "en proceso".
- **Sin endpoint de estado:** la cola es interna; el frontend no puede consultarla.
- **Dependencia de Cloudinary:** si el proveedor está caído, la cola crece. Es esperado; no borrar filas para "limpiar" sin decidir si el asset debe conservarse.
- **`process_pending()` confirma la sesión:** no invocarlo dentro de transacciones que puedan requerir rollback.
- **Auditoría:** la tabla hereda `AuditMixin`, por lo que los inserts/updates quedan registrados por los hooks de auditoría como cualquier otra entidad.

---

## 📚 11. Referencias

- [`app/core/storage/asset_deletion.py`](../../app/core/storage/asset_deletion.py)
- [`app/models/pending_asset_deletion.py`](../../app/models/pending_asset_deletion.py)
- [`app/core/storage/cloudinary_service.py`](../../app/core/storage/cloudinary_service.py)
- [`scripts/process_asset_deletions.py`](../../scripts/process_asset_deletions.py)
- [`alembic/versions/6ed0e09971b2_add_pending_asset_deletion_outbox.py`](../../alembic/versions/6ed0e09971b2_add_pending_asset_deletion_outbox.py)
- [`02. Diccionario de Base de Datos`](./02_DATABASE_DICTIONARY.md)
