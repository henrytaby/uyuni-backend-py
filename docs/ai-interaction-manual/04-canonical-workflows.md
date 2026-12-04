# 04 — Workflows canónicos con diagramas

> Los casos de la Parte II se construyen sobre 4 workflows canónicos. Entiéndelos primero; el resto son variaciones.

## Workflow 1: Modo Ask (solo lectura)

```mermaid
sequenceDiagram
    participant U as Tú
    participant T as Tool
    participant L as LLM
    participant FS as Filesystem
    
    U->>T: "@.agents/memory/systemPatterns.md<br/>¿Cómo funciona el RBAC?"
    T->>T: Arma contexto: system + AGENTS.md + persona code + systemPatterns.md + msg
    T->>L: Llamada 1: ¿Qué archivos leo?
    L->>T: "Lee app/auth/permissions.py y app/auth/dependencies.py"
    T->>FS: read_file(permissions.py)
    FS->>T: contenido
    T->>FS: read_file(dependencies.py)
    FS->>T: contenido
    T->>L: Llamada 2: Ahora explica
    L->>T: Explicación detallada
    T->>U: Muestra respuesta
```

**Cuándo usarlo**:
- Explorar código antes de tocarlo
- Planificar un feature
- Entender un patrón
- Pedir opinión arquitectónica

**Reglas**:
- NO edita archivos
- NO corre comandos (excepto read-only como `grep`, `cat`)
- Output: explicación, plan, recomendación

**Prompt típico**:
> @.agents/memory/systemPatterns.md Explícame cómo funciona el sistema de audit. Quiero entender el flujo desde el middleware hasta los hooks de SQLAlchemy.

## Workflow 2: Modo Code (edición puntual)

```mermaid
sequenceDiagram
    participant U as Tú
    participant T as Tool
    participant L as LLM
    participant FS as Filesystem
    
    U->>T: "En app/modules/commerce/sales/service.py,<br/>función create_sale, agrega validación<br/>de items no vacíos"
    T->>T: Contexto: system + AGENTS.md + msg
    T->>L: Llamada 1: ¿Qué archivo leo?
    L->>T: "Lee service.py"
    T->>FS: read_file(service.py)
    FS->>T: contenido
    T->>L: Llamada 2: Genera diff
    L->>T: diff con el cambio
    T->>FS: apply_edit(diff)
    FS->>T: OK
    T->>U: "Cambio aplicado. ¿Quieres que corra tests?"
```

**Cuándo usarlo**:
- Cambio puntual en 1-2 archivos
- Refactor menor
- Fix simple que ya sabes cómo hacer
- Agregar una función siguiendo patrón existente

**Reglas**:
- Edita 1 archivo por turno típicamente
- No corre tests automáticamente (tú decides)
- Output: diff aplicado

**Prompt típico**:
> En `app/modules/commerce/products/repository.py`, función `get_all`, agrega soporte para filtrar por `category_id` siguiendo el patrón de `BaseRepository` con `filter_fields`.

## Workflow 3: Modo Agent (multi-paso autónomo)

```mermaid
sequenceDiagram
    participant U as Tú
    participant T as Tool
    participant L as LLM
    participant FS as Filesystem
    participant B as Bash
    
    U->>T: "Agrega endpoint GET /commerce/products/{id}/history<br/>que devuelva el historial de cambios<br/>del producto desde audit_log"
    T->>L: Plan
    L->>T: "1. Leer schema. 2. Leer router existente. 3. Agregar método al service. 4. Agregar ruta. 5. Test."
    
    loop 8-15 iteraciones
        T->>FS: read_file / grep
        FS->>T: contenido
        T->>L: próxima acción
        L->>T: tool call
        T->>FS: edit / write
        T->>B: pytest / ruff
        B->>T: output
        T->>L: próxima acción
    end
    
    T->>U: "Listo. Tests pasan. Cambios en 3 archivos."
```

**Cuándo usarlo**:
- Feature que toca múltiples archivos
- Bug complejo que requiere investigación + fix
- Tareas con pasos dependientes (modelo → migración → service → router → test)

**Reglas**:
- Agente decide el plan
- Agente ejecuta tools (read, edit, bash)
- Agente itera hasta completar o atascarse
- Tú intervienes si se desvía

**Prompt típico**:
> Agrega un endpoint `GET /commerce/products/{id}/history` que devuelva el historial de cambios del producto desde `audit_log`. Sigue el patrón de los routers existentes. Incluye test. Corre los tests al final.

## Workflow 4: Subagente (delegación)

```mermaid
sequenceDiagram
    participant U as Tú
    participant T as Tool
    participant L1 as LLM Principal
    participant L2 as LLM Subagente
    participant FS as Filesystem
    
    U->>T: "Necesito rediseñar el sistema de tenancy<br/>para multi-tenant. Investiga options<br/>y dame una recomendación."
    T->>L1: Plan principal
    L1->>T: "Voy a invocar el subagente architect"
    T->>L2: Subagente architect con tarea:<br/>"Investiga options de multi-tenancy<br/>para FastAPI + SQLModel + PostgreSQL"
    
    L2->>FS: Lee 10-20 archivos (modelos, schemas, config)
    FS->>L2: contenido
    L2->>L2: Razona, compara, decide
    L2->>T: Resumen: "Recomiendo schema-per-tenant porque...<br/>Implica cambios en...<br/>Riesgo:..."
    
    T->>L1: Subagente terminó. Aquí su resumen.
    L1->>T: Síntesis final para el usuario
    T->>U: Recomendación + plan de migración
```

**Cuándo usarlo**:
- Investigación amplia (leer muchos archivos y sintetizar)
- Tareas paralelizables (test 3 módulos independientes)
- Especialización real (arquitectura, seguridad, performance)
- Cuando quieres mantener el contexto principal delgado

**Reglas**:
- El subagente lee mucho, devuelve poco
- El agente principal NO ve lo que el subagente leyó, solo su resumen
- Cada subagente es una llamada LLM completa (cuesta)
- Si el resumen es malo, pierdes (tienes que releer)

**Prompt típico**:
> Usa el subagente architect para investigar cómo migrar el sistema a multi-tenancy. Que devuelva: (1) 3 opciones con pros/contras, (2) recomendación, (3) impacto estimado en archivos.

## Ciclo de vida de un chat

Independiente del workflow, todo chat pasa por estas fases:

```mermaid
stateDiagram-v2
    [*] --> Apertura
    Apertura --> Exploración: Primer mensaje
    Exploración --> Ejecución: Plan confirmado
    Ejecución --> Verificación: Cambios hechos
    Verificación --> Ejecución: Tests fallan
    Verificación --> Cierre: Tests pasan
    Ejecución --> Compactación: Contexto > threshold
    Compactación --> Ejecución: Resumen generado
    Cierre --> [*]
    
    note right of Apertura
      Contexto: ~3K (system + AGENTS.md)
    end note
    
    note right de Exploración
      Contexto: 3K-15K
      Modo: Ask típicamente
    end note
    
    note right de Ejecución
      Contexto: 10K-50K creciendo
      Modo: Code o Agent
    end note
    
    note right de Compactación
      Historial viejo → resumen
      Contexto vuelve a 8K-15K
    end note
```

### Reglas de higiene del chat

1. **Apertura**: sé específico desde el primer mensaje. Un buen primer mensaje define la tarea.
2. **Exploración**: usa Ask. Lee. Decide. NO pases a Code/Agent sin plan.
3. **Ejecución**: un turno = un cambio conceptual. Si necesitas 5 cambios distintos, considera 5 chats.
4. **Verificación**: SIEMPRE corre tests antes de cerrar.
5. **Cierre**: si la tarea terminó, cierra el chat. No lo dejes abierto "por si acaso".
6. **Compactación**: si la tool compacta, lee el resumen para verificar que no se perdió nada crítico.

## Árbol de decisión: ¿qué modo uso?

```mermaid
flowchart TD
    Start[Tarea nueva] --> Q1{¿Necesito<br/>editar código?}
    Q1 -- No --> Ask[Modo Ask]
    Q1 -- Sí --> Q2{¿Cuántos archivos<br/>tocaré?}
    Q2 -- 1-2 --> Q3{¿Siguen patrón<br/>existente claro?}
    Q3 -- Sí --> Code[Modo Code]
    Q3 -- No --> Q4{¿Necesito investigar<br/>primero?}
    Q4 -- Sí --> Ask
    Q4 -- No --> Agent[Modo Agent]
    Q2 -- 3+ --> Q5{¿Son independientes<br/>o secuenciales?}
    Q5 -- Independientes --> SubAgent[Subagentes paralelos]
    Q5 -- Secuenciales --> Agent
    Q4 -- Tarea arquitectónica<br/>o de diseño --> SubArch[Subagente architect]
```

## Plantilla mental para cada tarea

Antes de abrir un chat, responde mentalmente:

1. **¿Cuál es la tarea en una frase?** Si no puedes, la tarea es demasiado amplia.
2. **¿Qué archivos están involucrados?** Si no sabes, primero Ask para explorar.
3. **¿Cuál es el output esperado?** Código,文档, plan, análisis.
4. **¿Cuántos tokens espero gastar?** Si esperas >200K, divide en subtareas.
5. **¿Qué modo uso?** Pregunta el árbol de decisión.

## Siguiente paso

Con los 4 workflows claros, pasa a la **Parte II** y elige el caso que necesites. Cada caso muestra cómo aplicar estos workflows a un escenario concreto.
