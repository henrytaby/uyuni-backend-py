# 11 — Caso: optimización de performance

> Cómo usar IA para encontrar y arreglar cuellos de botella sin reescribir innecesariamente.

## Escenario

El endpoint `GET /api/commerce/products` está tardando 4-8 segundos con 500 productos. Tus usuarios se quejan. Necesitas identificar la causa y optimizar.

## Por qué este caso es tricky

Performance optimization con IA tiene 2 modos de fallo:

1. **Modo shotgun**: el agente propone 15 "optimizaciones" sin medir. Aplicas 5, no sabes cuál ayudó.
2. **Modo prematuro**: el agente propone "agregar Redis", "paginar todo", "agregar índices" sin diagnosticar.

Tu trabajo es forzar el modo **medir → diagnosticar → fix → medir**.

## Workflow

```mermaid
flowchart TD
    A[1. Reproducir lento] --> B[2. Profile: identificar cuello]
    B --> C{¿Cuello claro?}
    C -- No --> D[Subagente: investigación profunda]
    D --> B
    C -- Sí --> E[3. Hipótesis de fix]
    E --> F[4. Code: fix mínimo]
    F --> G[5. Re-medir]
    G --> H{¿Mejoró?}
    H -- Sí --> I[6. Verificar no rompe tests]
    H -- No --> E
    I --> J[Commit]
```

## Paso 1: Reproducir (modo Ask o bash directo)

**Antes de optimizar**: necesitas un benchmark reproducible.

**Prompt**:
```
El endpoint GET /api/commerce/products tarda 4-8s con 500 productos.

Genera un script de benchmark en scripts/bench_products.py que:
1. Haga 10 requests GET /api/commerce/products?limit=500
2. Mida tiempo de cada una
3. Calcule p50, p95
4. Lo guarde en /tmp/bench_before.json

Después corre el script y dame el resultado.
```

**Output**: números concretos. Si no puedes medir, no puedes optimizar.

## Paso 2: Profile (modo Ask)

Ahora identifica DÓNDE está el cuello. Hay 4 sospechosos típicos:

```mermaid
mindmap
  root((Endpoint lento))
    DB Query
      N+1 queries
      Falta de índice
      Query compleja
      Paginación ineficiente
    Business Logic
      Loop con operación costosa
      Llamada a servicio externo
      Cómputo repetido
    Serialization
      Pydantic con validación costosa
      From_orm con nested objects
      Conversión de tipos
    Network
      CORS preflight
      Sin gzip
      Sin HTTP/2
```

**Prompt**:
```
Tengo el benchmark: p50=4.2s, p95=7.8s para GET /api/commerce/products?limit=500.

Identifica el cuello. Para eso:

1. Lee app/modules/commerce/products/routers.py (GET / handler)
2. Lee app/modules/commerce/products/service.py (get_all)
3. Lee app/modules/commerce/products/repository.py (get_all con filtros)
4. Lee app/modules/commerce/products/schemas.py (ProductRead)

Para cada archivo, dime:
- ¿Qué hace en el camino crítico del request?
- ¿Qué líneas podrían ser costosas?
- Estima: ¿qué % del tiempo total pasa aquí?

Después, agrega logging de timing a cada capa:
- Router: tiempo total
- Service: tiempo de lógica
- Repository: tiempo de query
- Serialization: tiempo de Pydantic

Modifica el código temporalmente para loggear estos timings. NO es commit. Es solo para diagnosticar.
```

**Output**: código con logging temporal. Corre el benchmark de nuevo con logging, mira los números.

**Resultado típico**:
```
Router total: 4200ms
  Service logic: 50ms
  Repository query: 3500ms  ← CULPABLE
  Serialization: 650ms
```

## Paso 3: Hipótesis de fix (modo Ask)

Con el cuello identificado (repository en este caso), ahora diagnose específico.

**Prompt**:
```
El cuello está en repository.get_all: 3500ms para 500 productos.

Posibles causas:
1. N+1 queries (por cada producto, se hace query de su master, batch, category)
2. Falta de índice en algún campo filtrado
3. Query con JOINs innecesarios
4. Carga de columnas que no se usan (SELECT *)

Lee app/modules/commerce/products/repository.py y app/modules/commerce/products/models.py.

Determina cuál de las 4 es la causa. Para N+1, mira si hay selectinload o joinedload en las relaciones. Para índices, mira los indexes declarados en el modelo. Para columnas, mira si ProductRead incluye campos que cargan relaciones.

Dame tu diagnóstico con evidencia (archivo:línea).
```

**Output esperado**: algo como:
```
Diagnóstico: N+1 queries en ProductRead.

En repository.py:42, get_all hace:
  query = select(Product).offset(skip).limit(limit)

Pero ProductRead schema (schemas.py:88) tiene:
  - category_name (viene de Product.category.name)
  - batch_code (viene de Product.batch.code)
  - image_url (viene de Product.master.cover_image_url)

Cada uno de estos dispara una query separada cuando Pydantic serializa.
Para 500 productos, son 500 * 3 = 1500 queries extra.

Evidencia: no hay selectinload ni joinedload en la query.
```

## Paso 4: Fix mínimo (modo Code)

**Crítico**: un fix por vez. Mides. Si mejoró, sigues. Si no, retrocedes.

**Prompt**:
```
Fix N+1 en app/modules/commerce/products/repository.py:42

Cambia la query para usar selectinload en las relaciones que ProductRead necesita:

ANTES:
query = select(Product).offset(skip).limit(limit)

DESPUÉS:
from sqlalchemy.orm import selectinload
query = (
    select(Product)
    .options(
        selectinload(Product.category),
        selectinload(Product.batch),
        selectinload(Product.master),
    )
    .offset(skip)
    .limit(limit)
)

No toques nada más. Después corre el benchmark de nuevo y dame el resultado.
```

## Paso 5: Re-medir

Corre el mismo script del Paso 1:

```bash
venv/bin/python scripts/bench_products.py
# Output: p50=1.2s, p95=2.1s
```

**Comparación**:
- Antes: p50=4.2s, p95=7.8s
- Después: p50=1.2s, p95=2.1s
- Mejora: 3.5x más rápido

**Si no mejoró**: el diagnóstico estaba mal. Vuelve al Paso 3 con otra hipótesis.

**Si empeoró**: el fix está mal. Revertir y repensar.

## Paso 6: Verificar no rompe tests

```bash
venv/bin/pytest tests/test_commerce.py -q --tb=short --disable-warnings
```

Si tests fallan, el fix rompió algo. Probablemente un test que asumía lazy loading.

**Fix típico**: el test pasa pero algún assert cambió. Verifica que el comportamiento sea correcto.

## Paso 7: Iterar o commitar

Si p50=1.2s es suficiente, commita:

```bash
git add app/modules/commerce/products/repository.py scripts/bench_products.py
git commit -m "perf(commerce): fix N+1 in products list with selectinload

GET /api/commerce/products?limit=500 was doing 1500 extra queries
(one per product per relation: category, batch, master).

Benchmark: p50 4.2s → 1.2s (3.5x faster), p95 7.8s → 2.1s (3.7x faster)."
```

Si aún es lento, siguiente iteración:

**Siguiente hipótesis típica**: serialization es 650ms.
```
El cuello ahora es la serialización Pydantic (650ms).

Lee app/modules/commerce/products/schemas.py ProductRead.

¿Hay validadores costosos? ¿from_attributes con computed fields?
Propón optimización mínima.
```

Itera hasta llegar al target.

## Optimizaciones comunes en FastAPI + SQLModel

### N+1 queries (el 80% de los casos lentos)

**Síntoma**: lista de N entidades tarda exponencialmente más que una sola.

**Fix**: `selectinload` para relaciones 1:1 o N:1, `joinedload` para 1:1 obligatorias, subquery para aggregates.

### Falta de índices

**Síntoma**: queries con `WHERE` o `ORDER BY` lentas.

**Fix**: agregar `Index` al modelo y migración Alembic.

```python
class Product(SQLModel, table=True):
    __tablename__ = "commerce_product"
    __table_args__ = (
        Index("ix_commerce_product_category_id", "category_id"),
        Index("ix_commerce_product_status", "status"),
    )
```

### SELECT * innecesario

**Síntoma**: query carga columnas BLOB o text largas que no se usan.

**Fix**: cargar solo campos necesarios con `select(Product.id, Product.name, ...)`.

### Paginación OFFSET costosa

**Síntoma**: `OFFSET 10000 LIMIT 20` tarda mucho.

**Fix**: paginación por cursor (`WHERE id > last_seen_id LIMIT 20`).

### Serialización Pydantic costosa

**Síntoma**: response time > DB time.

**Fix**: 
- Usar `model_config = ConfigDict(from_attributes=True)` en vez de validators
- Evitar `@computed_field` costoso
- Considerar `orjson` para response

### Falta de caching

**Síntoma**: misma request computa lo mismo siempre.

**Fix**: `functools.lru_cache` para funciones puras, Redis para shared, HTTP `Cache-Control` para responses.

## Anti-patterns

### Anti-pattern 1: "Optimiza este endpoint"

```mermaid
graph LR
    A[Prompt: optimiza endpoint] --> B[Agente propone 8 cambios]
    B --> C[Aplicas los 8]
    C --> D[No sabes cuál ayudó]
    D --> E[Diff enorme, code review imposible]
```

**Fix**: un fix por iteración. Mides. Iteras.

### Anti-pattern 2: Optimizar sin benchmark

Si no tienes número "antes", no puedes probar que "después" es mejor.

**Fix**: Paso 1 (benchmark) es obligatorio.

### Anti-pattern 3: Optimización prematura

Si el endpoint tarda 200ms y los usuarios no se quejan, NO lo optimices. Tu tiempo es mejor invertido en features.

**Fix**: solo optimiza cuando hay síntomas (quejas, timeouts, P95 > target).

### Anti-pattern 4: "Agregar Redis" como bala de plata

Redis no arregla N+1. Redis no arregla query mala. Redis solo ayuda si el problema es "computo repetido".

**Fix**: diagnostica PRIMERO. Redis solo si el diagnóstico es "mismo resultado computado muchas veces".

## Variaciones

### Optimizar query específica

Si ya sabes que query es lenta (vía `EXPLAIN ANALYZE`):

```
Esta query tarda 3.5s:
EXPLAIN ANALYZE muestra seq scan en commerce_product.

Query: <pegar SQL>
EXPLAIN ANALYZE: <pegar output>

Propón:
1. Índice a agregar (con migración Alembic)
2. Reformulación de query si aplica
3. Estima el impacto (seq scan → index scan)
```

### Optimizar uso de memoria

Si el problema es RAM (no tiempo):

```
El proceso de uvicorn crece a 2GB después de 1h.
Identifica:
- Caches sin TTL
- Sesiones SQLAlchemy no cerradas
- Listas/sets que crecen indefinidamente
- Background tasks con memory leaks
```

### Optimizar startup time

Si el servidor tarda 30s en arrancar:

```
app/main.py lifespan tarda 30s. Identifica:
- Migraciones en startup (deberían ser pre-deploy)
- Carga de catálogos / manifests síncrona
- Conexiones a servicios externos con timeout largo
```

## Siguiente caso

Continúa con [**12-case-testing.md**](12-case-testing.md) para escritura de tests con IA.
