# 12 — Caso: escritura de tests

> Cómo usar IA para escribir tests que realmente prueban algo, no tests cosméticos que solo hacen verde el CI.

## Escenario

Tienes el módulo `app/modules/commerce/rounds/` (investment rounds) sin tests. Quieres cobertura completa antes de agregar features nuevos.

## Por qué este caso es tricky

Test generation con IA tiene 2 modos de fallo:

1. **Modo happy-path**: el agente genera 10 tests que cubren el camino feliz. Todos pasan. No prueban nada.
2. **Modo purista**: el agente quiere 100% coverage con mocks complejos. Los tests son frágiles y rompen por cualquier refactor.

Tu trabajo es forzar el modo **pirámide de tests**: muchos unitarios rápidos, algunos integration, pocos E2E.

## Workflow

```mermaid
flowchart TD
    A[1. Ask: identificar comportamientos] --> B[2. Ask: clasificar por tipo]
    B --> C[3. Code: tests unitarios service]
    C --> D[4. Code: tests de integración router]
    D --> E[5. Code: tests edge cases]
    E --> F[6. Run: coverage report]
    F --> G{¿Cobertura > 80%<br/>en líneas críticas?}
    G -- No --> H[Ask: identificar gaps]
    H --> C
    G -- Sí --> I[7. Commit]
```

## Paso 1: Identificar comportamientos (modo Ask)

**No empieces escribiendo tests**. Empiesa identificando QUÉ comportamientos deben testearse.

**Prompt**:
```
Voy a escribir tests para app/modules/commerce/rounds/. Antes, identifica comportamientos.

Lee:
- app/modules/commerce/rounds/service.py
- app/modules/commerce/rounds/repository.py
- app/modules/commerce/rounds/models.py
- app/modules/commerce/rounds/routers.py

Para cada función pública, lista:
- Función: <nombre>
- Comportamiento principal: <qué hace>
- Edge cases: <qué pasa con inputs raros>
- Side effects: <qué más modifica>
- Reglas de negocio: <validaciones, transforms>

Por ejemplo, para recalculate_round:
- Función: recalculate_round(round_id)
- Comportamiento: recalcula capital_invested y status de la ronda
- Edge cases: ronda sin batches, ronda con batches a costo 0, ronda ya liquidada
- Side effects: actualiza batch.total_cost si cambia, emite evento
- Reglas de negocio: IN_RECOVERY → NEAR_BREAKEVEN cuando >70% recuperado

Sé exhaustivo. Lista TODAS las funciones públicas.
```

**Output esperado**: lista de 10-20 funciones con sus comportamientos.

## Paso 2: Clasificar por tipo (modo Ask, mismo chat)

**Prompt**:
```
Ahora clasifica cada comportamiento en:

## Unit tests (service layer, sin DB)
- rápidos (<100ms cada uno)
- mockean repository
- prueban lógica de service

## Integration tests (router + service + repository + DB in-memory)
- lentos (~500ms-1s cada uno)
- DB real SQLite in-memory
- prueban HTTP + DI + DB

## Edge case tests (cualquier capa)
- inputs raros: None, empty, muy grande, muy chico
- estados inválidos: ronda liquidada, batch sin productos
- concurrency: dos requests simultáneos

## Security tests
- auth required
- RBAC: solo admin puede recalcular
- scope_all: user solo ve sus rondas

Lista qué tests escribirías, agrupados por categoría. Para cada test:
- Nombre: test_<descriptivo>
- Tipo: unit | integration | edge | security
- Qué prueba: <1 línea>
- Setup: <qué fixtures necesito>
- Asserts clave: <qué verificar>
```

**Output**: roadmap de tests. Típicamente 20-40 tests para un módulo mediano.

## Paso 3: Tests unitarios del service (modo Code)

Empieza por los unit tests. Son los más rápidos y los que más valor dan.

**Prompt**:
```
Crea tests/test_rounds_unit.py con tests unitarios para app/modules/commerce/rounds/service.py.

Patrón:
- Mockea el repository (RoundRepository) con MagicMock
- Testea lógica de service sin tocar DB
- Una función de service = 2-5 tests (happy path + edge cases)

Ejemplos a cubrir (de la lista del paso 2):
- recalculate_round: ronda sin batches → capital_invested=0
- recalculate_round: ronda con 2 batches → capital=suma
- recalculate_round: ronda liquidada → BadRequestException
- recalculate_round: 70% recuperado → status=NEAR_BREAKEVEN
- recalculate_round: 100% recuperado → status=RECOVERED

Usa fixtures de tests/conftest.py si las hay. Si no, crea mocks ad-hoc.

Sigue el patrón de tests/test_commerce.py (léelo primero).

NO escribas integration tests todavía. Solo unit.
```

**Por qué funciona**:
- Específico sobre qué cubrir
- Patrón de referencia explícito
- Prohíbes integration (los hace después)

## Paso 4: Tests de integración (modo Code, chat nuevo)

**Prompt**:
```
Crea tests/test_rounds_integration.py con tests de integración para los endpoints de rounds.

Patrón:
- Usa TestClient de FastAPI
- DB SQLite in-memory (fixture db_session de conftest)
- Auth headers de fixture auth_headers
- Cubre endpoints HTTP completos

Endpoints a cubrir:
- POST /api/commerce/rounds (create)
- GET /api/commerce/rounds (list with filters)
- GET /api/commerce/rounds/{id} (get one)
- GET /api/commerce/rounds/{id}/metrics (métricas)
- POST /api/commerce/rounds/{id}/recalculate (recalcular)
- DELETE /api/commerce/rounds/{id} (con protección de integridad)

Para cada endpoint:
- Happy path (200/201)
- 404 si no existe
- 403 si no auth
- 400 si input inválido

Sigue el patrón de tests/test_commerce.py.
```

## Paso 5: Tests edge case (modo Code, chat nuevo)

Los edge cases son donde los bugs se esconden. NO los omitas.

**Prompt**:
```
Agrega tests edge case a tests/test_rounds_integration.py para rounds:

1. Crear ronda con capital_invested negativo → debe fallar
2. Recalcular ronda con batch a costo 0 (bazar familiar) → debe manejar
3. Recalcular ronda donde todos los batches están vendidos → status=LIQUIDATED
4. Eliminar ronda con batches vinculados → 400 BadRequestException
5. Eliminar ronda sin batches → 204 success
6. Listar rondas con filter status=RECOVERED → solo devuelve esas
7. Listar rondas con sort=-created_at → orden correcto
8. Metrics de ronda sin ventas → capital_invested=0, recovered=0
9. Metrics de ronda parcialmente recuperada → porcentaje correcto
10. Recalcular ronda inexistente → 404

Para cada test, nombre descriptivo: test_<behavior>_<condition>.

Sigue el patrón de tests/test_commerce.py.
```

## Paso 6: Coverage report

```bash
venv/bin/pytest tests/test_rounds_unit.py tests/test_rounds_integration.py --cov=app.modules.commerce.rounds --cov-report=term-missing -q
```

**Output típico**:
```
Name                                          Stmts   Miss  Cover   Missing
---------------------------------------------------------------------------
app/modules/commerce/rounds/__init__.py           2      0   100%
app/modules/commerce/rounds/constants.py          5      0   100%
app/modules/commerce/rounds/models.py            45      3    93%   42-44
app/modules/commerce/rounds/repository.py        38      8    79%   55-62
app/modules/commerce/rounds/routers.py           52      5    90%   78-82
app/modules/commerce/rounds/schemas.py           28      0   100%
app/modules/commerce/rounds/service.py           85      4    95%   120-123
---------------------------------------------------------------------------
TOTAL                                           255     20    92%
```

## Paso 7: Identificar gaps (modo Ask)

Si coverage < 80% en líneas críticas, identifica qué falta.

**Prompt**:
```
Coverage report de rounds module:
<pegar output del paso 6>

Las líneas miss en repository.py 55-62 y routers.py 78-82 no están cubiertas.

Lee esas líneas y dime:
1. Qué comportamiento no está cubierto
2. Qué test agregar para cubrirlo
3. Si vale la pena cubrirlo o es código defensivo que no se ejecuta nunca

Para código muerto o defensivo: marcar con `# pragma: no cover` en vez de testear.
```

**Output**: lista de tests a agregar O pragmas para código no testeable.

## Anti-patterns

### Anti-pattern 1: "Escribe tests para este módulo"

```mermaid
graph LR
    A[Prompt: escribe tests] --> B[Agente genera 15 happy-path tests]
    B --> C[Todos pasan]
    C --> D[Coverage 40%]
    D --> E[Falsa sensación de seguridad]
    E --> F[Bug en producción 2 semanas después]
```

**Fix**: Pasa 1 y 2 siempre. Identifica comportamientos antes de escribir.

### Anti-pattern 2: 100% coverage como meta

100% coverage NO significa buena calidad de tests. Significa que cada línea se ejecutó al menos una vez. No que se probó correctamente.

**Fix**: meta realista es 80-90% en líneas críticas. 100% en service layer. 60-70% en routers (mucho boilerplate).

### Anti-pattern 3: Tests que mockean demasiado

```python
# Malo: mockea tanto que no prueba nada
def test_create_round(mock_repo, mock_service):
    mock_service.create.return_value = Round(...)
    response = client.post("/api/commerce/rounds", json={...})
    assert response.status_code == 201
    # No probó DB, no probó validation, no probó nada real
```

**Fix**: en integration tests, NO mockees. Usa DB real (in-memory). En unit tests, mockea solo la capa inmediatamente inferior.

### Anti-pattern 4: Tests frágiles

```python
# Malo: test rompe si cambias cualquier cosa
def test_get_rounds_returns_exact_json(client, auth_headers):
    response = client.get("/api/commerce/rounds", headers=auth_headers)
    assert response.json() == {
        "id": "abc123",
        "name": "Round 1",
        "capital_invested": 1000.00,  # rompe si cambias formato
        "created_at": "2026-12-04T10:00:00Z",  # rompe si cambias tz
        ...
    }
```

**Fix**: testea propiedades, no representación exacta:
```python
def test_get_rounds_returns_expected_fields(client, auth_headers):
    response = client.get("/api/commerce/rounds", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert "id" in data
    assert "name" in data
    assert "capital_invested" in data
    assert isinstance(data["capital_invested"], (int, float))
```

## Pirámide de tests para FastAPI

```mermaid
graph TB
    A[E2E Tests - 5%<br/>Tests completos con DB real PostgreSQL<br/>Slow: 5-10s each<br/>Ej: flujo completo de venta]
    B[Integration Tests - 25%<br/>Router + Service + Repo + SQLite in-memory<br/>Medium: 500ms-1s each<br/>Ej: POST /api/commerce/rounds]
    C[Unit Tests - 70%<br/>Service layer con mocks<br/>Fast: <100ms each<br/>Ej: recalculate_round logic]

    A --> B
    B --> C
```

**Distribución típica saludable**:
- 70% unitarios
- 25% integración
- 5% E2E

Si tienes 50% integración y 50% E2E, tus tests son lentos y frágiles.

## Convenciones para tests en Uyuni

1. **Nombre del archivo**: `tests/test_<module>.py` o `tests/<module>/test_<feature>.py`
2. **Nombre del test**: `test_<behavior>_<condition>` (ej: `test_recalculate_round_with_no_batches_returns_zero_capital`)
3. **Estructura AAA**:
   ```python
   def test_xxx():
       # Arrange
       ...
       # Act
       ...
       # Assert
       ...
   ```
4. **Una aserción conceptual por test**. Si necesitas 10 asserts, probablemente son 10 tests.
5. **Fixtures en conftest.py** para reuse: `db_session`, `auth_headers`, `test_user`, `test_product`.

## Siguiente caso

Continúa con [**13-iteration-and-evolution.md**](13-iteration-and-evolution.md) para gestión de iteración y deuda técnica.
