# Prompts — Etapa 1.5: UnitOfWork y Frontera Transaccional por Request

---

## Prompt 1 — Implementación (Copiar en un Chat A nuevo)

```text
Trabaja en `/opt/uyuni/uyuni-backend-py` implementando ÚNICAMENTE la **Etapa 1.5 (UnitOfWork + Transaction Boundary)** para resolver el Bloqueante B1 antes de activar PostgreSQL RLS.

### Lectura obligatoria antes de escribir código
1. Lee `AGENTS.md` y `docs/saas-multitenant/01B-ETAPA-UNIT-OF-WORK-Y-TRANSACCIONES.md`.
2. Inspecciona `app/core/db.py`, `app/core/repository.py`, `app/core/transactions.py`, `app/core/audit/middleware.py`, `app/auth/service.py` y todos los `session.commit()` en `app/modules/commerce/`.

### Alcance exacto de esta Etapa 1.5
1. **Clase `UnitOfWork` formalizada (`app/core/uow.py`)**:
   - Definir `IUnitOfWork` (`typing.Protocol`) y `UnitOfWork` (`__enter__`, `__exit__`, `commit`, `rollback`, `begin_nested`) + dependency `get_uow()` / `get_session()` con única transacción por request HTTP.
   - Soportar `begin_nested()` (SAVEPOINT) cuando un caso de uso necesite capturar `IntegrityError` sin romper la transacción principal.
2. **Eliminar `commit()` internos en `BaseRepository` (`app/core/repository.py`)**:
   - Cambiar `create`, `update`, `delete` para usar `self.session.flush()` (+ `refresh` donde aplique), removiendo la responsabilidad de `commit()` del repositorio (respetando SRP).
   - Actualizar los call sites que dependían de `commit=True` / `commit=False`.
3. **Limpiar `session.commit()` dispersos en servicios y scripts CLI**:
   - Migrar los `self.session.commit()` en `app/modules/commerce/*/service.py` y `app/auth/service.py` al `UnitOfWork`.
   - Adaptar los scripts CLI operativos (`scripts/sync_siger.py`, `scripts/process_asset_deletions.py`, `scripts/archive_audit.py`) que usan repositorios para que envuelvan su ejecución en `UnitOfWork` explícito (ya que los repositorios ya no harán `commit()` solos).
   - **Cuidado crítico**: en `app/auth/service.py`, asegurar que el incremento de `failed_login_attempts` / `locked_until` en un login fallido **SÍ persista** aunque luego se lance `UnauthorizedException` (transacción explícita dedicada para el contador de lockout).
4. **Verificar `AuditMiddleware` (`app/core/audit/middleware.py`)**:
   - Ya abre su propia sesión independiente; asegurar limpieza de `set_audit_context(...)` en `finally` al finalizar el request.

### Restricciones
- NO implementes aún hooks `do_orm_execute` ni políticas PostgreSQL RLS (eso es Etapa 2).
- NO modifiques el esquema de base de datos ni agregues migraciones Alembic en esta etapa.

### Validación obligatoria al terminar
- `venv/bin/pytest tests/ -q --tb=short --disable-warnings`
- Agregar tests específicos verificando:
  1. Atomicidad: si falla el 2.º paso de un caso de uso, el 1.º hace rollback completo.
  2. Lockout: un login fallido que retorna `401` sí incrementa `failed_login_attempts` en DB.
  3. Audit log: una petición que falla con `400` igual registra el log de acceso.
- `venv/bin/mypy app/ --ignore-missing-imports`
- `venv/bin/ruff check app/ tests/ && venv/bin/ruff format --check app/ tests/`
```

---

## Prompt 2 — Code Review & Auditoría (Copiar en un Chat B nuevo)

```text
Actúa como **Senior Backend Architect Reviewer** en `/opt/uyuni/uyuni-backend-py`. Audita la implementación de la **Etapa 1.5 (UnitOfWork)** sin editar archivos aún.

### Documentos de referencia
- `AGENTS.md`
- `docs/saas-multitenant/01B-ETAPA-UNIT-OF-WORK-Y-TRANSACCIONES.md`

### Checklist estricto de Auditoría (Etapa 1.5)
1. **Búsqueda de `commit()` fugados**:
   - Ejecuta grep de `.commit(` en `app/`. ¿Quedó algún `commit()` dentro de `BaseRepository` o en medio de un flujo de negocio que rompería un futuro `SET LOCAL` en PostgreSQL?
2. **Atomicidad real y casos borde**:
   - ¿Un error en mitad de `commerce/sales` o `commerce/batches` revierte toda la operación?
   - ¿Los intentos fallidos de login persisten `failed_login_attempts` y `locked_until` en DB pese al `401`?
   - ¿`AuditMiddleware` y `pending_asset_deletion` / `storage` manejan sus sesiones limpiamente sin cerrar ni commitear la sesión del request principal?
3. **Verificación**:
   - Ejecuta `venv/bin/pytest tests/ -q --tb=short --disable-warnings`, `venv/bin/mypy app/ --ignore-missing-imports` y `venv/bin/ruff check app/ tests/`.

### Formato de salida
- **Estado**: `APROBADO` o `RECHAZADO`
- **Blockers (con archivo y línea)**
- **Resultados exactos de checks**
```
