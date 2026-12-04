# 07 — Caso: resolución de bugs

> Los bugs son donde la IA más brilla y más falla. Brilla cuando la usas para aislar el problema. Falla cuando la usas para "arreglar todo de una".

## Escenario

Reporte: "Cuando vendo un producto con pago QR, el margen calculado en `commerce_sale.net_margin` es negativo aunque el precio esté por encima del mínimo."

## Por qué este caso es tricky

El agente frente a un bug tiene 2 modos:
1. **Modo scattergun**: cambia 5 archivos hoping que algo arregle el síntoma. Crea 2 bugs nuevos.
2. **Modo over-confident**: "ya sé qué es", hace un cambio, no prueba, declara resuelto.

Tu trabajo es forzar el modo **investigación metódica**.

## Workflow

```mermaid
flowchart TD
    A[1. Reproducir] --> B{¿Reproducible?}
    B -- No --> C[Pedir más info al reporter]
    C --> A
    B -- Sí --> D[2. Aislar: mínimo repro]
    D --> E[3. Diagnóstico: pregunta por qué]
    E --> F{¿Causa clara?}
    F -- No --> G[Subagente investigador]
    G --> E
    F -- Sí --> H[4. Fix mínimo]
    H --> I[5. Test de regresión]
    I --> J{¿Pasa?}
    J -- Sí --> K[6. Verificar no rompe otros tests]
    K --> L[Commit]
    J -- No --> H
```

## Paso 1: Reproducir (modo Ask)

**Antes de tocar código**: necesitas un caso reproducible. Si no puedes reproducir, no puedes verificar el fix.

**Prompt**:
```
Hay un bug: al vender un producto con payment_method='QR', el net_margin sale negativo aunque el precio >= minimum_price.

Antes de tocar código, ayúdame a reproducirlo:

1. Lee app/modules/commerce/sales/service.py función create_sale
2. Lee app/modules/commerce/sales/models.py (campo net_margin, payment_method)
3. Identifica el flujo exacto: input → cálculo → output
4. Propón un script Python que cree una venta de prueba con QR y muestre el net_margin resultante

No escribas el fix todavía. Solo el repro script.
```

**Output esperado**: un script que puedes correr con `venv/bin/python scripts/repro_qr_margin_bug.py` y que muestra el bug.

**Si no puedes reproducir**: vuelve al reporter y pide datos (request exacta, response exacta, datos del producto, etc.). No trabajes con descripciones vagas.

## Paso 2: Aislar (modo Ask, mismo chat)

Una vez reproducido, aísla. El agente debe encontrar la línea exacta donde el cálculo se rompe.

**Prompt**:
```
Corrí el script y confirmo: net_margin sale -2.50 cuando debería salir +5.00.

Ahora aísla el problema. Necesito saber exactamente:
1. En qué línea de create_sale se calcula net_margin
2. Qué valores tienen las variables involucradas en ese cálculo (sale_price, cost_price, commission, etc.)
3. Cuál es la diferencia entre payment_method='QR' y payment_method='CASH' en el flujo

Agrega prints o usa el debugger para mostrar los valores. Dame el script modificado para correr.
```

**Output esperado**: script con logs que muestran los valores intermedios. Corre el script, mira los valores.

## Paso 3: Diagnóstico (modo Ask)

Con los valores aislados, ahora sí pregunta por qué.

**Prompt**:
```
Los valores que veo son:
- sale_price = 100
- cost_price = 80
- commission = 22.50  ← esto parece ser el problema, debería ser 2.00 (2% de 100)
- net_margin = 100 - 80 - 22.50 = -2.50

El bug está en el cálculo de commission. Encuentra la línea exacta donde se calcula y dime por qué da 22.50 en vez de 2.00.

Sospecho que es un bug de porcentaje (22.5% en vez de 2%). Verifícalo contra el código y contra los tests existentes en tests/test_commerce.py.
```

**Por qué funciona**:
- Le das los valores exactos (no "está mal")
- Le das tu hipótesis (22.5% vs 2%)
- Le pides que verifique contra tests existentes (no invente)

El agente debería encontrar algo como:
```python
commission = sale_price * (commission_rate / 100)  # Bug: si commission_rate=2.0 y sale_price=100
                                                    # aquí da 2.00 OK
                                                    # pero si commission_rate=22.5 (mal guardado en DB)
                                                    # da 22.50
```

O alternativamente:
```python
commission = sale_price * commission_rate  # Bug: debería ser /100
```

## Paso 4: Fix mínimo (modo Code)

**Crítico**: haz el cambio MÍNIMO posible. No refactorices "ya que estamos".

**Prompt**:
```
El bug está en app/modules/commerce/sales/service.py línea 142:
commission = sale_price * commission_rate

Debería ser:
commission = sale_price * (commission_rate / 100)

Porque commission_rate está guardado como 2.0 (representando 2%), no 0.02.

Haz SOLO ese cambio. No toques nada más. No refactorices la función. No agregues comments.
```

**Por qué funciona**:
- Le dices exactamente la línea y el cambio
- Le prohibes "mejoras" que crearían diff más grande
- Diff pequeño = fácil de revisar

## Paso 5: Test de regresión (modo Code)

**Antes de cerrar**, agrega un test que reproduzca el bug y verifique el fix.

**Prompt**:
```
Agrega un test en tests/test_commerce.py que cubra este bug:

- Crea un producto con cost_price=80, published_price=100
- Crea una venta con payment_method='QR' (commission_rate=2.0)
- Verifica que net_margin == 18.00 (100 - 80 - 2.00)

El test debe FALLAR si revertimos el fix. Nómbralo test_qr_sale_calculates_commission_correctly.
```

**Crítico**: el test debe fallar sin el fix. Si no falla sin el fix, no prueba nada.

## Paso 6: Verificar (modo Agent o bash directo)

Corre TODOS los tests, no solo el nuevo:

```bash
venv/bin/pytest tests/test_commerce.py -q --tb=short --disable-warnings
```

Si todo pasa, también corre la suite completa:

```bash
venv/bin/pytest -q --tb=short --disable-warnings
```

Si algo se rompe, el fix tuvo side effects. Vuelve al Paso 4.

## Paso 7: Commit

```bash
git add app/modules/commerce/sales/service.py tests/test_commerce.py
git commit -m "fix(commerce): QR commission calculated as percentage not decimal

commission_rate is stored as 2.0 (meaning 2%), not 0.02.
Previous code multiplied directly: sale_price * commission_rate = 100 * 2.0 = 200
Now: sale_price * (commission_rate / 100) = 100 * 0.02 = 2.00

Adds regression test test_qr_sale_calculates_commission_correctly."
```

## Anti-patterns

### Anti-pattern 1: "Arregla este bug" sin repro

```mermaid
graph LR
    A[Prompt: arregla bug de margen] --> B[Agente lee 5 archivos]
    B --> C[Cambia 3 cosas hoping]
    C --> D[Tests pasan por casualidad]
    D --> E[Bug real no arreglado]
    E --> F[Nuevo bug introducido]
```

**Fix**: SIEMPRE reproducible primero. Si no puedes reproducir, no puedes saber si lo arreglaste.

### Anti-pattern 2: "Mientras estás ahí, refactoriza"

```mermaid
graph LR
    A[Prompt: arregla bug Y refactoriza service.py] --> B[Agente hace 8 cambios]
    B --> C[Diff de 200 líneas]
    C --> D[Code review imposible]
    D --> E[Merge con bug nuevo escondido]
```

**Fix**: un PR = un cambio. Bug fix o refactor, no ambos.

### Anti-pattern 3: Confianza sin verificación

> "El agente dijo que lo arregló. Lo mergeo."

No. El agente miente (alucina) o se equivoca. SIEMPRE corre los tests tú mismo.

**Fix**: el prompt del Paso 6 explícito. Y tú corres el comando en tu terminal, no confíes en que el agente lo corrió bien.

### Anti-pattern 4: Fix sin test de regresión

Si no agregas test, el bug vuelve en 3 meses.

**Fix**: el Paso 5 es obligatorio. No optional.

## Variaciones

### Bug no reproducible

Si después de 30 min no logras reproducir:

1. Pide logs al reporter (request, response, user agent, timestamp).
2. Pregunta si es ambiente específico (prod vs dev, navegador X, etc.).
3. Considera que sea data-dependent (ej: solo pasa con un producto específico que tenga un campo raro).
4. Si aún no, agrega logging temporal al endpoint, deploya, espera que el reporter reproduzca.

### Bug intermitente

Los bugs intermitentes suelen ser:
- Race conditions
- State leakage entre tests
- Caching
- Timezones

Para race conditions, pídele al agente:
```
Este bug es intermitente. Sospecho race condition. Revisa el código por:
- Operaciones no atómicas
- Sessions compartidas
- Cache invalidation incorrecta
- Side effects en hooks de SQLAlchemy
```

### Bug en producción que no aparece en dev

Clásico. La causa típica es data volume o data shape. Pídele al agente:
```
Este bug solo pasa en producción. Sospecho que es data-volume related.
Revisa el código por:
- N+1 queries (funciona con 10 records, explota con 1000)
- Paginación incorrecta
- Queries sin LIMIT
- Order no determinístico
```

## Siguiente caso

Continúa con [**08-case-architectural-work.md**](08-case-architectural-work.md) para ver cómo abordar decisiones de arquitectura con subagentes.
