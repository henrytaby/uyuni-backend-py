# 05 — Caso: documentar un módulo completo

> Cómo usar IA para generar documentación técnica de un módulo existente, sin que el agente invente cosas ni se pierda en detalles irrelevantes.

## Escenario

Quieres documentar el módulo `app/modules/commerce/products/` en `docs/commerce/`. El módulo tiene: `routers.py`, `service.py`, `repository.py`, `models.py`, `schemas.py`. Quieres producir documentación útil para que un dev nuevo entienda el módulo sin leer todo el código.

## Por qué este caso es tricky

Documentar tiene 3 trampas:

1. **El agente inventa**: si le pides "documenta el módulo products" sin más, va a alucinar comportamientos que no existen.
2. **El agente resume mal**: si le pasas los 5 archivos de golpe, resume en genéricos ("es un CRUD") sin capturar las reglas de negocio.
3. **El agente documenta lo obvio**: te escribe "la función `create_product` crea un producto" en vez de las reglas reales.

## Workflow

```mermaid
flowchart TD
    A[1. Ask: explorar módulo] --> B[2. Ask: identificar reglas<br/>de negocio clave]
    B --> C[3. Code: generar draft<br/>de docs]
    C --> D[4. Ask: validar draft<br/>contra código]
    D --> E{¿Coincide?}
    E -- Sí --> F[5. Cerrar y commit]
    E -- No --> G[Corregir y volver a D]
    G --> C
```

## Paso 1: Exploración (modo Ask)

**Objetivo**: que el agente lea el módulo y te diga qué encontró, antes de escribir nada.

**Prompt**:
```
Lee estos archivos del módulo commerce/products:
- app/modules/commerce/products/routers.py
- app/modules/commerce/products/service.py
- app/modules/commerce/products/repository.py
- app/modules/commerce/products/models.py
- app/modules/commerce/products/schemas.py

Sin escribir documentación todavía, dime:
1. Qué endpoints expone (método + path + descripción 1 línea)
2. Qué reglas de negocio se aplican en el service (validaciones, transformaciones, side effects)
3. Qué queries no triviales hay en el repository
4. Qué modelos y campos clave hay (sin listar todos los campos, solo los importantes)
5. Qué dependencias externas tiene (otros módulos, servicios, Cloudinary, etc.)

Sé conciso. Quiero entender el módulo, no un tratado.
```

**Por qué funciona**:
- Le das los archivos explícitamente (no pierde tiempo buscando)
- Le pides análisis, no prosa
- Le das estructura (5 preguntas numeradas)
- Le pides concisión (controla el output)

**Costo esperado**: ~10-15K tokens.

## Paso 2: Identificar reglas clave (modo Ask, mismo chat)

**Objetivo**: extraer las reglas de negocio no obvias que deben estar en la doc.

**Prompt**:
```
Ahora enfócate en las reglas de negocio que NO son evidentes del código. Por ejemplo:
- Validaciones implícitas (precio >= minimum_price, status transitions)
- Side effects (un producto vendido se marca automáticamente)
- Restricciones de permisos (RBAC)
- Interacciones con otros módulos (sales, batches, product_masters)

Lista las 5-10 reglas más importantes. Para cada una, escribe:
- Regla: <qué>
- Dónde: <archivo:función>
- Por qué: <motivo de negocio si es evidente>
```

**Por qué funciona**:
- Fuerza al agente a priorizar (5-10 reglas, no todas)
- Exige trazabilidad ("dónde") para que puedas verificar
- Separa "qué" de "por qué" para que detectes si el agente inventa el por qué

## Paso 3: Generar draft de docs (modo Code)

**Objetivo**: producir el archivo markdown en `docs/commerce/`.

**Prompt**:
```
Genera el archivo `docs/commerce/06_PRODUCTS_MODULE.md` con esta estructura:

# Products Module

## Overview
<2-3 párrafos sobre qué hace el módulo y su rol en commerce>

## Architecture
<diagrama mermaid de las capas: routers → service → repository → models>

## Endpoints
<tabla: método, path, descripción, permisos, side effects>

## Business Rules
<lista numerada de las reglas extraídas en el paso 2, con enlace al archivo:función>

## Data Model
<tabla de campos clave de commerce_product, sin listar todos los campos triviales (id, created_at, etc.)>

## Dependencies
<lista de otros módulos y servicios externos>

## Examples
<2-3 ejemplos de requests HTTP curl con respuestas esperadas>

No inventes comportamientos. Si algo no está claro del código, escribe "TODO: clarify" en vez de adivinar.
```

**Por qué funciona**:
- Estructura predefinida (el agente no decide qué incluir)
- Le pides que marque incertidumbre en vez de inventar
- Diagrama mermaid (visual, fácil de validar)

## Paso 4: Validar contra código (modo Ask, nuevo chat)

**Objetivo**: verificar que el draft no tiene invenciones.

**Importante**: abre chat NUEVO para esto. El chat anterior tiene el contexto "generador" que puede sesgar la validación.

**Prompt**:
```
Lee `docs/commerce/06_PRODUCTS_MODULE.md` y verifica cada afirmación contra el código real. Para cada afirmación que NO puedas verificar con el código, márcala así:

⚠️ UNVERIFIED: <afirmación>

Para cada afirmación verificada, déjala como está. Al final, lista todas las ⚠️ UNVERIFIED.

Sé escéptico. Si dice "el endpoint valida que el precio sea positivo" pero no ves esa validación en el código, márcala como UNVERIFIED.
```

**Por qué funciona**:
- Cambio de rol: el agente ahora es auditor, no autor
- Forzamos escepticismo activo
- El output es accionable: lista de cosas a corregir

## Paso 5: Corregir y cerrar

Vuelve al chat del Paso 3 (o abre uno nuevo con el draft cargado) y aplica las correcciones de la lista UNVERIFIED. Para cada una:

- Si es que el agente inventó: bórrala del doc.
- Si es que no la encontró pero tú sabes que es cierta: agrega referencia al código.
- Si es ambigua: marca "TODO: clarify" en el doc.

**Final**: corre `git add docs/commerce/06_PRODUCTS_MODULE.md && git commit -m "docs(commerce): add products module guide"`.

## Anti-patterns comunes

### Anti-pattern 1: "Documenta todo el módulo commerce de una vez"

```mermaid
graph LR
    A[Prompt: documenta commerce] --> B[Agente lee 30+ archivos]
    B --> C[Resume en genéricos]
    C --> D[Doc inútil: Products es un CRUD...]
    D --> E[Tokens: 80K+ quemados]
```

**Fix**: documenta módulo por módulo. Un módulo = un chat = un archivo de doc.

### Anti-pattern 2: Pedir doc sin dar estructura

**Malo**:
> "Documenta el módulo products"

El agente decide la estructura. Resultado: inconsistente con tus otras docs.

**Bueno**: da la estructura (como en el Paso 3). Tú decides el formato, el agente llena.

### Anti-pattern 3: Aceptar el primer draft sin validar

El agente va a inventar cosas. Siempre. La fase de validación (Paso 4) no es opcional.

## Variaciones

### Documentar una API entera

Si quieres documentar todos los endpoints del backend:

1. Genera un índice en `docs/API.md` con todos los módulos.
2. Documenta cada módulo en su propio archivo (siguiendo este caso).
3. El índice solo lista y enlaza.

No intentes "documenta toda la API" en un solo chat. Son 10+ chats distintos.

### Documentar un proceso de negocio

Para flujos como "venta atómica con control de precio":

1. **Ask**: identifica los archivos involucrados (router → service → repository → models → audit hooks).
2. **Ask**: traza el flujo paso a paso (sequence diagram en mermaid).
3. **Code**: escribe el doc con el diagrama + explicación de cada paso + reglas de negocio.

### Documentar decisiones arquitectónicas (ADR)

Para ADRs, sigue el caso [08-case-architectural-work.md](08-case-architectural-work.md).

## Checklist final

Antes de cerrar el chat, verifica:

- [ ] El archivo está en la ruta correcta (`docs/<module>/NN_NAME.md`).
- [ ] La numeración sigue el patrón de tus otras docs (01_, 02_, etc.).
- [ ] Todos los enlaces `archivo:función` apuntan a código que existe.
- [ ] No quedan `TODO: clarify` que pudiste resolver.
- [ ] El diagrama mermaid renderiza bien (verifícalo en VS Code o GitHub).
- [ ] Corriste `venv/bin/ruff check` y no se quejó de archivos `.md` (algunos linters revisan enlaces).

## Siguiente caso

Continúa con [**06-case-new-feature.md**](06-case-new-feature.md) para ver cómo construir un feature nuevo con IA.
