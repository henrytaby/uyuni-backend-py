# 08 — Caso: trabajo arquitectónico con subagentes

> Las decisiones arquitectónicas son donde los subagentes brillan. Aquí muestro cómo usar el subagente `architect` y cuándo NO usarlo.

## Escenario

Estás considerando migrar Uyuni Backend de single-tenant a multi-tenant. Tienes 19 tablas, RBAC existente, y un dashboard de clientes. La decisión impacta: schemas, migrations, auth, audit, costos de despliegue. No puedes equivocarte.

## Por qué este caso necesita subagente

Una tarea arquitectónica tiene 3 características que la hacen ideal para delegar:

1. **Read-heavy**: necesita leer muchos archivos (modelos, migrations, routers, configs) para entender el estado actual.
2. **Síntesis**: el output es un documento de análisis, no código.
3. **Especialización**: requiere patrones (schema-per-tenant, row-level security, discriminator column) que el agente general conoce pero no domina.

```mermaid
graph LR
    A[Agente principal<br/>contexto: 5K] --> B[Subagente architect<br/>contexto: 0K]
    B --> C[Lee 15-20 archivos<br/>contexto crece a 30K]
    C --> D[Razona y sintetiza]
    D --> E[Devuelve resumen<br/>~2K tokens]
    E --> A
    A --> F[Tú recibes<br/>recomendación + plan]
    
    style B fill:#fff3cd
    style E fill:#d4edda
```

**Ahorro neto**: el agente principal se queda en ~7K tokens en vez de 35K+ si hubiera leído todo él mismo.

## Workflow

```mermaid
flowchart TD
    A[1. Ask: define el problema] --> B[2. Subagente architect: investiga]
    B --> C[3. Tú revisas el output]
    C --> D{¿Suficiente?}
    D -- No, falta info --> E[Pide detalle adicional]
    E --> B
    D -- Sí --> F[4. Subagente architect: propuesta de ADR]
    F --> G[5. Tú decides]
    G --> H[6. Code: aplica el primer paso del plan]
```

## Paso 1: Definir el problema (modo Ask)

**Crítico**: si no defines bien el problema, el subagente va a divagar.

**Prompt**:
```
Voy a usar el subagente architect para una decisión de multi-tenancy. Antes de invocarlo, necesito definirle el problema bien.

Mi contexto:
- Proyecto: Uyuni Backend (FastAPI + SQLModel + PostgreSQL)
- 19 tablas en singular naming
- RBAC existente con user → role → role_module
- Audit logging (CDC) en audit_log
- Cloudinary para imágenes
- Frontend Angular + PWA React
- Deploy: Render (VPS), Neon PostgreSQL

Pregunta arquitectónica: ¿debo migrar a multi-tenant? Si sí, ¿qué patrón (schema-per-tenant, row-level con tenant_id, discriminator column)?

Restricciones:
- No puedo romper el frontend existente
- Necesito mantener el RBAC actual
- Audit debe seguir funcionando
- Costo de DB neon.tech es factor

Dame 1 párrafo que pueda usar como prompt inicial para el subagente architect. Que sea específico y accionable.
```

**Output esperado**: un párrafo que tú vas a usar en el Paso 2.

## Paso 2: Invocar subagente architect (modo Agent con subagente)

**Cómo invocarlo en Kilo Code / Roo Code / OpenCode**: cada tool tiene su forma. Típicamente:
- Kilo Code: selecciona "Architect" en el dropdown de modo, o usa `@architect` en el mensaje
- Claude Code: usa la tool `Task` con `subagent_type: "Plan"` o similar
- OpenCode: comando `:architect`

**Prompt para el subagente**:
```
@.agents/memory/techContext.md @.agents/memory/systemPatterns.md

<pegar el párrafo del Paso 1>

Investiga el código actual y produce un análisis con esta estructura:

## 1. Estado actual (single-tenant)
- Tablas y relaciones clave (sin listar todas, solo las críticas para multi-tenancy)
- Cómo se identifica al "dueño" de un registro actualmente (¿hay created_by_id? ¿scope_all?)
- Puntos donde se asume single-tenancy implícitamente

## 2. Opciones de multi-tenancy
Para cada opción (schema-per-tenant, row-level con tenant_id, discriminator column):
- Pros
- Contras
- Impacto en migración (cuántas tablas toca)
- Impacto en queries (cambios en repository pattern)
- Costo operativo (DB instances, backups, etc.)
- Compatibilidad con Neon PostgreSQL

## 3. Recomendación
- Qué opción recomiendas
- Por qué
- Riesgos principales
- Prerequisites (qué hacer ANTES de empezar la migración)

## 4. Plan de migración (alto nivel)
- Fase 1: ...
- Fase 2: ...
- Fase 3: ...
- Estimación de impacto por fase (archivos tocados aprox.)

Sé concreto. Cita archivos y líneas específicas del código actual.
```

**Por qué funciona**:
- Carga explícitamente `techContext.md` y `systemPatterns.md` (necesita ese contexto)
- Estructura predefinida (4 secciones claras)
- Pide archivos y líneas específicas (evita genericidades)
- Pide pros/contras (evita sesgo hacia una opción)

**Costo**: ~30-50K tokens en el subagente. Solo ~7K en tu agente principal.

## Paso 3: Revisar el output

El subagente devuelve un documento. Léelo tú, no lo pases a otro agente.

**Checklist**:
- [ ] ¿Las afirmaciones sobre el código actual son correctas? (verifica 2-3 al azar)
- [ ] ¿Las opciones son las correctas o se saltó alguna?
- [ ] ¿Los pros/contras son honestos o sesgados?
- [ ] ¿La recomendación tiene fundamento o es "porque sí"?
- [ ] ¿El plan es realista o demasiado optimista?

Si algo no cuadra, vuelve al Paso 2 con feedback específico:

```
El análisis está bien pero:
1. No mencionaste la opción "tenant discriminator en una sola tabla con type column" — evalúala
2. El impacto en audit_log no quedó claro — detalla cómo migrar CDC con cada opción
3. La recomendación de schema-per-tenant no considera costo en Neon — calcúlalo
```

## Paso 4: Propuesta de ADR (subagente, mismo chat)

Si la recomendación es sólida, pídele al subagente que redacte el ADR:

```
Basado en la recomendación de schema-per-tenant, redacta un ADR siguiendo el formato de docs/nestjs-migration/15-ADRs.md (léelo para el formato).

ADR-001: Migración a multi-tenant con schema-per-tenant

Incluye:
- Contexto
- Decisión
- Alternativas consideradas
- Consecuencias (positivas y negativas)
- Plan de implementación (alto nivel)
- Métricas de éxito

Guárdalo en docs/adrs/ADR-001-multi-tenant.md
```

## Paso 5: Tú decides

El ADR es una propuesta. La decisión es tuya. Pregúntate:

1. ¿El plan encaja con mi roadmap real (no el ideal)?
2. ¿Tengo bandwidth para las fases 1-3 en las próximas 4 semanas?
3. ¿El riesgo de "no migrar" es mayor que el riesgo de migrar mal?

Si la respuesta a alguna es "no", no ejecutes. Guarda el ADR como "draft" y vuelve en 1-2 meses.

## Paso 6: Aplicar primer paso (modo Code, chat nuevo)

Si decides avanzar, abre chat nuevo y empieza por el primer paso del plan. No intentes toda la migración en un chat.

**Ejemplo de primer paso**:
```
@docs/adrs/ADR-001-multi-tenant.md

Implementa la Fase 1 del ADR: agregar columna tenant_id a las tablas core (user, role, role_module, module).

Pasos:
1. Agrega tenant_id UUID nullable a los modelos (no rompe datos existentes)
2. Genera migración Alembic
3. Agrega índice en tenant_id
4. Actualiza BaseRepository para filtrar por tenant_id si está presente (sin romper queries existentes)
5. Test: verifica que los queries existentes sigan funcionando (sin filtro tenant_id)

Corre venv/bin/pytest al final.
```

## Cuándo NO usar subagente

```mermaid
flowchart TD
    Q{¿La tarea necesita<br/>investigar 10+ archivos?}
    Q -- No --> A[Agente principal]
    Q -- Sí --> Q2{¿El output es<br/>síntesis/análisis?}
    Q2 -- No, es implementación --> A
    Q2 -- Sí --> Q3{¿Requiere especialización<br/>real (arquitectura, security)?}
    Q3 -- No --> A
    Q3 -- Sí --> SUB[Subagente architect]

    style A fill:#d4edda
    style SUB fill:#fff3cd
```

**NO uses subagente si**:
- La tarea toca menos de 10 archivos (lo hace el principal más rápido)
- El output es código, no análisis (subagente no edita)
- Es un bug puntual (no arquitectura)
- Vas a tener que releer lo que el subagente leyó (pérdida neta)

## Anti-patterns

### Anti-pattern 1: Subagente para todo

Si invocas architect para "¿qué patrón uso para este endpoint?", pierdes:
- Costo de la llamada al subagente (~5K tokens mínimo)
- Latencia (15-30s extra)
- Sin beneficio (el agente principal sabría responder)

**Fix**: subagente solo para tareas de fan-out o síntesis de alto volumen.

### Anti-pattern 2: Ciegamente aceptar la recomendación

El subagente architect es un LLM. Se equivoca. Su recomendación de "schema-per-tenant" puede estar sesgada por sus datos de entrenamiento (donde ese patrón es común), no por tu contexto real.

**Fix**: valida la recomendación con tu criterio. Si no estás seguro, pide una segunda opinión (otro subagente, o un colega humano).

### Anti-pattern 3: Implementar todo el plan en un chat

Los planes arquitectónicos tienen 3-5 fases. Cada fase toca archivos distintos. Intentar todo en un chat = 300K+ tokens = fallos.

**Fix**: un chat por fase. Cierra y abre nuevo entre fases.

### Anti-pattern 4: Skip el ADR

Si vas a hacer un cambio arquitectónico sin documentar el "por qué", dentro de 6 meses nadie va a saber por qué tenant_id es nullable en algunas tablas y required en otras.

**Fix**: SIEMPRE redacta ADR para cambios arquitectónicos. El Paso 4 no es opcional.

## Cuándo ADR no es necesario

- Refactor puro (mover código, sin cambiar comportamiento)
- Fix de bug
- Feature nuevo dentro del patrón existente
- Cambio de config

**ADR SÍ es necesario para**:
- Cambio de patrón de autenticación
- Cambio de modelo de datos (multi-tenancy, soft-delete universal, etc.)
- Cambio de stack (Python → Node, SQL → NoSQL)
- Cambio de arquitectura (monolith → microservices)
- Eliminación de módulo

## Plantilla de ADR

```markdown
# ADR-NNN: <título>

**Status**: Proposed | Accepted | Deprecated | Superseded by ADR-XXX
**Date**: YYYY-MM-DD
**Author**: <nombre>

## Contexto

<2-3 párrafos describiendo el problema y por qué se necesita una decisión>

## Decisión

<1-2 párrafos describiendo la decisión tomada>

## Alternativas consideradas

### Alternativa A: <nombre>
- Pros:
- Contras:
- Por qué no se eligió:

### Alternativa B: <nombre>
- Pros:
- Contras:
- Por qué no se eligió:

## Consecuencias

**Positivas**:
- ...

**Negativas**:
- ...

**Neutrinas**:
- ...

## Plan de implementación

- Fase 1: ... (archivos estimados: N)
- Fase 2: ... (archivos estimados: N)
- Fase 3: ... (archivos estimados: N)

## Métricas de éxito

- Métrica 1: <cómo medir si funcionó>
- Métrica 2: ...

## Referencias

- [Link a investigación original]
- [Link a discusión]
```

## Siguiente caso

Continúa con [**09-case-code-review.md**](09-case-code-review.md) para ver cómo usar IA para revisar código existente.
