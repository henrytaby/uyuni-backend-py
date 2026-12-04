# 10 — Caso: auditoría de seguridad y fix

> Cómo usar IA para auditar seguridad sin que el agente alucine vulnerabilidades que no existen o proponga "fixes" que introducen nuevos holes.

## Escenario

Auditar el flujo de autenticación de Uyuni Backend: login, refresh, logout, RBAC. Quieres verificar que no hay vulnerabilidades OWASP conocidas antes de abrir la API a un cliente externo.

## Por qué este caso es tricky

Security audit con IA tiene 2 modos de fallo:

1. **Modo paranoico**: el agente reporta 50 "vulnerabilidades" que no lo son. Pierdes tiempo verificando falsos positivos.
2. **Modo ingenuo**: el agente dice "se ve seguro" porque no conoce vectores de ataque específicos.

Tu trabajo es forzar el modo **OWASP-systematic**: revisar contra checklist conocida, no opinionar.

## Workflow

```mermaid
flowchart TD
    A[1. Ask: mapear superficie de ataque] --> B[2. Ask: auditar por OWASP]
    B --> C[3. Tú filtras falsos positivos]
    C --> D{¿Hay vulnerabilidades<br/>reales?}
    D -- Sí --> E[4. Subagente architect: priorizar y planificar fixes]
    E --> F[5. Code: aplicar fixes críticos]
    F --> G[6. Ask: re-auditar post-fix]
    D -- No --> H[7. Documentar auditoría limpia]
    G --> H
```

## Paso 1: Mapear superficie de ataque (modo Ask)

**Objetivo**: que el agente entienda qué endpoints y flujos están expuestos antes de opinar.

**Prompt**:
```
Voy a hacer una auditoría de seguridad del módulo de autenticación.

Lee estos archivos y mapea la superficie de ataque:

- app/auth/routers.py (endpoints de auth)
- app/auth/service.py (lógica de login/refresh/logout)
- app/auth/utils.py (JWT, password hashing)
- app/auth/permissions.py (RBAC)
- app/auth/dependencies.py (DI de auth)
- app/auth/schemas.py (input validation)
- app/core/config.py (settings de seguridad)

Output requerido:

## 1. Endpoints expuestos
| Método | Path | Auth required | Input | Output | Riesgo potencial |
|---|---|---|---|---|---|

## 2. Flujos críticos
- Login: <paso a paso con archivos:líneas>
- Refresh: <idem>
- Logout: <idem>
- Permission check: <idem>

## 3. Secretos y configuración
- Variables de entorno usadas (lista, sin valores)
- Algoritmos criptográficos (JWT, bcrypt, etc.)
- Expiraciones (access, refresh, lockout)

## 4. Trust boundaries
- Dónde se confía en input del usuario
- Dónde se confía en claims del JWT
- Dónde se confía en headers (X-Active-Role, etc.)

No opines sobre vulnerabilidades todavía. Solo mapea.
```

**Por qué funciona**:
- Output estructurado (4 secciones)
- Pide archivos y líneas (verificable)
- "No opines" evita el modo paranoico prematuro

## Paso 2: Auditoría OWASP (modo Ask, mismo chat)

Ahora sí, auditoría, pero contra checklist OWASP. No opiniones libremente.

**Prompt**:
```
Ahora audita el módulo contra OWASP Top 10 (2025). Para cada categoría:

1. **A01 Broken Access Control**
   - ¿Se valida autorización en TODOS los endpoints protegidos?
   - ¿Se previene horizontal privilege escalation (user A accede a recursos de user B)?
   - ¿Se valida X-Active-Role contra roles reales del user?
   - ¿Hay endpoints admin expuestos sin check?

2. **A02 Cryptographic Failures**
   - ¿Se usa algoritmo JWT débil (HS256 con secret corto)?
   - ¿Se usa bcrypt con cost factor adecuado?
   - ¿Se loggea información sensible (passwords, tokens)?
   - ¿Se envían tokens en query params?

3. **A03 Injection**
   - ¿Queries SQL construidas con f-strings sobre input user?
   - ¿Se usa SQLAlchemy parametrizada consistentemente?
   - ¿Logs incluyen input user sin sanitizar?

4. **A04 Insecure Design**
   - ¿Rate limiting en login/refresh?
   - ¿Account lockout implementado correctamente?
   - ¿Token rotation seguro (refresh válido solo una vez)?

5. **A05 Security Misconfiguration**
   - ¿CORS abierto (*)?
   - ¿Debug mode activo en prod?
   - ¿Swagger/Redoc expuesto sin auth?

6. **A07 Identification and Authentication Failures**
   - ¿Session fixation (JWT no rota tras login)?
   - ¿Weak password policy?
   - ¿Token revocation funciona en logout?

7. **A08 Software and Data Integrity Failures**
   - ¿Se valida integridad del JWT (signature)?
   - ¿Se confía en headers sin verificar?

8. **A09 Logging and Monitoring Failures**
   - ¿Se loggea login failure con IP y user agent?
   - ¿Se loggea token revocation?
   - ¿Alertas en patrones sospechosos?

9. **A10 SSRF**
   - ¿El assistant module hace requests HTTP a URLs controladas por user?
   - ¿Se valida URL antes de fetch?

Para cada hallazgo:
- Categoría OWASP: A0X
- Severidad: CRÍTICO | ALTO | MEDIO | BAJO
- Ubicación: archivo:línea
- Descripción: <qué está mal>
- Vector de ataque: <cómo se explota>
- Fix propuesto: <qué cambiar>

Si una categoría NO aplica, di "N/A" con 1 línea de justificación.
```

**Por qué funciona**:
- Checklist OWASP fuerza systematic review
- Pide vector de ataque concreto (evita falsos positivos vagos)
- Severidad te permite priorizar

**Costo**: ~30-50K tokens. Es una auditoría seria.

## Paso 3: Filtrar falsos positivos

El agente VA a reportar falsos positivos. Es inevitable. Para cada hallazgo:

1. **Abre el archivo tú mismo** y verifica la línea citada.
2. **Pregúntate**: ¿el vector de ataque descrito es real?
3. **Si es falso**: márcalo como "FALSE POSITIVE" con la razón.

**Ejemplo de falso positivo común**:
```
Agente reporta: "A03 Injection en app/modules/commerce/products/repository.py:42 - 
uso de f-string en query"

Tú verificas:
Línea 42: query = f"SELECT * FROM commerce_product WHERE id = {product_id}"

Pero miras el contexto y ves que product_id viene de un path parameter validado
por Pydantic como UUID, no de input user directo. No es inyectable.

→ FALSE POSITIVE: product_id es UUID validado por Pydantic, no string user input.
```

**Criterio**: si tienes que pensar más de 30s para decidir si es real, trátalo como real y arregla.

## Paso 4: Priorizar y planificar (subagente architect)

Si hay 3+ vulnerabilidades reales, invoca el subagente architect para que priorice:

```
@.agents/memory/systemPatterns.md

Tengo estas vulnerabilidades reales en el módulo de auth:
<pegar lista filtrada de vulnerabilidades reales con severidad>

Dame un plan de remediación:
1. Orden de fixes (cuál primero)
2. Dependencias entre fixes
3. Para cada fix: archivos a tocar, estimación de líneas de cambio, riesgo de regresión
4. Tests de seguridad a agregar (regression tests para cada fix)
5. Plan de rollout (si aplica production con usuarios activos)

NO escribas código. Solo el plan.
```

## Paso 5: Aplicar fixes críticos (modo Code, un chat por fix)

Un fix = un chat. Siempre.

**Ejemplo de prompt para fix CRÍTICO**:
```
Fix de vulnerabilidad: A07 - Refresh token no se rota correctamente

Archivo: app/auth/service.py función refresh_token

Bug: cuando se usa un refresh token, se debería generar uno nuevo e invalidar el anterior.
Actualmente solo se genera uno nuevo pero no se invalida el anterior.

Fix:
1. En refresh_token function, después de generar nuevo access + refresh:
   - Agregar el refresh token usado a user_revoked_token
   - Esto invalida su uso futuro

2. Test en tests/auth/test_refresh_and_logout.py:
   - Usar un refresh token 2 veces
   - Segundo uso debe retornar 401

Aplica SOLO este fix. No toques otros archivos. Corre tests al final.
```

**Por qué funciona**:
- Identificas el bug exacto
- Das el fix conceptual (rotación)
- Le pides test de regresión
- Prohíbes tocar otros archivos

## Paso 6: Re-auditar post-fix (modo Ask, chat nuevo)

Después de aplicar fixes, **siempre** re-audita. Un fix puede introducir nuevo hole.

**Prompt** (chat nuevo, sin contexto del fix):
```
Audita el módulo de auth post-fixes recientes. Lee:
- app/auth/service.py
- tests/auth/test_refresh_and_logout.py

Verifica:
1. ¿La rotación de refresh token ahora invalida el anterior?
2. ¿Hay algún flujo donde un refresh token revocado siga siendo válido?
3. ¿El logout revoca tanto access como refresh?

Reporta solo issues NUEVOS no presentes antes del fix.
```

## Paso 7: Documentar auditoría

Genera un reporte de auditoría:

```markdown
# Security Audit Report - Auth Module

**Fecha**: 2026-12-04
**Auditor**: <nombre + IA tool usada>
**Módulo**: app/auth/
**Alcance**: Login, refresh, logout, RBAC

## Resumen Ejecutivo
- Vulnerabilidades críticas encontradas: N
- Vulnerabilidades altas: N
- Vulnerabilidades medias: N
- Falsos positivos filtrados: N
- Estado post-remediación: <VERDE|AMARILLO|ROJO>

## Metodología
- OWASP Top 10 (2025)
- Review manual + IA assist

## Hallazgos
| ID | OWASP | Severidad | Descripción | Estado |
|---|---|---|---|---|
| SEC-001 | A07 | CRÍTICO | Refresh token no rotado | FIXED |
| SEC-002 | A01 | ALTO | X-Active-Role no validado | FIXED |
| ... | | | | |

## Falsos Positivos
| ID | Descripción reportada | Razón de descarte |
|---|---|---|

## Tests de Seguridad Agregados
- test_refresh_token_rotation_invalidates_previous
- test_x_active_role_must_match_user_roles
- ...

## Próxima Auditoría
<fecha sugerida, típicamente 6 meses o tras cambio mayor>
```

Guarda en `docs/audits/auth-module-2026-12.md`.

## Anti-patterns

### Anti-pattern 1: "Haz un pentest con IA"

```mermaid
graph LR
    A[Prompt: haz pentest] --> B[Agente alucina CVEs]
    B --> C[Reporta 30 vulnerabilidades]
    C --> D[20 son falsos positivos]
    D --> E[Pierdes 4h verificando]
```

**Fix**: SIEMPRE contra checklist (OWASP, CWE). Opinionar libremente = ruido.

### Anti-pattern 2: Aplicar fixes sin test de regresión

Si arreglas SEC-001 sin agregar test, no sabrás si se rompe en el futuro.

**Fix**: cada fix = código cambiado + test nuevo. No exceptions.

### Anti-pattern 3: Auditoría sin mapear superficie primero

Si le pides "audita auth" sin mapear, el agente no sabe qué endpoints existen y reporta genéricos.

**Fix**: Paso 1 (mapear) es obligatorio.

### Anti-pattern 4: Aceptar fixes del agente sin re-auditar

Un fix de "rotación de refresh" puede romper logout. Si no re-auditas, no lo detectas.

**Fix**: Paso 6 es obligatorio. Chat nuevo para mirada fresca.

## Vulnerabilidades comunes en FastAPI + JWT

Para que las tengas en mente al auditar:

1. **HS256 con secret débil**: si `SECRET_KEY` es corto o default, se puede forjar tokens.
2. **Refresh token no rota**: reuse del mismo refresh = sesión infinita.
3. **`X-Active-Role` no validado**: user puede escalar a admin cambiando header.
4. **RBAC solo en routers, no en services**: si un service se llama desde otro lugar (job, internal API), no valida.
5. **Logout no revoca refresh**: solo access.
6. **Account lockout by username**: permite enumeración de usuarios.
7. **CORS con `*` y `allow_credentials=true`**: combinación insegura.
8. **Error messages revelan info**: "user not found" vs "invalid credentials".
9. **JWT en localStorage**: XSS lo lee. Debería ser httpOnly cookie.
10. **Rate limiting solo en login, no en refresh**: brute force de refresh tokens.

Para cada una, verifica en tu código si aplica.

## Siguiente caso

Continúa con [**11-case-optimization.md**](11-case-optimization.md) para optimización de performance.
