# Etapa 1.5: UnitOfWork y Frontera Transaccional por Request

> **Objetivo**: Resolver el **Bloqueante B1** antes de activar PostgreSQL RLS: establecer una única transacción por caso de uso/request (`UnitOfWork`), eliminar los `session.commit()` sueltos dentro de `BaseRepository` y servicios, y asegurar que `SET LOCAL app.tenant_id` sobreviva durante todo el ciclo del request.  
> **Dependencias**: Etapa 1.  
> **Por qué es obligatoria antes de Etapa 2**: Hoy [`get_session()`](../../../app/core/db.py#L58) no abre transacción explícita de UnitOfWork y [`BaseRepository.create/update/delete`](../../../app/core/repository.py#L181-L218) ejecutan `self.session.commit()` por defecto. En PostgreSQL, **un `COMMIT` borra inmediatamente todos los valores de `SET LOCAL`**; las lecturas o escrituras posteriores en el mismo request quedarían sin `app.tenant_id`, rompiendo el aislamiento o bloqueando queries.

---

## 1. Diagnóstico Actual en `uyuni-backend-py`

1. [`BaseRepository`](../../../app/core/repository.py#L181-L218): `create`, `update`, `delete` tienen `commit: bool = True` y hacen `self.session.commit()`.
2. [`app/core/transactions.py`](../../../app/core/transactions.py): define `atomic(session, conflict_detail)` que hace `session.commit()`, compitiendo con los repositorios (violación de SRP).
3. Llamadas directas dispersas a `session.commit()` en servicios (`app/auth/service.py`, `commerce/batches/service.py`, `commerce/products/service.py`, `commerce/product_masters/service.py`, `commerce/rounds/service.py`). *(Nota: [`AuditMiddleware`](../../../app/core/audit/middleware.py#L88) ya abre su propia sesión independiente, aunque conviene asegurar limpieza de sus `ContextVar` en `finally`).*

---

## 2. Diseño del `UnitOfWork` (Frontera Transaccional Única)

### 2.1 Clase `UnitOfWork` (`app/core/uow.py` + `IUnitOfWork` Protocol)
Formalizar `UnitOfWork` como abstracción explícita (en lugar de commits ad-hoc):
- `IUnitOfWork(Protocol)` en `app/core/uow.py` con `__enter__`, `__exit__`, `commit()`, `rollback()`, `begin_nested()`.
- Dependency `get_uow()` / `get_session()` por request HTTP:
```text
Request HTTP entra
  └─▶ Dependency get_uow() / get_session()
        ├─ Inicia transacción (en Postgres en Etapa 2: hook after_begin aplica SET LOCAL)
        ├─ Router / Service ejecuta N operaciones de Repository (solo flush(), NO commit())
        ├─ Si todo termina sin excepción → 1 único session.commit() al salir
        └─ Si ocurre cualquier excepción → session.rollback() completo
```

### 2.2 Reglas de Implementación
1. **Repositorios nunca hacen `commit()`**:
   - Cambiar `BaseRepository.create/update/delete` para ejecutar **`self.session.flush()`** (y `refresh()` cuando se necesite el estado generado en DB) eliminando o depreciando el parámetro `commit=True` dentro del flujo de request.
   - Si un método necesita el `id` recién generado antes de finalizar el caso de uso, `session.flush()` ya lo materializa en la transacción actual sin cerrarla ni borrar `SET LOCAL`.
2. **Unificar `atomic()` y `UnitOfWork` (`app/core/transactions.py`)**:
   - La frontera de `commit()` pertenece exclusivamente al **Use Case / UnitOfWork** (o al dependency `get_session` / `get_uow` en FastAPI).
   - Para transacciones anidadas opcionales dentro de un caso de uso (por ejemplo capturar un `IntegrityError` y recuperarse sin abortar todo el request), usar `session.begin_nested()` (**SAVEPOINT**) — un `SAVEPOINT` **NO** borra `SET LOCAL` en PostgreSQL!
3. **Caso especial `AuditMiddleware` (`app/core/audit/middleware.py`)**:
   - Ya abre su propia sesión independiente (`with Session(request.app.state.engine) as session:`); verificar únicamente que `set_audit_context(...)` se limpie en un `finally` al finalizar la petición.
4. **Migración de `session.commit()` en servicios y scripts CLI**:
   - Auditar y migrar todos los `self.session.commit()` en `app/auth/service.py` y `app/modules/commerce/*/service.py` para usar `flush()` + commit único del `UnitOfWork` (o `SAVEPOINT` donde un servicio capture errores parciales intencionalmente).
   - Revisar también los scripts CLI que usan SQLModel directo (`scripts/sync_siger.py`, `scripts/process_asset_deletions.py`, `scripts/archive_audit.py`) para que trabajen dentro de un bloque `UnitOfWork` explícito (ya que `BaseRepository` dejará de hacer `commit()` por defecto).
   - ⚠️ **Caso especial Lockout en Login**: Si un login falla y se lanza `UnauthorizedException`, un rollback automático del `UnitOfWork` revertiría `failed_login_attempts += 1`. Por eso ese incremento debe persistir en una transacción explícita dedicada antes de lanzar el `401`.

---

## 3. Rollback Runbook (Etapa 1.5)

- Esta etapa **no cambia esquema de base de datos** (sin migraciones Alembic).
- Si aparece un error de transacción en un flujo específico, el rollback es un `git revert` limpio del PR de Etapa 1.5 sin tocar datos ni esquema.

---

## 4. Criterios de Aceptación

- [ ] Ningún método de `BaseRepository` hace `session.commit()` durante un request HTTP normal.
- [ ] En cualquier endpoint multi-paso (ej. `commerce/sales` creando venta + items + actualizando producto + folio), ocurre **exactamente 1 `COMMIT`** en PostgreSQL (o `ROLLBACK` atómico completo si falla el último paso).
- [ ] El incremento de `failed_login_attempts` en login fallido persiste correctamente aunque la respuesta HTTP sea `401`.
- [ ] `AuditMiddleware` guarda el access log en sesión independiente aunque la transacción de negocio haya hecho rollback por un `400`/`403`.
- [ ] Toda la suite existente (`venv/bin/pytest`) pasa en verde.
