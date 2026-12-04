# 06 — Caso: construir un nuevo feature

> Cómo usar IA para implementar un feature de principio a fin, sin que el código salga basura y sin quemar 200K tokens.

## Escenario

Quieres agregar **wishlists** al módulo commerce: los usuarios pueden guardar productos en una lista personal para comprarlos después. Necesitas: modelo, migración, repository, service, router, schema, tests.

## Por qué este caso es tricky

Los features nuevos son donde la IA más falla porque:

1. **Modelo de datos mal diseñado**: el agente no entiende tus convenciones (singular table naming, UUIDv7, etc.) y crea algo que no encaja.
2. **Patrones inconsistentes**: cada archivo sigue un estilo distinto (no respeta el `BaseRepository` existente).
3. **Tests cosméticos**: tests que pasan pero no prueban nada.
4. **Quema de tokens**: el agente explora sin rumbo, lee 20 archivos, acumula 100K+ tokens antes de escribir una línea.

## Workflow TDD-ish con IA

```mermaid
flowchart TD
    A[1. Ask: explorar patrón existente] --> B[2. Ask: diseñar modelo de datos]
    B --> C[3. Code: escribir test primero]
    C --> D[4. Agent: implementar hasta que pase]
    D --> E{¿Tests pasan?}
    E -- Sí --> F[5. Code: migración Alembic]
    F --> G[6. Ask: revisión final]
    G --> H[7. Commit]
    E -- No --> D
```

La idea clave: **primero entiendes el patrón existente, luego escribes test, luego el agente implementa**. No al revés.

## Paso 1: Explorar patrón existente (modo Ask)

**Objetivo**: darle al agente el "modelo a imitar".

**Prompt**:
```
Voy a agregar un feature de wishlists al módulo commerce. Antes de escribir código, necesito entender el patrón existente.

Lee estos archivos y dime:
1. Cómo está estructurado un módulo típico (commerce/categories es bueno de referencia)
2. Cómo se define un modelo SQLModel (convenciones: singular table, UUIDv7, mixins)
3. Cómo se hace un repository que herede de BaseRepository
4. Cómo se hace un service con inyección de dependencias
5. Cómo se hace un router con RBAC y Unified Filtering
6. Cómo se registra el módulo en manifest.py

Archivos a leer:
- app/modules/commerce/categories/ (todos los archivos)
- app/models/mixins.py
- app/core/repository.py
- app/core/filters.py
- app/modules/commerce/manifest.py

Sé concreto. Cita código real con números de línea.
```

**Costo**: ~15-20K tokens. Vale la pena: evita 50K+ de iteraciones de corrección después.

**Output esperado**: el agente te describe el patrón con referencias exactas. Guarda ese output mentalmente (o en un note) para los siguientes pasos.

## Paso 2: Diseñar modelo de datos (modo Ask, mismo chat)

**Prompt**:
```
Ahora propon el modelo de datos para wishlists. Quiero:

1. Tabla `commerce_wishlist` (singular naming)
   - id: UUIDv7 (usa el mixin estándar)
   - user_id: FK a user.id
   - name: str (default "Mi lista")
   - is_public: bool (default False)
   - timestamps (usa TimestampMixin)

2. Tabla `commerce_wishlist_item` (singular naming)
   - id: UUIDv7
   - wishlist_id: FK a commerce_wishlist.id
   - product_id: FK a commerce_product.id
   - added_at: datetime
   - notes: str | None (opcional)

Valida contra las convenciones que vimos en el paso 1. Si hay algo que no encaja con el patrón (mixins, tipos, naming), dímelo antes de generar código.

Dame el SQLModel class definition listo para pegar en app/modules/commerce/wishlists/models.py.
```

**Por qué funciona**:
- Le das la estructura conceptual (tablas, campos)
- Le pides que valide contra convenciones antes de generar código
- Output específico: una clase Python lista para pegar

## Paso 3: Escribir test primero (modo Code)

**Sí, test antes que implementación.** Es lo que separa un dev que usa IA bien de uno que la usa mal.

**Prompt**:
```
Crea el archivo `tests/test_wishlists.py` con tests para el feature de wishlists que vamos a implementar. Sigue el patrón de `tests/test_commerce.py` (léelo primero).

Cubre:
1. Crear wishlist (POST /api/commerce/wishlists)
2. Listar mis wishlists (GET /api/commerce/wishlists)
3. Agregar item a wishlist (POST /api/commerce/wishlists/{id}/items)
4. Listar items de una wishlist (GET /api/commerce/wishlists/{id}/items)
5. Quitar item (DELETE /api/commerce/wishlists/{id}/items/{item_id})
6. No puedo ver wishlist de otro usuario (403)
7. No puedo agregar item a wishlist ajena (403)
8. No puedo agregar producto inexistente (404)

Los tests van a FALLAR porque no hay implementación todavía. Eso es lo que quiero. Solo asegúrate de que el test file sea sintácticamente válido (venv/bin/ruff check tests/test_wishlists.py).
```

**Por qué funciona**:
- El test define el contrato del feature
- El agente no puede "alucinar" comportamiento: el test dice exactamente qué esperar
- Cuando el agente implemente, sabrá si funciona (test pasa) o no (test falla)

**Costo**: ~10-15K tokens.

## Paso 4: Implementar (modo Agent)

Ahora sí, implementar. Cambia a modo Agent para que tenga autonomía multi-paso.

**Prompt**:
```
Implementa el feature de wishlists para que pasen los tests en `tests/test_wishlists.py`.

Crea los archivos siguiendo el patrón de `app/modules/commerce/categories/`:
- app/modules/commerce/wishlists/__init__.py
- app/modules/commerce/wishlists/models.py (usa lo que diseñamos en el paso anterior)
- app/modules/commerce/wishlists/schemas.py
- app/modules/commerce/wishlists/repository.py (hereda de BaseRepository)
- app/modules/commerce/wishlists/service.py (con inyección de deps)
- app/modules/commerce/wishlists/routers.py (con RBAC y Unified Filtering)
- app/modules/commerce/wishlists/manifest.py (registra el módulo)

Registra el router en `app/modules/commerce/routers.py` (sigue el patrón de categories).
Importa los modelos en `alembic/env.py`.

No toques los tests. Cuando termines, corre:
venv/bin/pytest tests/test_wishlists.py -q --tb=short --disable-warnings

Si fallan, itera. Si pasan todos, también corre:
venv/bin/ruff check --fix app/modules/commerce/wishlists/ tests/test_wishlists.py
venv/bin/ruff format app/modules/commerce/wishlists/ tests/test_wishlists.py
venv/bin/mypy app/modules/commerce/wishlists/ --ignore-missing-imports

Reporta al final: tests pasando, archivos creados, archivos modificados.
```

**Por qué funciona**:
- Modo Agent: el agente decide el plan y ejecuta
- Tests como contrato: el agente sabe cuándo terminó
- Quality gates al final: ruff + mypy

**Costo esperado**: ~50-100K tokens en ~10-20 turnos.

## Paso 5: Migración Alembic (modo Code)

El agente del paso anterior NO debe crear la migración. Las migraciones son críticas y conviene revisarlas.

**Prompt** (nuevo chat):
```
Genera la migración Alembic para el nuevo módulo wishlists.

Corre:
venv/bin/alembic revision --autogenerate -m "add commerce_wishlist and commerce_wishlist_item tables"

Luego abre el archivo generado en alembic/versions/ y verifica:
1. Nombres de tablas en singular (commerce_wishlist, commerce_wishlist_item)
2. FKs correctas (user.id, commerce_product.id)
3. Índices en foreign keys
4. No hay operaciones adicionales que no pedimos

Si todo está bien, corre:
venv/bin/alembic upgrade head

Y luego:
venv/bin/pytest tests/test_wishlists.py -q

Si los tests fallan después de la migración, algo está mal. Repórtalo.
```

## Paso 6: Revisión final (modo Ask, chat nuevo)

**Prompt**:
```
Revisa el feature de wishlists que acabamos de implementar:

1. Lee todos los archivos en app/modules/commerce/wishlists/
2. Lee tests/test_wishlists.py
3. Lee la migración en alembic/versions/

Para cada archivo, dime:
- ¿Sigue el patrón del módulo categories? Si no, ¿qué difiere?
- ¿Hay código muerto o comentarios innecesarios?
- ¿Faltan validaciones obvias?
- ¿Hay N+1 queries potenciales?

No necesito que apliques fixes. Solo lista los issues.
```

**Por qué chat nuevo**: el chat del paso 4 tiene 100K+ tokens de contexto de implementación. Abrir uno nuevo te da una mirada fresca con contexto mínimo.

## Paso 7: Commit

Si la revisión no encontró nada crítico:

```bash
git add app/modules/commerce/wishlists/ tests/test_wishlists.py alembic/versions/<revision>.py app/modules/commerce/routers.py alembic/env.py
git commit -m "feat(commerce): add wishlists module

- commerce_wishlist and commerce_wishlist_item tables
- Full CRUD with RBAC (scope_all=False: users only see their own)
- Unified Filtering on list endpoints
- 8 tests covering happy path + authz edge cases"
```

## Anti-patterns

### Anti-pattern 1: "Implementa el feature X" sin más

El agente va a:
- Leer 20 archivos intentando entender el patrón
- Inventar convenciones que no existen en tu repo
- Generar código que "se parece" al tuyo pero no sigue tus reglas
- Costarte 150K+ tokens

**Fix**: siempre Paso 1 (explorar patrón) primero.

### Anti-pattern 2: Implementar antes que test

Si implementas primero, los tests que escribas después van a reflejar lo que el agente hizo, no lo que tú querías. Es el sesgo de "test the implementation, not the spec".

**Fix**: test primero. Define el contrato. Después implementa.

### Anti-pattern 3: Un solo mega-chat para todo

Si haces los 7 pasos en un solo chat, llegas al paso 6 con 200K+ tokens. La revisión final no sirve porque el agente está sesgado por su propio contexto.

**Fix**: chats separados por fase. Exploración → Implementación → Revisión son chats distintos.

### Anti-pattern 4: Aceptar "tests pasan" como éxito

Tests cosméticos pasan. Test reales prueban. La diferencia:

**Cosmético**:
```python
def test_create_wishlist(client, auth_headers):
    response = client.post("/api/commerce/wishlists", json={"name": "Test"}, headers=auth_headers)
    assert response.status_code == 201
```

**Real**:
```python
def test_user_cannot_access_other_user_wishlist(client, auth_headers, other_user_wishlist):
    response = client.get(f"/api/commerce/wishlists/{other_user_wishlist.id}", headers=auth_headers)
    assert response.status_code == 403
```

El segundo test prueba una regla de negocio. El primero solo prueba que el endpoint responde.

**Fix**: en el Paso 3, sé explícito sobre los casos edge (authz, validaciones, errores). No dejes que el agente genere solo happy-path tests.

## Variaciones

### Feature pequeño (1-2 archivos)

Si el feature toca 1-2 archivos, omite el Paso 1 (exploración) y ve directo a Code con `@archivo_referencia`:

```
@app/modules/commerce/products/service.py Agrega función `mark_as_reserved(product_id, user_id)` que cambia status a "reservado" y guarda user_id. Sigue el patrón de `mark_as_sold`.
```

### Feature grande (multi-módulo)

Si el feature toca múltiples módulos (ej: checkout que involucra carts + sales + inventory), divide en sub-features. Implementa una por chat. No intentes todo en uno.

### Feature con UI

Si el feature también toca frontend (Angular), separa backend y frontend en chats distintos. El contexto de Angular + Python en el mismo chat duplica el consumo.

## Siguiente caso

Continúa con [**07-case-bug-resolution.md**](07-case-bug-resolution.md) para ver cómo abordar bugs.
