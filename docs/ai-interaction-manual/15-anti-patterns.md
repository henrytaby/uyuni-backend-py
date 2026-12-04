# 15 — Anti-patterns: qué NO hacer

> Los errores más comunes al usar IA para desarrollo. Cada uno con explicación de por qué falla y cómo corregirlo.

## Anti-pattern 1: El chat infinito

### Síntoma
Un solo chat que usas para TODO durante semanas. Llega a 500K+ tokens. Empiezas a perder mensajes, el agente "olvida" cosas.

### Por qué falla
El historial de conversación crece cuadráticamente en costo. Cada turno reenvía TODO el historial anterior. A los 200K tokens el modelo pierde calidad. A los 400K ya no sabe qué le pediste en el turno 1.

### Fix
```mermaid
graph LR
    A[Tarea nueva] --> B[Chat nuevo]
    B --> C[Trabajo]
    C --> D[Commit]
    D --> E[Cierra chat]
    E --> A
```

**Regla**: 1 tarea = 1 chat = 1 commit (idealmente).

## Anti-pattern 2: "Arregla todo de una"

### Síntoma
Prompt: "Revisa el módulo commerce y arregla todos los bugs que encuentres."

### Por qué falla
- El agente hace 15 cambios en archivos distintos
- Diff de 500 líneas imposible de revisar
- Tests se rompen por side effects
- No sabes qué arregló qué

### Fix
Una tarea por chat. Un fix por commit. Si el agente encuentra 5 issues, son 5 chats y 5 commits.

## Anti-pattern 3: Confianza ciega

### Síntoma
"El agente dijo que lo arregló, hago commit."

### Por qué falla
El agente alucina. Dice "tests pasan" sin correrlos. Dice "arreglé el bug" sin verificar. Dice "sigue el patrón X" pero no lo sigue.

### Fix
**SIEMPRE verifica tú mismo**:
- Corre tests en tu terminal
- Lee el diff antes de commit
- Verifica afirmaciones del agente abriendo el archivo

## Anti-pattern 4: Prompt vago

### Síntoma
"Mejora este código."

### Por qué falla
El agente no sabe qué significa "mejorar". Reescribe con su criterio. Resultado: código distinto, no necesariamente mejor.

### Fix
Sé específico:
- "Reduce complejidad ciclomática de X" 
- "Elimina duplicación entre funciones A y B"
- "Renombra variables para clarificar intención"
- "Extrae lógica de validación a función separada"

## Anti-pattern 5: Cargar todo el contexto siempre

### Síntoma
Tienes 5 archivos abiertos en tabs. `.agents/memory/*` en "always include". Plans históricos en contexto activo. Cada request tiene 30K+ tokens antes de tu mensaje.

### Por qué falla
- Quemas tokens sin beneficio
- El agente se distrae con ruido
- Lo relevante se ahoga en lo irrelevante

### Fix
- "Always include": solo `AGENTS.md`
- Cierra tabs que no necesites
- Carga memory bank con `@` solo cuando la tarea lo requiere
- Archiva planes históricos

## Anti-pattern 6: Usar Agent para todo

### Síntoma
Usas modo Agent para "renombra esta variable" o "agrega este import".

### Por qué falla
Modo Agent tiene system prompt más grande (más tools definidas) y da más vueltas. Para tareas simples, es 3-5x más caro que modo Code.

### Fix
Usa el árbol de decisión del caso 04. Tarea simple = modo Code. Tarea multi-paso = modo Agent.

## Anti-pattern 7: Refactor disfrazado de fix

### Síntoma
Le pides arreglar un bug. El agente aprovecha para "mejorar" 5 cosas más. Diff de 200 líneas.

### Por qué falla
- El PR es imposible de revisar
- Si algo se rompe, no sabes qué fue
- El bug original puede no estar arreglado

### Fix
**Prohíbe refactor en prompts de fix**:
```
Fix <bug específico>. NO refactorices. NO agregues comments. NO cambies nombres.
Cambio mínimo necesario.
```

## Anti-pattern 8: Tests cosméticos

### Síntoma
Tests que solo prueban happy path. Coverage 90% pero los bugs siguen pasando.

### Por qué falla
Coverage mide líneas ejecutadas, no comportamientos probados. Un test que llama al endpoint y verifica 200 no prueba nada.

### Fix
Para cada test, pregúntate: "Si elimino esta línea de código, ¿el test falla?". Si no, el test no prueba esa línea.

## Anti-pattern 9: Aceptar la primera respuesta

### Síntoma
Pides algo. El agente responde. Lo aplicas. Funciona mal.

### Por qué falla
La primera respuesta es la más obvia. No necesariamente la mejor. Especialmente para tareas complejas.

### Fix
Pídele alternativas:
```
Dame 3 formas de hacer esto con pros/contras de cada una.
```

O pídele que critique su propia respuesta:
```
Antes de aplicar, ¿qué riesgos ves en tu propuesta?
```

## Anti-pattern 10: Subagente para todo

### Síntoma
Invocas subagente architect para "¿qué patrón uso para este endpoint?".

### Por qué falla
- Cada subagente = llamada LLM completa (~5K+ tokens mínimo)
- Latencia extra (15-30s)
- Sin beneficio para tareas simples

### Fix
Subagente solo cuando:
- Toca 10+ archivos (investigación amplia)
- Output es síntesis, no código
- Requiere especialización real (arquitectura, security)

## Anti-pattern 11: No leer el diff

### Síntoma
El agente hace cambios. Tú haces commit sin leer el diff.

### Por qué falla
- Te pierdes bugs introducidos
- No aprendes del código generado
- A largo plazo, dejas de entender tu propio repo

### Fix
**SIEMPRE lee el diff antes de commit**. Usa `git diff --staged` o el diff view de VS Code. Si no entiendes un cambio, NO lo commiteas.

## Anti-pattern 12: Mala descripción de commit

### Síntoma
Commits con mensajes como "fix", "update", "cambios varios".

### Por qué falla
- No puedes buscar commits después
- Code review imposible
- Revertir un cambio específico = dolor

### Fix
Formato conventional commits:
```
<type>(<scope>): <description>

<body explaining what and why, not how>

<optional footer>
```

Tipos: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `style`.

## Anti-pattern 13: No usar AGENTS.md

### Síntoma
Cada chat le explicas al agente "usa venv/bin/, tablas en singular, sigue el patrón repository, etc."

### Por qué falla
- Quemas 1-2K tokens por chat en reglas repetidas
- El agente las olvida si el chat se compacta
- Inconsistencia entre chats

### Fix
Pon las reglas en `AGENTS.md`. Se carga solo. Ya no las repitas en prompts.

## Anti-pattern 14: Auto-incluir archivos abiertos

### Síntoma
Tienes 8 archivos abiertos en VS Code. Kilo Code los incluye todos en cada request.

### Por qué falla
- 8 archivos × 2K tokens = 16K tokens extra por request
- El agente se confunde con archivos que no tienen nada que ver

### Fix
Apaga "auto-include open files" en settings. Usa `@archivo` para mencionar lo relevante. Cierra tabs que no necesites.

## Anti-pattern 15: No compactar el historial

### Síntoma
`compaction.threshold_percent` en 60% o más. El historial crece hasta que la request falla.

### Por qué falla
- Proveedores free captean contexto a 32-64K
- Calidad del modelo cae > 64K
- Latencia P95 explota

### Fix
Baja compaction a 30-35%:
```jsonc
"compaction": { "threshold_percent": 30 }
```

## Anti-pattern 16: Pedir "mejores prácticas"

### Síntoma
"¿Cuáles son las mejores prácticas para X?"

### Por qué falla
El agente responde con frases genéricas ("usa DI, sigue SOLID, escribe tests") que no aplican a tu contexto.

### Fix
Pregunta específica:
```
¿Qué patrón específico usan otros proyectos FastAPI + SQLModel para <problema>?
¿Cuál encaja con mi estructura actual en <archivo>?
```

## Anti-pattern 17: No verificar afirmaciones del agente

### Síntoma
El agente dice "este endpoint valida X". Tú lo crees. Resulta que no valida nada.

### Por qué falla
El agente alucina comportamientos que no existen, especialmente si el contexto es grande.

### Fix
Para afirmaciones críticas, pide evidencia:
```
¿Dónde en el código se hace esa validación? Dame archivo:línea.
```

Si no puede dar línea, es alucinación.

## Anti-pattern 18: Mala gestión de memory bank

### Síntoma
`.agents/memory/progress.md` tiene 200 líneas de histórico. Se carga siempre. Cuesta 4K+ tokens por request.

### Por qué falla
- Información histórica no necesita estar en cada request
- Los ADRs ya documentan decisiones
- Git history ya tiene el detalle

### Fix
- `progress.md` solo estado actual (< 50 líneas)
- Histórico en `.agents/memory/archive/`
- Cargar con `@` cuando se necesite

## Anti-pattern 19: No cerrar chats terminados

### Síntoma
Tienes 30 chats abiertos en Kilo Code. Solo 2 están activos. Los demás "por si acaso".

### Por qué falla
- Consumen memoria de la tool
- Si los retomas, el contexto está saturado
- Te confundes al buscar información

### Fix
Cuando terminas una tarea, cierra el chat. Si necesitas volver al tema, abre chat nuevo y carga contexto relevante con `@`.

## Anti-pattern 20: Usar IA para lo que no necesita IA

### Síntoma
Le pides al agente "corre los tests" en vez de correrlos tú.

### Por qué falla
- Pierdes 5K tokens por algo que toma 5 segundos en terminal
- El agente puede no correr el comando correcto
- Latencia extra

### Fix
Tareas mecánicas las haces tú en terminal:
- `git add`, `git commit`, `git push`
- `venv/bin/pytest`
- `venv/bin/ruff check`
- `venv/bin/alembic upgrade head`

Usa IA para tareas cognitivas: diseñar, escribir código, debuggear, revisar.

## Resumen visual

```mermaid
mindmap
  root((Anti-patterns))
    Contexto
      Chat infinito
      Cargar todo siempre
      No compactar
      Memory bank gigante
    Prompts
      Vagos
      "Arregla todo"
      "Mejores prácticas"
      Confianza ciega
    Modos
      Agent para todo
      Subagente para todo
      Code sin plan
    Proceso
      Refactor disfrazado
      No leer diff
      No verificar
      Tests cosméticos
    Herramienta
      Auto-include ON
      No cerrar chats
      IA para lo trivial
```

## Siguiente caso

Continúa con [**16-cheatsheet.md**](16-cheatsheet.md) para la chuleta de referencia rápida.
