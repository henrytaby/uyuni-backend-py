# 09 — Caso: revisión de código existente

> Cómo usar IA para auditar código que ya escribiste (o que heredaste), sin que el agente te proponga reescribir todo.

## Escenario

Quieres revisar `app/modules/commerce/assistant/` (el copiloto IA). Es código que escribiste hace 3 meses con ayuda de IA. Tienes la sensación de que tiene bugs latentes y patrones inconsistentes. Quieres una revisión honesta antes de meterle más features.

## Por qué este caso es tricky

La revisión de código con IA tiene 2 modos de fallo:

1. **Modo purista**: el agente propone reescribir todo con "mejores patrones" que no encajan con tu código existente. El diff sería enorme y rompería tests.
2. **Modo conformista**: el agente dice "se ve bien" sin encontrar issues reales porque su contexto es demasiado pequeño.

Tu trabajo es forzar el modo **crítico constructivo**: encontrar issues reales, priorizarlos, y respetar el código existente.

## Workflow

```mermaid
flowchart TD
    A[1. Ask: inventario del módulo] --> B[2. Ask: revisión por dimensiones]
    B --> C[3. Tú priorizas issues]
    C --> D{¿Hay issues<br/>críticos?}
    D -- Sí --> E[4. Code: fix críticos uno por uno]
    D -- No --> F[5. Ask: documentar deuda técnica]
    E --> G[6. Commit con tests]
    F --> H[7. Cerrar y seguir]
    G --> H
```

## Paso 1: Inventario (modo Ask)

**Objetivo**: que el agente te dé un mapa del módulo antes de opinar.

**Prompt**:
```
Voy a revisar el módulo app/modules/commerce/assistant/. Antes de darme tu opinión, dame un inventario:

Lee todos los archivos del módulo y produce:
1. Árbol de dependencias (qué importa a qué)
2. Lista de funciones públicas (con firma y 1 línea de descripción)
3. Endpoints expuestos (método, path, descripción)
4. Dependencias externas (LLM providers, otros módulos, servicios)
5. Tests existentes en tests/test_commerce_assistant.py (cuáles, qué cubren)

No opines todavía. Solo datos.
```

**Por qué funciona**:
- Le pides datos antes de opinión (evita el modo "se ve bien")
- Le das estructura
- El inventario te sirve a ti también para entender qué tienes

## Paso 2: Revisión por dimensiones (modo Ask, mismo chat)

Ahora la revisión, pero estructurada por dimensiones. Esto evita el modo "reescribamos todo".

**Prompt**:
```
Ahora revisa el módulo por estas dimensiones, en orden. Para cada dimensión:
- Lista issues encontrados (si los hay) con: archivo:línea, descripción, severidad (CRÍTICO/MEDIO/BAJO)
- Si no hay issues, di "Sin issues"
- NO propongas reescrituras completas. Solo fixes puntuales.

## Dimensión 1: Seguridad
- Input validation (¿se valida lo que llega a los endpoints?)
- SQL injection (¿queries construidas con f-strings?)
- LLM injection (¿se sanitiza lo que se manda al LLM?)
- Secretos en código (¿hay API keys hardcodeadas?)
- Rate limiting (¿hay protección contra abuso del endpoint /chat?)

## Dimensión 2: Correctness
- Edge cases no cubiertos (empty inputs, None, etc.)
- Manejo de errores del LLM provider (¿qué pasa si Groq cae?)
- Race conditions en estado compartido
- Bugs de lógica (comparaciones incorrectas, off-by-one, etc.)

## Dimensión 3: Performance
- N+1 queries
- Operaciones síncronas bloqueantes en async
- Caching faltante (¿se recomputa lo mismo en cada request?)
- Llamadas innecesarias al LLM (¿se podría cachear respuesta?)

## Dimensión 4: Maintainability
- Funciones largas (>50 líneas)
- Duplicación de código
- Nombres poco claros
- Comentarios obvios o muertos
- Falta de type hints

## Dimensión 5: Test coverage
- Happy paths vs edge cases
- Mocks del LLM (¿se testea con LLM real o mockeado?)
- Tests de autorización (¿se prueba que un user no auth no acceda?)

Sé brutalmente honesto pero concrete. No "podría ser mejor". "Es así, está en línea X, el problema es Y".
```

**Por qué funciona**:
- 5 dimensiones force structure
- Severidad CRÍTICO/MEDIO/BAJO te permite priorizar
- Prohíbes reescrituras (mantienes el diff acotado)
- "Sé brutalmente honesto" saca al agente del modo conformista

**Costo**: ~20-30K tokens. Vale la pena.

## Paso 3: Tú priorizas

El output será una lista de 15-40 issues. NO los arregles todos. Clasifica:

```mermaid
quadrantChart
    title Priorización de issues
    x-axis "Bajo esfuerzo" --> "Alto esfuerzo"
    y-axis "Bajo impacto" --> "Alto impacto"
    quadrant-1 "Hacer ya (alto impacto, bajo esfuerzo)"
    quadrant-2 "Planificar (alto impacto, alto esfuerzo)"
    quadrant-3 "Ignorar (bajo impacto, bajo esfuerzo)"
    quadrant-4 "Deuda técnica (bajo impacto, alto esfuerzo)"
```

Típicamente:
- **Hacer ya**: bugs de correctness, secretos hardcodeados, N+1 obvios
- **Planificar**: refactor de arquitectura, nuevo patrón de tests
- **Ignorar**: estilo de nombres, comentarios muertos
- **Deuda técnica**: refactor que no cambia comportamiento

## Paso 4: Fix críticos (modo Code, un chat por fix)

Para cada issue "Hacer ya", abre chat nuevo. Un fix = un chat.

**Ejemplo**:
```
En app/modules/commerce/assistant/service.py línea 47, el issue es:
"No se valida que extract_search_terms reciba un string no vacío. Si user_query es '', la función itera sobre '' y devuelve []"

Fix: agrega validación al inicio de extract_search_terms:
if not user_query or not user_query.strip():
    return []

No toques nada más. Después agrega test en tests/test_commerce_assistant.py que cubra el caso empty string.
```

**Por qué funciona**:
- Un issue = un chat = un commit
- Diff mínimo, fácil de revisar
- Test nuevo cubre el caso

## Paso 5: Documentar deuda técnica (modo Ask)

Para issues "Planificar" y "Deuda técnica", no los arregles ahora. Documéntalos.

**Prompt** (chat nuevo):
```
Genera el archivo docs/tech-debt/assistant-module-2026-12.md con esta estructura:

# Tech Debt: Assistant Module

**Fecha revisión**: 2026-12-04
**Revisor**: <nombre>
**Módulo**: app/modules/commerce/assistant/

## Issues Pendientes

Para cada issue (lista abajo):
- ID: TD-001
- Severidad: MEDIO
- Dimensión: Performance
- Descripción: ...
- Ubicación: archivo:línea
- Propuesta de fix (alto nivel): ...
- Estimación: <horas o días>

## Issues Resueltos en Esta Revisión

- (lista de los que arreglaste en el Paso 4)

## Próxima Revisión Sugerida
<fecha o condición>

Lista de issues a documentar:
<pegar los issues MEDIO/BAJO que no arreglaste>
```

**Output**: un archivo que vive en tu repo y que puedes revisar en 3-6 meses.

## Paso 6: Commit

Cada fix del Paso 4 = un commit:

```bash
git add app/modules/commerce/assistant/service.py tests/test_commerce_assistant.py
git commit -m "fix(assistant): validate empty user_query in extract_search_terms

Returns [] early when user_query is empty or whitespace.
Adds test case for empty input.
Identified in code review 2026-12-04."
```

Y un commit final para la doc de deuda técnica:

```bash
git add docs/tech-debt/assistant-module-2026-12.md
git commit -m "docs(tech-debt): assistant module review 2026-12-04"
```

## Anti-patterns

### Anti-pattern 1: "Revisa y arregla todo"

```mermaid
graph LR
    A[Prompt: revisa y arregla todo] --> B[Agente hace 15 cambios]
    B --> C[Diff de 500 líneas]
    C --> D[Code review imposible]
    D --> E[Tests se rompen por副作用]
```

**Fix**: revisión y fix son pasos separados. Revisar en un chat, fix en otro, un fix por chat.

### Anti-pattern 2: Aceptar el review sin verificar

El agente va a reportar issues que **no existen** a veces (alucinaciones de "this could be a problem"). Si arreglas issues alucinados, rompes código funcional.

**Fix**: para cada issue CRÍTICO, abre el archivo tú mismo y verifica. Si no puedes verificarlo, no lo arregles.

### Anti-pattern 3: No documentar deuda técnica

Si solo arreglas los críticos y olvidas los medianos, en 6 meses nadie sabe qué issues conocidos tienes.

**Fix**: el Paso 5 es obligatorio. Deuda técnica no documentada = deuda técnica invisible.

### Anti-pattern 4: Pedir "mejores prácticas"

> "Revisa este módulo y dime cómo mejorarlo con mejores prácticas"

El agente va a proponer: usar DI containers, agregar CQRS, separar en microservices, usar Event Sourcing. Ninguno aplica a tu realidad. Va a ser ruido.

**Fix**: sé específico sobre qué dimensiones revisar. Las 5 dimensiones del Paso 2 son concretas y acotadas.

## Variaciones

### Review de PR

Si estás revisando un PR de un colega (o del agente en otro chat):

```
Revisa los cambios en este diff:
<pegar diff o dar archivo .patch>

Aplica las 5 dimensiones de revisión. Concéntrate en lo que cambió, no en el código que no se modificó.
```

### Review de seguridad específica

Si la revisión es security-focused, ve a [10-case-security-audit.md](10-case-security-audit.md) en vez de este caso.

### Review antes de refactor mayor

Antes de refactorizar un módulo grande:

1. Haz este caso completo (inventario + revisión + tech debt doc).
2. Tienes un mapa de issues conocidos.
3. Ahora sí planifica el refactor con el subagente architect (caso 08) sabiendo qué arreglar y qué preservar.

## Siguiente caso

Continúa con [**10-case-security-audit.md**](10-case-security-audit.md) para una auditoría de seguridad enfocada.
