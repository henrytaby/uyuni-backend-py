# 13 — Iteración y evolución

> El código vivo cambia. Cómo usar IA para iterar sin acumular deuda técnica, gestionar refactors grandes y mantener el repo sano en el largo plazo.

## Escenario

Han pasado 6 meses. Tienes 5 modules, 200+ archivos, 100+ tests. Tienes features pendientes, bugs conocidos, deuda técnica documentada. Necesitas un sistema para iterar sin ahogarte.

## Por qué este caso es distinto

Los casos anteriores son "tarea puntual". Este es **workflow continuo**: cómo organizar tu trabajo semanal/mensual con IA para que el repo no se pudra.

## Workflow mensual

```mermaid
gantt
    title Ciclo mensual de mantenimiento
    dateFormat YYYY-MM-DD
    axisFormat %d
    
    section Semana 1
    Features nuevos        :f1, 2026-12-01, 7d
    
    section Semana 2
    Bugs reportados        :b1, 2026-12-08, 7d
    
    section Semana 3
    Code review de últimos 3 meses :c1, 2026-12-15, 3d
    Refactor planificado   :r1, after c1, 4d
    
    section Semana 4
    Tech debt cleanup      :t1, 2026-12-22, 5d
    Security audit quick   :s1, 2026-12-27, 2d
```

## Principio: chat por tarea, rama por feature

```mermaid
gitGraph
    commit id: "main"
    branch feature/wishlists
    commit id: "feat 1"
    commit id: "feat 2"
    commit id: "tests"
    checkout main
    merge feature/wishlists id: "merge wishlists"
    branch fix/qr-commission
    commit id: "fix"
    commit id: "test regression"
    checkout main
    merge fix/qr-commission id: "merge fix"
    branch refactor/audit-cleanup
    commit id: "refactor 1"
    commit id: "refactor 2"
    checkout main
    merge refactor/audit-cleanup id: "merge refactor"
```

**Regla**: 1 feature = 1 rama = N chats (uno por subtarea). Al cerrar feature, mergeas.

## Workflow: gestión de deuda técnica

### 1. Mantén un `docs/tech-debt/` actualizado

Cada módulo auditado genera un archivo como `docs/tech-debt/<module>-YYYY-MM.md` (vimos esto en el caso 09).

### 2. Revisa deuda técnica una vez al mes

**Prompt**:
```
@docs/tech-debt/

Resume todos los archivos de tech debt en docs/tech-debt/. Para cada issue pendiente:
- ID
- Módulo
- Severidad
- Descripción 1 línea
- Estimación

Después agrupa por:
1. CRÍTICOS pendientes > 3 meses (deberían estar fixeados ya)
2. MEDIO pendientes > 6 meses (degeneran en CRÍTICOS)
3. Nuevos BAJO (decidir si fixear o ignorar)

Recomienda cuáles atacar este mes.
```

### 3. Programa refactors grandes como features

NO mezcles refactor con feature nuevo. Si vas a refactorizar audit, es una rama separada:

```
refactor/audit-cleanup
```

Y se trabaja como feature: spec → tests que no cambien → refactor → tests siguen pasando → merge.

## Workflow: iteración de features

Cuando vuelves a un feature para agregar funcionalidad:

```mermaid
flowchart TD
    A[Volver a feature existente] --> B[Ask: releer contexto del feature]
    B --> C{¿Spec original sigue<br/>vigente?}
    C -- Sí --> D[Code: agregar enhancement]
    C -- No --> E[Ask: rediseñar spec]
    E --> F[Subagente architect: ADR del cambio]
    F --> D
    D --> G[Tests nuevos para enhancement]
    G --> H[Verificar tests existentes siguen pasando]
    H --> I[Commit]
```

**Importante**: cuando vuelves a un feature, NO asumas que recuerdas cómo funciona. Lee el código. Usa IA para releer.

**Prompt típico**:
```
Voy a agregar enhancement X al módulo wishlists. Antes, dame contexto:

Lee:
- app/modules/commerce/wishlists/ (todos)
- tests/test_wishlists.py
- docs/commerce/06_WISHLISTS_MODULE.md (si existe)

Dame:
1. Estado actual del módulo (qué endpoints, qué reglas)
2. Tests existentes (qué cubren)
3. Puntos donde el enhancement X impactaría
4. Riesgos de regresión

NO escribas código todavía.
```

## Workflow: cuando el agente "se confunde"

A veces el agente empieza a proponer cosas raras. Síntomas:

- Propone cambios que contradicen AGENTS.md
- Repite el mismo error después de corrección
- "Olvida" convenciones que ya le diste
- Genera código en estilo distinto al resto del repo

**Causa**: contexto saturado. El historial tiene ruido y el modelo pierde coherencia.

**Fix**:
1. **NO sigas en ese chat**. Ábrelo nuevo.
2. Carga AGENTS.md + archivos relevantes con `@`.
3. Replanta la tarea con contexto limpio.

```mermaid
graph LR
    A[Chat saturado] --> B[Abre chat nuevo]
    B --> C[Load AGENTS.md + archivos relevantes]
    C --> D[Replanta tarea]
    D --> E[Agente funciona bien]
    
    style A fill:#f8d7da
    style E fill:#d4edda
```

## Workflow: migrar de un modelo a otro

Si cambias de DeepSeek a Claude o viceversa, los chats existentes NO se migran. Empiezas de cero.

**Buen momento para migrar**:
- Cuando terminas un feature (no hay chat activo)
- Cuando empiezas proyecto nuevo
- Cuando el modelo actual te está fallando consistentemente

**Mal momento**:
- En medio de un chat con 100K tokens (pierdes el contexto)
- Antes de un deadline (riesgo de aprender el nuevo modelo)

## Mantenimiento del `.agents/`

Cada 3-6 meses, revisa:

### AGENTS.md
- ¿Sigue < 100 líneas?
- ¿Las reglas siguen siendo vigentes?
- ¿Hay reglas nuevas que agregar?

### `.agents/memory/`
- ¿`progress.md` tiene solo estado actual?
- ¿`archive/` está creciendo demasiado? (considera purgar > 1 año)
- ¿`businessContext.md` refleja el negocio actual?

### `.agents/skills/`
- ¿Siguen usando todos los skills?
- ¿Falta algún skill para tarea repetitiva nueva?

### `.agents/personas/`
- ¿Siguen siendo las personas correctas?
- ¿Necesitas una persona nueva (reviewer, security)?

**Prompt para auto-auditoría**:
```
@.agents/README.md @AGENTS.md

Audita el directorio .agents/ de este repo:

1. ¿Qué se carga siempre vs on-demand?
2. ¿Cuántos tokens aproximados se cargan siempre?
3. ¿Hay archivos en .agents/memory/ que ya no son relevantes?
4. ¿Hay skills que no se usan?
5. ¿Hay personas redundantes?

Recomienda cambios para reducir el contexto estático.
```

## Gestionar cambio de stack o migración mayor

Si decides migrar de Python a Node (como insinúa tu `docs/nestjs-migration/`), el workflow es:

```mermaid
flowchart TD
    A[Decisión: migrar stack] --> B[ADR con plan detallado]
    B --> C[Nuevo repo o rama paralela]
    C --> D[Set up nuevo .agents/]
    D --> E[Migrar módulo por módulo]
    E --> F{¿Quedan módulos?}
    F -- Sí --> G[Subagente: mapear módulo Python → Node]
    G --> H[Implementar en nuevo stack con tests]
    H --> I[Verificar paridad funcional]
    I --> E
    F -- No --> J[Cutover]
```

**Importante**: durante migración, NO uses el `.agents/` del repo Python para el repo Node. Crea `.agents/` nuevo con reglas del nuevo stack. Mezclar reglas = caos.

## Cuando abandonas un proyecto por meses

Si vuelves a un repo después de 3+ meses sin tocarlo:

1. **No asumas que recuerdas nada**. Lee el código.
2. **Pídele a IA que te re-entrene**:

```
Hace meses que no toco este repo. Dame un onboarding:

1. Lee AGENTS.md, .agents/README.md, .agents/memory/progress.md
2. Resume: qué hace el proyecto, en qué estado está, qué se hizo último
3. Lista los 5 módulos principales y su rol
4. Lista los 3 issues pendientes más importantes
5. ¿Hay deuda técnica documentada?

Sé conciso. Quiero contexto para volver a trabajar.
```

**Costo**: ~10-15K tokens. Vale la pena.

## Workflow: cuando IA sugiere algo con lo que no estás de acuerdo

El agente va a sugerir cosas que no te gustan. A veces tiene razón, a veces no.

**Decisión**:
- Si dudas < 30s: confía en tu instincto, ignora la sugerencia
- Si dudas 30s-5min: pídele que justifique
- Si dudas > 5min: probablemente tiene razón, investiga más

**Prompt para justificación**:
```
No me convence tu sugerencia de <X>. Justifica:
1. ¿Qué problema específico resuelve?
2. ¿Qué alternativas consideraste?
3. ¿Cuál es el costo de NO hacer este cambio?
4. ¿Hay ejemplos en el código existente donde este patrón ya se usa?
```

Si la justificación es sólida, aplícala. Si es genérica ("es mejor práctica"), ignórala.

## Indicadores de salud del repo

Cada mes, verifica:

```mermaid
quadrantChart
    title Salud del repo
    x-axis "Bajo" --> "Alto"
    y-axis "Malo" --> "Bueno"
    quadrant-1 "Mantener"
    quadrant-2 "Cuidar"
    quadrant-3 "Acción"
    quadrant-4 "Investigar"
    "Test coverage": [0.85, 0.85]
    "Tokens por request": [0.5, 0.7]
    "Deuda crítica pendiente": [0.2, 0.3]
    "PRs sin merge > 30d": [0.3, 0.4]
    "Bugs abiertos": [0.4, 0.5]
```

Si algún indicador está en rojo:
- **Test coverage < 70%**: dedica 1 semana a tests
- **Tokens/request > 30K**: revisa `.agents/` y AGENTS.md
- **Deuda crítica > 3 meses**: programa fix
- **PRs estancados**: cierra o mergea

## Siguiente caso

Continúa con [**14-prompt-templates.md**](14-prompt-templates.md) para plantillas reutilizables.
