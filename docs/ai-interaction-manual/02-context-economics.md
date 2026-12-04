# 02 — Economía del contexto: tokens, ventana, costos

> Si no mides tu contexto, lo pierdes. Este capítulo te enseña a calcularlo, controlarlo y detectar cuándo se te está yendo de las manos.

## La unidad: token

Un token ≈ 4 caracteres en inglés ≈ 0.75 palabras. En español es un poco más (los acentos y la ñ cuentan como tokens extra en muchos modelos).

```python
# Estimación rápida
texto = "Renombra la función calculate_margen_rebaja en products/service.py"
tokens_aprox = len(texto) / 4  # ≈ 16 tokens
```

Para código la densidad es mayor: un archivo Python de 100 líneas típicas son ~800-1500 tokens.

## La ventana de contexto

Cada modelo tiene un máximo de tokens que acepta por llamada:

| Modelo | Ventana nominal | Ventana real útil |
|---|---|---|
| DeepSeek V4.1 Flash | 128K | 32-64K (calidad cae después) |
| DeepSeek V3.1 | 128K | 64-96K |
| Claude Sonnet 4 | 200K | 100-150K |
| GPT-4o | 128K | 64-96K |
| Gemini 2.0 Flash | 1M | 200-500K |

**"Ventana real útil"** = el punto hasta donde el modelo mantiene calidad. Pasado ese punto, empieza a "olvidar" partes del contexto o a alucinar.

Los proveedores free (tokenrouter, freellmapi, sandbase2) suelen **capear la ventana** a 8K-32K sin avisar. Por eso tu tasa de fallo sube cuando el contexto crece: la request excede el límite real del proveedor y falla con timeout o error 500.

## Anatomía de costo de una llamada

Cada llamada LLM tiene dos costos:

```mermaid
graph LR
    subgraph INPUT[Input tokens - lo que pagas siempre]
        I1[System prompt]
        I2[Project rules]
        I3[History]
        I4[Retrieved context]
        I5[Tu mensaje actual]
    end
    subgraph OUTPUT[Output tokens - más caros por token]
        O1[Respuesta del agente]
        O2[Tool calls generadas]
    end
    INPUT --> LLM[LLM]
    LLM --> OUTPUT
```

**Output tokens son típicamente 3-5x más caros que input tokens**. Pero como generas mucho menos de lo que consumes (ratio 5:1 a 10:1 normal), la mayor parte de tu gasto es input.

Tu dashboard muestra:
- Input: 22.9M tokens
- Output: 150.7K tokens
- Ratio: **152:1** (anormalmente alto)

Ese ratio te dice que estás **quemando input tokens sin producir output útil**. La causa: contexto estático enorme (17K+ tokens) repetido en cada una de tus 544 solicitudes.

## Cálculo: cuánto te cuesta una sesión

Supongamos una sesión típica de "implementar un feature":

| Turno | Input tokens | Output tokens | Tool calls | Subtotal input |
|---|---|---|---|---|
| 1. Pides plan | 5K | 800 | 0 | 5K |
| 2. Agente lee 3 archivos | 5K + 6K (archivos) | 200 | 3 | 11K |
| 3. Agente propone | 11K + 2K (razonamiento) | 1.5K | 0 | 13K |
| 4. Tú apruebas | 13K + 0.5K | 0.3K | 0 | 13.5K |
| 5. Agente edita | 13.5K + 1K (diff) | 1K | 2 | 14.5K |
| 6. Agente corre tests | 14.5K + 3K (logs) | 0.5K | 1 | 17.5K |
| 7. Agente itera fix | 17.5K + 1K | 0.8K | 2 | 18.5K |
| 8. Tests pasan | 18.5K + 0.5K | 0.3K | 1 | 19K |
| **Total** | | **5.4K out** | **9 tools** | **~112K input acumulado** |

Esto son solo **8 turnos** y ya estás en 112K tokens acumulados. La mayoría de tools cobran input acumulado: cada turno envía TODO el historial anterior.

**Conclusión**: más turnos = crecimiento cuadrático del costo, no lineal. Llegar a 200K-300K tokens en un chat es fácil.

## Las 4 fugas más comunes de tokens

### Fuga 1: Contexto estático inflado

**Síntoma**: cada request tiene 15K+ tokens antes de tu mensaje.
**Causa**: AGENTS.md grande, memory bank siempre cargado, plans activos.
**Fix**: recortar AGENTS.md, archivar memory bank, usar `@` explícito.

### Fuga 2: Historial sin compactar

**Síntoma**: en el turno 10 el input es 80K+ tokens.
**Causa**: compaction threshold muy alto (60%+) o sin compactar.
**Fix**: bajar compaction a 30-35%. Cerrar chat por tarea.

### Fuga 3: Auto-inclusión de archivos

**Síntoma**: el agente "conoce" archivos que no mencionaste.
**Causa**: "auto-include open files" o "include file tree" activos.
**Fix**: apagar auto-include. Usar `@archivo` solo para lo relevante.

### Fuga 4: Subagentes mal usados

**Síntoma**: pagas 2x tokens por tarea simple.
**Causa**: usar subagente para tareas que el agente principal haría más rápido.
**Fix**: solo delegar a subagente para investigación paralela o especialización real.

## Cómo medir tu contexto

### Durante el chat

Kilo Code muestra el consumo en el panel del chat. Otras tools:
- Claude Code: comando `/cost`
- Cursor: panel "Tokens" en el chat
- Agy: variable `--show-tokens`

### Después del chat

Tu dashboard de FreeLLMAPI (el que vimos) te da métricas agregadas:
- **Tokens/req media**: debe ser 5-15K. Si es >25K, tienes fuga.
- **Tasa de éxito**: debe ser >90%. Si es <80%, contexto explotando.
- **P95 latencia**: debe ser <15s. Si es >30s, contextos enormes.

### Heurística rápida por tarea

| Tipo de tarea | Tokens esperados por turno | Tokens esperados por chat |
|---|---|---|
| Pregunta simple (Ask) | 3-8K | 5-20K |
| Fix puntual (Code) | 5-15K | 20-50K |
| Feature pequeño (Agent) | 10-25K | 50-150K |
| Feature mediano (Agent) | 15-30K | 100-300K |
| Bug complejo (Agent) | 15-30K | 80-200K |
| Arquitectura (subagent) | 20-40K | 150-400K |

Si estás por encima de estos rangos, revisa las 4 fugas.

## Estrategias de control de costo

### Estrategia 1: Chat por tarea (la más efectiva)

```mermaid
graph LR
    A[Tarea nueva] --> B[Chat nuevo]
    B --> C[Trabajas la tarea]
    C --> D{¿Terminada?}
    D -- Sí --> E[Cierra chat]
    D -- No, derivó --> F[Chat nuevo para<br/>la subtarea derivada]
    F --> C
    E --> G[Tarea siguiente]
    G --> B
```

Un chat NO es un proyecto. Es una sesión de trabajo enfocada. Si la tarea cambia de dirección significativamente, abre chat nuevo.

### Estrategia 2: Compactación agresiva

Configura en Kilo Code:

```jsonc
"compaction": {
  "threshold_percent": 30
}
```

Para un modelo con 128K de ventana, esto compacta a ~38K tokens. Suficiente para mantener coherencia sin degradar calidad.

### Estrategia 3: Indexing para no leer archivos completos

Con indexing ON (Ollama + nomic-embed-text en tu caso), el agente recupera chunks de ~200-500 tokens relevantes a tu pregunta en vez de archivos completos de 5K+ tokens.

**Ahorro típico**: 60-80% en tareas de "buscar dónde está X" o "cómo funciona Y".

### Estrategia 4: Subagentes para fan-out

Si necesitas investigar 3 módulos independientes, en vez de hacerlo secuencialmente en el agente principal (que acumula historial), lanza 3 subagentes en paralelo. Cada uno devuelve un resumen corto.

```mermaid
graph TB
    A[Tú pides: revisa auth, RBAC y audit] --> B[Agente principal]
    B --> C1[Subagente 1: auth]
    B --> C2[Subagente 2: RBAC]
    B --> C3[Subagente 3: audit]
    C1 --> D1[Resumen 500 tok]
    C2 --> D2[Resumen 500 tok]
    C3 --> D3[Resumen 500 tok]
    D1 --> E[Agente principal:<br/>1.5K tokens en vez de 30K]
    D2 --> E
    D3 --> E
```

**Caveat**: cada subagente es una llamada LLM completa. Si la tarea es simple, el overhead no se justifica.

### Estrategia 5: Modelos por modo

Configura modelo distinto según el modo:

| Modo | Modelo | Razón |
|---|---|---|
| Ask | DeepSeek V4.1 Flash (free) | Barato, suficiente para lectura |
| Code | DeepSeek V4.1 Flash o Mistral Medium | Bueno para diffs concretos |
| Agent | DeepSeek V3.1 o Claude Sonnet | Razonamiento multi-paso mejor |
| Subagente architect | Claude Sonnet o GPT-4o | Razonamiento arquitectónico |

Kilo Code permite mapear modelo por modo. Configúralo así.

## El test del contexto mínimo

Antes de enviar un prompt, pregúntate:

> **¿Cuál es el mínimo contexto que el agente necesita para responder bien?**

Si la respuesta es "todo el repo", tu prompt está mal. Reformula a algo más específico.

### Ejemplo malo
> "Mejora el código del módulo commerce"

El agente va a leer 30+ archivos intentando entender qué mejorar. Cost: 50K+ tokens.

### Ejemplo bueno
> "En `app/modules/commerce/sales/service.py:142`, la función `calculate_net_margin` no descuenta comisiones de QR. Agrega el descuento del 2% si `payment_method == 'QR'`. Mira `app/modules/commerce/sales/models.py` para el enum de métodos de pago."

El agente lee 2 archivos, edita uno. Cost: ~8K tokens.

Mismo resultado, 6x menos tokens.

## Siguiente paso

Continúa con [**03-project-conventions.md**](03-project-conventions.md) para entender cómo estructurar tu repo para que el agente trabaje con contexto mínimo por defecto.
