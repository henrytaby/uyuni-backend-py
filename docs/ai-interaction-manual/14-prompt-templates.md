# 14 — Plantillas de prompts reutilizables

> Copia, pega, adapta. Cada plantilla está probada y optimizada para minimizar tokens.

## Cómo usar este archivo

1. Encuentra la plantilla por categoría.
2. Copia el bloque de código.
3. Reemplaza `<...>` con tu contexto.
4. Pega en tu tool (Kilo Code, Claude Code, etc.).

## Plantillas de exploración (modo Ask)

### Explorar módulo desconocido

```
Lee estos archivos del módulo `<module_path>`:
- <file1>
- <file2>
- <file3>

Sin escribir código todavía, dime:
1. Qué endpoints expone (método + path + descripción 1 línea)
2. Qué reglas de negocio se aplican en el service
3. Qué queries no triviales hay en el repository
4. Qué modelos y campos clave hay (solo los importantes)
5. Qué dependencias externas tiene

Sé conciso.
```

### Entender un flujo completo

```
Explícame el flujo de <feature_name> en este proyecto.

Lee:
- <file_involved_1>
- <file_involved_2>
- <file_involved_3>

Traza el flujo desde el endpoint HTTP hasta la modificación de DB:
1. Request llega a: <router:función>
2. Service llamado: <service:función>
3. Repository hace: <queries>
4. Side effects: <audit, events, cache>
5. Response: <schema>

Incluye un sequence diagram en mermaid.
```

### Onboarding a proyecto conocido

```
Hace <tiempo> que no toco este repo. Dame onboarding:

1. Lee AGENTS.md, .agents/README.md, .agents/memory/progress.md
2. Resume: qué hace el proyecto, en qué estado está, qué se hizo último
3. Lista los 5 módulos principales y su rol
4. Lista los 3 issues pendientes más importantes
5. ¿Hay deuda técnica documentada?

Sé conciso.
```

## Plantillas de implementación (modo Code)

### Fix puntual en archivo específico

```
En `<file_path>`, función `<function_name>`:

<descripción del bug o mejora>

Cambio:
ANTES: <código actual>
DESPUÉS: <código nuevo>

No toques nada más. Después corre:
venv/bin/pytest <test_file> -q --tb=short --disable-warnings
```

### Agregar función siguiendo patrón existente

```
En `<file_path>`, agrega función `<new_function_name>` que <descripción>.

Sigue el patrón de `<existing_function_in_same_file>` (líneas X-Y).

Firma: `<def new_function(args) -> ReturnType>`

No toques nada más. Agrega test en <test_file>.
```

### Agregar endpoint CRUD completo

```
Agrega endpoint `<METHOD> <path>` al módulo `<module>`:

Sigue el patrón de `<reference_endpoint>` en `<reference_file>`.

Necesita:
- Función en router: `<router_func>`
- Método en service: `<service_method>`
- Método en repository: `<repo_method>` (usa BaseRepository si es CRUD simple)
- Schema de request: `<RequestSchema>`
- Schema de response: `<ResponseSchema>`

Permisos: `<rbac_module>:<action>`
Filtros: usa Unified Filtering de app/core/filters.py

Agrega test en `<test_file>` cubriendo: happy path, 404, 403, 400.
```

## Plantillas de implementación (modo Agent)

### Feature nuevo multi-archivo

```
Implementa feature: <feature_description>

Archivos a crear:
- <file1>: <descripción>
- <file2>: <descripción>

Archivos a modificar:
- <existing_file1>: <qué cambiar>
- <existing_file2>: <qué cambiar>

Sigue el patrón de <reference_module>.

Restricciones:
- Usa venv/bin/ para todo
- Tablas en singular naming
- Hereda de BaseRepository
- RBAC con scope_all=False
- Unified Filtering en list endpoints
- Test con SQLite in-memory

Al final corre:
venv/bin/pytest <test_files> -q --tb=short --disable-warnings
venv/bin/ruff check --fix <files>
venv/bin/ruff format <files>
venv/bin/mypy <files> --ignore-missing-imports

Reporta: tests pasando, archivos creados, archivos modificados.
```

### Migración Alembic

```
Genera migración Alembic para <descripción del cambio>.

Pasos:
1. Verifica que los modelos están importados en alembic/env.py
2. Corre: venv/bin/alembic revision --autogenerate -m "<message>"
3. Abre el archivo generado en alembic/versions/
4. Verifica:
   - Nombres de tablas en singular
   - FKs correctas
   - Índices en campos filtrados frecuentemente
   - No hay operaciones extra no pedidas
5. Corre: venv/bin/alembic upgrade head
6. Corre: venv/bin/pytest -q

Si tests fallan después de migración, repórtalo. NO hagas downgrade.
```

## Plantillas de revisión (modo Ask)

### Code review general

```
Revisa el módulo `<module_path>` por estas dimensiones:

1. Seguridad: input validation, SQL injection, secretos en código
2. Correctness: edge cases, manejo de errores, race conditions
3. Performance: N+1 queries, sync en async, caching faltante
4. Maintainability: funciones largas, duplicación, nombres
5. Test coverage: happy paths vs edge cases, mocks, authz

Para cada issue:
- Dimensión
- Severidad: CRÍTICO | MEDIO | BAJO
- Ubicación: archivo:línea
- Descripción
- Fix propuesto

NO propongas reescrituras completas. Solo fixes puntuales.
```

### Review de PR

```
Revisa los cambios en este diff:
<pegar diff o .patch>

Aplica las 5 dimensiones de revisión (seguridad, correctness, performance, maintainability, tests).
Concéntrate en lo que cambió, no en el código que no se modificó.

Para cada issue:
- Severidad
- Ubicación (archivo:línea del diff)
- Descripción
- Fix propuesto
```

### Auditoría OWASP

```
Audita <module> contra OWASP Top 10 (2025):

Categorías a revisar:
- A01 Broken Access Control
- A02 Cryptographic Failures
- A03 Injection
- A04 Insecure Design
- A05 Security Misconfiguration
- A07 Auth Failures
- A08 Integrity Failures
- A09 Logging Failures
- A10 SSRF

Para cada categoría:
- Si aplica: hallazgos con severidad, ubicación, vector, fix
- Si no aplica: "N/A" con 1 línea de justificación

Lee: <archivos relevantes>
```

## Plantillas de subagente

### Subagente architect: análisis

```
@.agents/memory/techContext.md @.agents/memory/systemPatterns.md

Investiga <problema_arquitectónico>. Output con esta estructura:

## 1. Estado actual
- Tablas/relaciones clave
- Puntos donde se asume <assumption_actual>
- Código que impactaría

## 2. Opciones
Para cada opción (<opcion1>, <opcion2>, <opcion3>):
- Pros
- Contras
- Impacto (archivos, migraciones)
- Costo operativo
- Compatibilidad con <stack_actual>

## 3. Recomendación
- Qué opción
- Por qué
- Riesgos
- Prerequisites

## 4. Plan de implementación
- Fase 1: ...
- Fase 2: ...
- Fase 3: ...

Cita archivos y líneas específicas.
```

### Subagente architect: ADR

```
Basado en la recomendación de <tema>, redacta un ADR:

Formato:
- Status: Proposed
- Date: YYYY-MM-DD
- Contexto (2-3 párrafos)
- Decisión (1-2 párrafos)
- Alternativas consideradas (con pros/contras)
- Consecuencias (positivas, negativas, neutras)
- Plan de implementación (fases)
- Métricas de éxito

Guárdalo en docs/adrs/ADR-NNN-<slug>.md
```

### Subagente investigador: localizar bug

```
Investiga dónde está el bug "<descripción del síntoma>".

Lee todos los archivos relevantes en <module>.
Devuelve:
1. Archivo y línea exacta donde está el bug
2. Explicación de por qué ocurre
3. Fix mínimo propuesto (sin aplicarlo)
4. Test de regresión propuesto

NO escribas código. Solo diagnosis.
```

## Plantillas de test (modo Code)

### Tests unitarios

```
Crea <test_file> con tests unitarios para <module>/service.py.

Patrón:
- Mockea repository con MagicMock
- Testea lógica de service sin DB
- Una función = 2-5 tests (happy path + edge cases)

Funciones a cubrir:
- <func1>: <comportamientos a testear>
- <func2>: <comportamientos a testear>

Sigue el patrón de <reference_test_file>.
```

### Tests de integración

```
Crea <test_file> con tests de integración para endpoints de <module>.

Patrón:
- TestClient de FastAPI
- DB SQLite in-memory (fixture db_session)
- Auth headers de fixture auth_headers

Endpoints a cubrir:
- <endpoint1>: happy path, 404, 403, 400
- <endpoint2>: happy path, 404, 403, 400

Sigue el patrón de <reference_test_file>.
```

### Tests edge case

```
Agrega tests edge case a <test_file>:

1. <edge_case_1> → <comportamiento esperado>
2. <edge_case_2> → <comportamiento esperado>
...

Para cada test, nombre: test_<behavior>_<condition>.
```

## Plantillas de documentación (modo Code)

### Documentar módulo

```
Genera `docs/<module>/NN_NAME.md` con esta estructura:

# <Module> Module

## Overview
<2-3 párrafos>

## Architecture
<diagrama mermaid de capas>

## Endpoints
<tabla: método, path, descripción, permisos, side effects>

## Business Rules
<lista numerada con archivo:función de cada regla>

## Data Model
<tabla de campos clave>

## Dependencies
<lista>

## Examples
<2-3 ejemplos curl con respuestas>

No inventes. Si algo no está claro, escribe "TODO: clarify".
```

### ADR

```
Redacta ADR-NNN: <título>

Status: Proposed
Date: YYYY-MM-DD

## Contexto
<2-3 párrafos>

## Decisión
<1-2 párrafos>

## Alternativas
### Alt A: <nombre>
- Pros:
- Contras:
- Por qué no:

### Alt B: <nombre>
- Pros:
- Contras:
- Por qué no:

## Consecuencias
Positivas:
- ...
Negativas:
- ...

## Plan
- Fase 1: ...
- Fase 2: ...

## Métricas
- ...

Guarda en docs/adrs/ADR-NNN-<slug>.md
```

## Plantillas de optimización

### Diagnóstico de performance

```
El endpoint <endpoint> tarda <X>ms con <N> registros.

Identifica el cuello. Para cada capa:
- Router: tiempo total
- Service: tiempo de lógica
- Repository: tiempo de query
- Serialization: tiempo de Pydantic

Agrega logging temporal de timing. NO es commit.

Después corre:
venv/bin/python <benchmark_script>

Dame los números.
```

### Fix N+1

```
Fix N+1 en <file:line>.

Cambia la query para usar selectinload en las relaciones que <Schema> necesita:

ANTES:
<código actual>

DESPUÉS:
from sqlalchemy.orm import selectinload
<código nuevo con options>

No toques nada más. Corre benchmark después.
```

## Plantillas de mantenimiento

### Revisión mensual de deuda técnica

```
@docs/tech-debt/

Resume todos los archivos de tech debt. Para cada issue:
- ID, Módulo, Severidad, Descripción 1 línea, Estimación

Agrupa por:
1. CRÍTICOS pendientes > 3 meses
2. MEDIO pendientes > 6 meses
3. Nuevos BAJO

Recomienda cuáles atacar este mes.
```

### Auto-auditoría de .agents/

```
@.agents/README.md @AGENTS.md

Audita .agents/:

1. ¿Qué se carga siempre vs on-demand?
2. ¿Cuántos tokens aproximados se cargan siempre?
3. ¿Hay archivos en .agents/memory/ irrelevantes?
4. ¿Hay skills no usados?
5. ¿Hay personas redundantes?

Recomienda cambios para reducir contexto estático.
```

## Convenciones de las plantillas

- `<angle_brackets>` = placeholder que DEBES reemplazar
- `[optional]` = opcional
- `|` = separator de opciones
- Líneas con `#` en código son comentarios para ti, no para el agente

## Siguiente caso

Continúa con [**15-anti-patterns.md**](15-anti-patterns.md) para ver qué NO hacer.
