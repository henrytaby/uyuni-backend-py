# Manual Paso a Paso de Git: Flujo Completo de Implementación SaaS Multi-Tenant

> **Para quién es esta guía**: Para ti cuando trabajes etapa por etapa usando los chats de IA (`Chat A = Implementación` y `Chat B = Code Review`), sin arriesgar tu sistema actual en producción (`main`).

---

## 1. Entendiendo las 3 Ramas (el mapa mental)

```text
main (PRODUCCIÓN REAL — tu negocio actual)
  │
  ├──▶ [Paso 0] Housekeeping + CI básico (se queda en main)
  │
  └──▶ feat/saas-multitenant (RAMA INTEGRADORA — tu "laboratorio SaaS")
         │
         ├──▶ feat/saas-etapa-01      (Chat A implementa → Chat B revisa) ──▶ merge a feat/saas-multitenant
         ├──▶ feat/saas-etapa-01b-uow (Chat A implementa → Chat B revisa) ──▶ merge a feat/saas-multitenant
         ├──▶ feat/saas-etapa-02-rls  (Chat A implementa → Chat B revisa) ──▶ merge a feat/saas-multitenant
         ├──▶ feat/saas-etapa-03-auth ...
         ├──▶ feat/saas-etapa-04-rbac ...
         ├──▶ feat/saas-etapa-05-commerce ...
         ├──▶ feat/saas-etapa-06-sre ...
         └──▶ feat/saas-etapa-07-ops  ──▶ merge a feat/saas-multitenant
                                                 │
                                                 ▼ (cuando todo esté probado)
                                         merge final a main + tag v2.0.0-saas
```

### Por qué funciona así
1. **`main` nunca se rompe**: Tu tienda actual sigue funcionando y desplegando desde `main` mientras construyes el multi-tenant.
2. **`feat/saas-multitenant` acumula las etapas aprobadas**: Solo recibe código cuando una etapa ya pasó pruebas y el **Chat B (Review)** dio `APROBADO`. Puedes conectar esta rama a Render/Neon staging para probar todo en vivo.
3. **`feat/saas-etapa-XX` es desechable**: Si en cualquier etapa un chat se enreda o rompe algo, puedes borrar esa rama temporal sin haber dañado ni `feat/saas-multitenant` ni `main`.

---

## 2. Paso 0 — Cerrar el Housekeeping actual y preparar las ramas (Hacer UNA sola vez)

Justo ahora tienes en tu carpeta de trabajo los cambios del **Paso 0** (`README.md`, `.github/workflows/ci.yml`, borrado de `scripts/sync_sheets_novabox.py` y el ajuste en `tests/test_commerce.py`). Ejecuta esto en tu terminal dentro de `/opt/uyuni/uyuni-backend-py`:

```bash
# 1. Verifica en qué rama estás (debe decir: * main) y qué archivos cambiaron
git status

# 2. Prepara TODOS los cambios (incluyendo el archivo borrado y el nuevo .github/workflows/ci.yml)
git add -A

# 3. Guarda el commit en main
git commit -m "chore: remove legacy sync_sheets script and add basic CI workflow"

# 4. Sube main a GitHub (esto disparará automáticamente tu primer CI en la pestaña Actions de GitHub)
git push origin main

# 5. Crea una etiqueta (marcador) del último estado 100% single-tenant antes del SaaS
git tag pre-saas-single-tenant
git push origin pre-saas-single-tenant

# 6. Crea la rama integradora del proyecto SaaS y súbela a GitHub
git checkout -b feat/saas-multitenant
git push -u origin feat/saas-multitenant
```

> **Tip**: Entra a GitHub → pestaña **Actions** y verifica que el workflow `CI` de `main` salga en verde ✅.

---

## 3. Cómo funciona el ciclo de cada etapa (Chat A → Chat B → Git)

Todas las etapas siguen **exactamente los mismos 5 pasos**:

1. **Crear rama de la etapa** desde `feat/saas-multitenant`:
   ```bash
   git checkout feat/saas-multitenant
   git pull origin feat/saas-multitenant
   git checkout -b feat/saas-etapa-XX
   ```
2. **Chat A (Implementación)**: Abres un chat nuevo, pegas el **Prompt 1** de `ETAPA-XX-PROMPTS.md`. Cuando termine y te diga que `pytest`, `mypy` y `ruff` pasaron, guardas un commit de trabajo (o lo dejas en el working tree para que Chat B haga `git diff` — *consejo: déjalo sin commitear o haz commit antes de Chat B; si haces commit, Chat B compara `git diff feat/saas-multitenant...HEAD`*).
   - **Recomendación práctica**: **NO hagas commit aún antes del Chat B**, así el Chat B ve todo con `git status` y `git diff` al instante.
3. **Chat B (Code Review)**: Abres **otro chat nuevo limpio**, pegas el **Prompt 2** de `ETAPA-XX-PROMPTS.md`.
   - Si Chat B dice **`RECHAZADO`** (encontró errores o huecos): vuelves al Chat A, le pegas los hallazgos de Chat B para que los corrija, y vuelves a pedirle al Chat B que re-revise.
   - Si Chat B dice **`APROBADO`**: pasas al paso 4.
4. **Guardar e integrar la etapa aprobada**:
   ```bash
   git add -A
   git commit -m "feat(saas): etapa XX - descripcion"
   git push -u origin feat/saas-etapa-XX
   ```
   - Luego en GitHub abres un **Pull Request** de `feat/saas-etapa-XX` → **`feat/saas-multitenant`** *(fíjate bien que la rama base del PR sea `feat/saas-multitenant`, NO `main`!)*, verificas que GitHub Actions quede en verde ✅ y haces **Merge**.
   - *(Alternativa rápida local sin abrir PR en GitHub, aunque abrir PR es mejor porque corre CI)*:
     ```bash
     git checkout feat/saas-multitenant
     git merge --no-ff feat/saas-etapa-XX -m "merge: etapa XX aprobada"
     git push origin feat/saas-multitenant
     ```
5. **Limpiar la rama temporal y actualizar tablero**:
   ```bash
   git checkout feat/saas-multitenant
   git pull origin feat/saas-multitenant
   git branch -d feat/saas-etapa-XX
   ```
   Marca la etapa como `✅ Aprobada` en [`prompts/README.md`](./prompts/README.md).

---

## 4. Guía Etapa por Etapa (Comandos Exactos)

### Etapa 01 — Modelo SaaS, `role_id` y Migración de Datos
- **Archivo de prompts**: [ETAPA-01-PROMPTS.md](./prompts/ETAPA-01-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git checkout -b feat/saas-etapa-01
  ```
- **Implementar**: Chat A (Prompt 1) → **Revisar**: Chat B (Prompt 2).
- **Prueba extra recomendada antes de mergear**:
  - Crea un *branch* copia de tu base de datos en **Neon** (o restaura un dump en tu Postgres local `uyuni_test`) y ejecuta `MIGRATION_DATABASE_URL="..." venv/bin/alembic upgrade head` para medir cuántos segundos tarda y confirmar que tus ventas/productos quedan intactos en el **Tenant #1**.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(saas): stage 01 core SaaS models, role_id migration and tenant backfill"
  git push -u origin feat/saas-etapa-01
  # Crear PR hacia feat/saas-multitenant -> verificar CI verde -> Merge
  ```

---

### Etapa 01B (1.5) — `UnitOfWork` y Frontera Transaccional
- **Archivo de prompts**: [ETAPA-01B-PROMPTS.md](./prompts/ETAPA-01B-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-01b-uow
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "refactor(tx): stage 01B UnitOfWork and single-commit transaction boundary"
  git push -u origin feat/saas-etapa-01b-uow
  # PR hacia feat/saas-multitenant -> CI verde -> Merge
  ```

---

### Etapa 02 — Aislamiento ORM (incluyendo Bulk DML) + PostgreSQL RLS + CI
- **Archivo de prompts**: [ETAPA-02-PROMPTS.md](./prompts/ETAPA-02-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-02-rls
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Prueba extra clave**:
  - Esta etapa agrega `.github/workflows/` el job con `postgres:16` y la suite `tests/security_pg/`. Verifica que el PR en GitHub pase **ambos jobs** (SQLite + PostgreSQL RLS real con usuario sin `BYPASSRLS`) antes de hacer Merge.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(security): stage 02 fail-closed ORM hooks, PostgreSQL FORCE RLS and CI gate"
  git push -u origin feat/saas-etapa-02-rls
  # PR hacia feat/saas-multitenant -> verificar CI + security-pg verdes -> Merge
  ```

> **Hito de seguridad**: Con `01 + 01B + 02` aprobadas, ya tienes el núcleo de aislamiento multi-tenant funcionando y probado en PostgreSQL real.

---

### Etapa 03 — Autenticación Multi-Tenant, Refresh Rotation e Invitaciones
- **Archivo de prompts**: [ETAPA-03-PROMPTS.md](./prompts/ETAPA-03-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-03-auth
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(auth): stage 03 multi-tenant login, switch-tenant, refresh rotation and invitations"
  git push -u origin feat/saas-etapa-03-auth
  # PR hacia feat/saas-multitenant -> CI verde -> Merge
  ```

---

### Etapa 04 — RBAC por Tenant + `PlanGuard` + `QuotaService`
- **Archivo de prompts**: [ETAPA-04-PROMPTS.md](./prompts/ETAPA-04-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-04-rbac
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(rbac): stage 04 tenant RBAC, PlanGuard and atomic QuotaService"
  git push -u origin feat/saas-etapa-04-rbac
  # PR hacia feat/saas-multitenant -> CI verde -> Merge
  ```

---

### Etapa 05 — Módulos `commerce`, Idempotencia POS y Outbox
- **Archivo de prompts**: [ETAPA-05-PROMPTS.md](./prompts/ETAPA-05-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-05-commerce
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(commerce): stage 05 tenant sales sequences, POS idempotency, AI isolation and outbox"
  git push -u origin feat/saas-etapa-05-commerce
  # PR hacia feat/saas-multitenant -> CI verde -> Merge
  ```

---

### Etapa 06 — Redis, Worker `ARQ`, Security Headers, SRE y `/api/v1`
- **Archivo de prompts**: [ETAPA-06-PROMPTS.md](./prompts/ETAPA-06-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-06-sre
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(ops): stage 06 Redis cache/rate-limit, ARQ worker, SRE probes and API v1"
  git push -u origin feat/saas-etapa-06-sre
  # PR hacia feat/saas-multitenant -> CI verde -> Merge
  ```

---

### Etapa 07 — Offboarding, Exportación y Auditoría de Plataforma
- **Archivo de prompts**: [ETAPA-07-PROMPTS.md](./prompts/ETAPA-07-PROMPTS.md)
- **Crear rama**:
  ```bash
  git checkout feat/saas-multitenant
  git pull origin feat/saas-multitenant
  git checkout -b feat/saas-etapa-07-ops
  ```
- **Implementar**: Chat A → **Revisar**: Chat B.
- **Commit y merge a `feat/saas-multitenant`**:
  ```bash
  git add -A
  git commit -m "feat(platform): stage 07 tenant export, offboarding retention and platform admin audit"
  git push -u origin feat/saas-etapa-07-ops
  # PR hacia feat/saas-multitenant -> CI verde -> Merge
  ```

---

## 5. Qué hacer en situaciones reales del día a día

### Caso A — Necesitas arreglar un bug urgente en tu tienda (`main`) a mitad del proyecto
1. Asegúrate de no dejar cambios sin guardar en tu rama actual (o guárdalos temporalmente con `git stash push -m "wip"`).
2. Vuelve a `main`, arregla y sube el fix a producción:
   ```bash
   git checkout main
   git checkout -b fix/urgente-venta
   # ... arreglas el bug y corres pytest ...
   git add -A && git commit -m "fix: descripcion del fix"
   git checkout main && git merge --no-ff fix/urgente-venta
   git push origin main
   git branch -d fix/urgente-venta
   ```
3. Trae ese fix a tu rama SaaS para que no se pierda:
   ```bash
   git checkout feat/saas-multitenant
   git merge main
   git push origin feat/saas-multitenant
   ```
   *(Si ya estabas dentro de `feat/saas-etapa-XX`, luego haces `git checkout feat/saas-etapa-XX && git merge feat/saas-multitenant` y si habías usado stash: `git stash pop`).*

### Caso B — Chat A se equivocó mucho y quieres volver a empezar esa etapa limpia
Si todavía **no** hiciste commit en `feat/saas-etapa-XX`:
```bash
git restore .       # Deshace cambios en archivos modificados
git clean -fd       # Borra archivos nuevos sin seguimiento (migraciones/archivos nuevos de ese intento)
```
Si ya hiciste commit en esa rama temporal y quieres descartar toda la rama:
```bash
git checkout feat/saas-multitenant
git branch -D feat/saas-etapa-XX
git checkout -b feat/saas-etapa-XX
```

### Caso C — Verificar qué exactamente tocó Chat A antes de ir a Chat B
```bash
git status
git diff --stat
```

---

## 6. El Cutover Final a Producción (`feat/saas-multitenant` → `main`)

Cuando hayas terminado (o llegado al hito que decidas lanzar, mínimo `01`–`05` o `01`–`07`) y todo esté validado en staging (Render + Neon branch o Postgres local con copia real):

1. **Backup obligatorio de producción antes de tocar nada**:
   ```bash
   pg_dump -Fc -h <HOST_PROD> -U <USER_ADMIN> <DB_PROD> > backup_pre_saas_$(date +%Y%m%d_%H%M).dump
   ```
2. **Asegurar roles de PostgreSQL en producción (Oracle VPS)**:
   - Rol dueño/migraciones (`MIGRATION_DATABASE_URL`): ejecuta `alembic upgrade head`.
   - Rol runtime para FastAPI (`DATABASE_URL`): usuario `uyuni_app_user` con `NOSUPERUSER NOBYPASSRLS`.
3. **Merge final a `main` y etiqueta de lanzamiento**:
   ```bash
   git checkout main
   git pull origin main
   git merge --no-ff feat/saas-multitenant -m "release: uyuni SaaS multi-tenant v2.0.0"
   git tag v2.0.0-saas-multitenant
   git push origin main --tags
   ```
4. **En el servidor de producción**:
   - Actualizar `.env` con las nuevas variables (`MIGRATION_DATABASE_URL`, `ENFORCE_NON_BYPASS_DB_ROLE=true`, `APP_ENCRYPTION_KEY`, `REDIS_URL`, etc.).
   - Correr `MIGRATION_DATABASE_URL="..." venv/bin/alembic upgrade head`.
   - Reiniciar el servicio `systemd` de FastAPI (+ worker `ARQ` si estás en Etapa 6+).
   - Verificar `GET /health/ready` → `200 OK`, hacer login con tu usuario actual de tu tienda y comprobar que tus datos reales (`Tenant #1`) operan al 100%.

### Si algo fallara en el despliegue a producción (Plan de Retorno)
1. Detener el servicio FastAPI.
2. Restaurar el código anterior en producción (`git checkout pre-saas-single-tenant`).
3. Restaurar el snapshot `pg_restore` tomado en el punto 1.
4. Levantar nuevamente el servicio y verificar `/health`.
