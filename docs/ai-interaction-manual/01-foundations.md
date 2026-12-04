# 01 — Fundamentos: cómo funciona un agente de IA por dentro

> Si no entiendes cómo funciona el agente por dentro, vas a tratarlo como una caja mágica y vas a frustrarte cuando haga cosas "estúpidas". Este capítulo desmonta la magia.

## Modelo mental en una frase

> Un agente de IA es una **función stateless** que recibe texto (contexto), predice texto (respuesta), y puede invocar **herramientas** (tools) que devuelven más texto al contexto para la siguiente predicción.

Eso es todo. No hay memoria entre llamadas. No hay "entender". Hay predecir el siguiente token más probable dado un contexto, repetidamente.

## El ciclo agéntico

Todo agente de código (Kilo Code, Claude Code, Cursor agent, etc.) ejecuta el mismo bucle:

```mermaid
flowchart TD
    A[Tú envías mensaje] --> B[Agente arma CONTEXTO]
    B --> C[LLM predice próxima acción]
    C --> D{¿Es una tool call?}
    D -- Sí --> E[Ejecuta tool: read_file, grep, bash...]
    E --> F[Resultado se añade al contexto]
    F --> C
    D -- No, es respuesta final --> G[Agente responde al usuario]
    G --> H[Espera nuevo mensaje]
    H --> A
```

Cada vuelta del bucle es **una llamada al LLM**. Si el agente lee 5 archivos para responder tu pregunta, fueron 5 llamadas (o más, porque cada tool call puede requerir su propia predicción).

**Implicación práctica**: pedirle al agente que "lea todo el repo y entienda el proyecto" es pedirle cientos de llamadas LLM, cada una con el contexto creciendo. Por eso sin indexing es carísimo.

## Las 4 capas del contexto

En cada llamada al LLM, el contexto que se envía tiene 4 capas apiladas:

```mermaid
graph TB
    subgraph "Capa 1 — System Prompt (~2-4K tokens)"
        S1[Identidad del agente]
        S2[Reglas de la tool]
        S3[Definición de tools disponibles]
    end
    subgraph "Capa 2 — Project Rules (~1-3K tokens)"
        R1[AGENTS.md]
        R2[.agents/skills/*/SKILL.md frontmatter]
        R3[Persona activa]
    end
    subgraph "Capa 3 — Conversation History (crece)"
        H1[Mensaje 1 del usuario]
        H2[Respuesta 1 del agente + tool calls]
        H3[Mensaje 2 del usuario]
        H4[Respuesta 2 del agente + tool calls]
        H5[...]
    end
    subgraph "Capa 4 — Retrieved Context (variable)"
        RT1[Archivos abiertos en tabs]
        RT2[Archivos @mencionados]
        RT3[Chunks de indexing semántico]
        RT4[Salida de tools anteriores en este turno]
    end

    S1 --> R1
    R1 --> H1
    H1 --> RT1
```

| Capa | Quién la controla | Tamaño típico | Cómo reducirla |
|---|---|---|---|
| 1. System Prompt | La tool (Kilo Code, etc.) | 2-4K tok | No puedes, es de la tool |
| 2. Project Rules | **Tú** (AGENTS.md, .agents/) | 1-3K tok | Recorta AGENTS.md, archiva memory bank |
| 3. Conversation History | Tú + tool | 0-100K+ tok | Chat por tarea, compactación agresiva |
| 4. Retrieved Context | Tú + indexing | 0-30K tok | Cierra tabs, apaga auto-include, afina indexing |

**La capa 2 y 3 son donde pierdes la mayor parte de tus tokens** si no las controlas.

## Por qué el agente "olvida" cosas

Porque **no tiene memoria**. Lo que llamamos "memoria" en un chat es solo el historial (Capa 3) reenviado en cada llamada. Cuando el historial crece demasiado:

- La tool lo **compacta** (resume los turnos viejos en un párrafo y lo reemplaza).
- O lo **trunca** (peor: pierde información sin aviso).

```mermaid
sequenceDiagram
    participant U as Tú
    participant T as Tool (Kilo Code)
    participant L as LLM
    
    Note over U,L: Turno 1
    U->>T: "Explícame el flujo de auth"
    T->>L: system + AGENTS.md + msg1 (~5K tok)
    L->>T: respuesta1
    
    Note over U,L: Turno 5 (historial creció)
    U->>T: "Y si cambio el algoritmo?"
    T->>L: system + AGENTS.md + msg1..5 + archivos (~40K tok)
    L->>T: respuesta5
    
    Note over U,L: Turno 12 (compactación)
    U->>T: "Vuelve al punto anterior"
    T->>T: Compacta turnos 1-10 en resumen
    T->>L: system + AGENTS.md + resumen + msg11..12 (~15K tok)
    L->>T: respuesta12
    Note right of T: ¡Turnos 1-10 ya NO están<br/>en su forma original!
```

**Implicación**: si necesitas referenciar algo dicho hace 15 turnos, el agente puede estar trabajando con un resumen, no con tus palabras exactas. Si es crítico, **repítele el contexto** en el mensaje actual.

## Tools: las manos del agente

El agente no "ve" tu filesystem. Ve lo que sus tools le devuelven. Las tools típicas:

| Tool | Qué hace | Cuándo la usa el agente |
|---|---|---|
| `read_file` | Lee un archivo | Cuando necesita ver código |
| `grep` / `glob` | Busca patrones | Para localizar sin leer todo |
| `edit_file` / `write_file` | Modifica archivos | Cuando decide cambiar código |
| `bash` / `execute_command` | Corre comandos | Tests, lint, migraciones, git |
| `list_dir` | Lista directorios | Para explorar estructura |
| `task` (subagent) | Lanza subagente | Para delegar investigación |
| `skill` | Ejecuta un skill | Para workflows estandarizados |

**Cada tool call es una llamada LLM** (el agente decide qué tool invocar prediciendo el próximo token). Si pides "explora el módulo commerce y dime qué mejorar", el agente puede hacer 20-30 llamadas solo leyendo archivos. Eso es **caro**.

## Modos de operación: Ask vs Code vs Agent

La mayoría de tools (Kilo Code, Roo Code, Claude Code) ofrecen 3 modos principales:

```mermaid
graph LR
    subgraph ASK[Modo Ask]
        A1[Solo lectura]
        A2[No ejecuta code changes]
        A3[Útil para: explorar,<br/>planificar, explicar]
    end
    subgraph CODE[Modo Code]
        C1[Lectura + edición]
        C2[1 turno = 1 cambio]
        C3[Útil para: refactor puntual,<br/>agregar función, fix simple]
    end
    subgraph AGENT[Modo Agent]
        G1[Lectura + edición + bash + tools]
        G2[Multi-paso autónomo]
        G3[Útil para: feature completo,<br/>bug complejo, tareas largas]
    end

    ASK -->|confirmas plan| CODE
    CODE -->|necesitas autonomía| AGENT
    AGENT -->|demasiado caro| ASK
```

### Cuándo usar cada uno

| Quiero... | Modo |
|---|---|
| Entender cómo funciona X | **Ask** |
| Planificar un feature antes de tocar código | **Ask** |
| Renombrar una función en un archivo | **Code** |
| Agregar un endpoint siguiendo un patrón existente | **Code** |
| Implementar un feature que toca 4 archivos | **Agent** |
| Debuggear un bug que no sabes dónde está | **Agent** (o Ask primero para aislar) |
| Correr migración + tests + commit | **Agent** (con skills) |

**Error común**: usar Agent para todo. Cada llamada Agent es más cara que Code porque el system prompt incluye más tools y el agente da más vueltas. Si la tarea es simple, Code basta.

## Por qué a veces el agente "no entiende" tu proyecto

Tres razones principales:

### 1. Falta de contexto explícito
Le pides "agrega validación al endpoint de ventas" sin decirle:
- Qué archivo tiene el endpoint (el agente tiene que buscarlo)
- Qué patrón usan otros endpoints (tiene que inferirlo)
- Qué validar (tienes que especificarlo)

**Fix**: sé explícito. "En `app/modules/commerce/sales/routers.py`, función `create_sale`, agrega validación de que `items` no esté vacío siguiendo el patrón de `app/modules/commerce/products/routers.py:create_product`."

### 2. Contexto irrelevante que ahoga el relevante
Si tienes 5 archivos abiertos en tabs y el `.agents/memory/progress.md` cargado, el agente recibe 15K tokens de ruido antes de tu mensaje.

**Fix**: cierra tabs que no necesites. Usa `@archivo` para mencionar lo relevante. No cargues memory bank siempre.

### 3. Modelo sin capacidad para la tarea
DeepSeek V4.1 Flash (tu modelo default) es excelente para tareas concretas pero flojo en razonamiento arquitectónico complejo. Si le pides "rediseña el sistema de tenancy para soportar multi-tenant", va a producir algo mediocre.

**Fix**: para tareas arquitectónicas, cambia a un modelo más potente (DeepSeek V3.1, Claude Sonnet, etc.) o usa el subagente architect.

## La regla de oro

> **El agente es tan bueno como el contexto que le des.**
>
> Un buen prompt con buen contexto en un modelo mediano > un prompt vago en el mejor modelo.

Esto aparece una y otra vez en los casos de la Parte II. Si internalizas esta frase, ya sabes el 80% de lo que necesitas.

## Siguiente paso

Continúa con [**02-context-economics.md**](02-context-economics.md) para entender cómo medir y controlar el costo de cada llamada.
