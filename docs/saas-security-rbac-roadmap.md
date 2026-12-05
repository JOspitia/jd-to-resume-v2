# Runbook de Implementación SaaS: Seguridad, Auth, RBAC y Cobro por Uso

> **Propósito**: Guía paso a paso ejecutable por una IA o desarrollador para convertir `jd-to-resume` en un SaaS comercial con **Supabase Auth + RBAC + Créditos atómicos + Pagos + Aislamiento Multi-Tenant**.

---

## Contexto Actual e Invariantes (NO ROMPER)

1. **Modo de compatibilidad para tests y desarrollo local (`SAAS_AUTH_ENABLED`)**:
   - Actualmente todos los tests en `backend/tests/` (`test_generate_endpoint_e2e.py`, `test_jobs_router.py`, `test_analyze_ats_endpoint_e2e.py`, etc.) llaman a los endpoints **sin** header `Authorization`.
   - **Regla obligatoria**: introducir la bandera `SAAS_AUTH_ENABLED` (default `"0"` en entorno de test / local sin configurar, `"1"` en producción). Cuando esté desactivada, `get_current_user` devuelve un usuario sintético local (`id="00000000-0000-0000-0000-000000000000"`, `role="admin"`, `permissions=ALL`) y las funciones de billing pasan en modo *no-op* (o usan un `BillingRepository` en memoria para tests unitarios). Así los **+40 archivos de tests existentes nunca se rompen** mientras se implementa la capa SaaS.
2. **Rutas que deben permanecer públicas siempre**:
   - `GET /`
   - `GET /api/health`
   - `GET /api/design-options`
   - `GET /api/billing/plans`
   - `POST /api/billing/webhook/{provider}` (autenticado por firma HMAC del proveedor, NO por JWT de usuario).

---

## Fase S1: Esquema SQL, RBAC, Triggers y RPC Atómico en Supabase

### Archivos a crear
- `backend/migrations/001_saas_rbac_and_billing.sql` (para ejecutar en Supabase SQL Editor)

### Paso S1.1 — Tablas, Semilla de Roles/Permisos y Políticas RLS

```sql
-- ==========================================
-- 1. RBAC: Roles y Permisos
-- ==========================================
CREATE TABLE IF NOT EXISTS roles (
    name TEXT PRIMARY KEY,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS permissions (
    code TEXT PRIMARY KEY,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS role_permissions (
    role_name TEXT NOT NULL REFERENCES roles(name) ON DELETE CASCADE,
    permission_code TEXT NOT NULL REFERENCES permissions(code) ON DELETE CASCADE,
    PRIMARY KEY (role_name, permission_code)
);

INSERT INTO roles (name, description) VALUES
    ('free', 'Usuario gratuito con saldo inicial'),
    ('starter', 'Plan básico de créditos'),
    ('pro', 'Plan profesional con límites ampliados'),
    ('admin', 'Administrador de plataforma')
ON CONFLICT (name) DO NOTHING;

INSERT INTO permissions (code, description) VALUES
    ('cv:generate', 'Generar CV adaptado con IA y PDF'),
    ('cv:audit', 'Ejecutar auditoría ATS'),
    ('cv:render', 'Re-renderizar YAML a PDF'),
    ('cover_letter:generate', 'Generar carta de presentación'),
    ('jobs:search', 'Buscar vacantes en portales'),
    ('jobs:deep_match', 'Ejecutar Deep Match con IA'),
    ('jobs:saved_searches', 'Gestionar búsquedas guardadas'),
    ('admin:manage', 'Gestionar usuarios, roles y ajustes de créditos')
ON CONFLICT (code) DO NOTHING;

-- Asignar permisos por rol
INSERT INTO role_permissions (role_name, permission_code)
SELECT r.name, p.code
FROM roles r CROSS JOIN permissions p
WHERE r.name IN ('free', 'starter', 'pro')
  AND p.code <> 'admin:manage'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (role_name, permission_code)
SELECT 'admin', code FROM permissions
ON CONFLICT DO NOTHING;

-- ==========================================
-- 2. Perfiles y Saldo de Créditos
-- ==========================================
CREATE TABLE IF NOT EXISTS profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    role TEXT NOT NULL REFERENCES roles(name) DEFAULT 'free',
    credits_balance INTEGER NOT NULL DEFAULT 5 CHECK (credits_balance >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Trigger automático al registrarse un usuario en Supabase Auth
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public
AS $$
BEGIN
    INSERT INTO public.profiles (id, email, role, credits_balance)
    VALUES (NEW.id, COALESCE(NEW.email, ''), 'free', 5)
    ON CONFLICT (id) DO NOTHING;

    INSERT INTO public.credit_ledger (user_id, delta, balance_after, action, reference_id)
    VALUES (NEW.id, 5, 5, 'signup_bonus', NEW.id::text);

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- ==========================================
-- 3. Ledger Contable, Pagos y Auditoría
-- ==========================================
CREATE TABLE IF NOT EXISTS credit_ledger (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    delta INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    action TEXT NOT NULL,
    reference_id TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_credit_ledger_user_created
    ON credit_ledger (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS payment_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    external_id TEXT UNIQUE NOT NULL,
    user_id UUID NOT NULL REFERENCES profiles(id),
    provider TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    credits_granted INTEGER NOT NULL,
    status TEXT NOT NULL,
    raw_payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS security_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NULL,
    action TEXT NOT NULL,
    ip_address TEXT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ==========================================
-- 4. RLS (Row Level Security)
-- ==========================================
ALTER TABLE profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE credit_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE payment_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_audit_logs ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users read own profile" ON profiles
    FOR SELECT USING (auth.uid() = id);

CREATE POLICY "Users read own ledger" ON credit_ledger
    FOR SELECT USING (auth.uid() = user_id);

CREATE POLICY "Users read own payments" ON payment_events
    FOR SELECT USING (auth.uid() = user_id);
-- Nota: Ninguna política permite INSERT/UPDATE/DELETE desde cliente (anon/authenticated).
-- Todo cambio de saldo/rol ocurre vía SERVICE_ROLE_KEY en el backend.
```

### Paso S1.2 — Funciones RPC Atómicas (`consume_credits` y `grant_credits`)

```sql
CREATE OR REPLACE FUNCTION consume_credits(
    p_user_id UUID,
    p_amount INTEGER,
    p_action TEXT,
    p_reference_id TEXT DEFAULT NULL
)
RETURNS TABLE (success BOOLEAN, new_balance INTEGER)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_balance INTEGER;
BEGIN
    IF p_amount <= 0 THEN
        SELECT credits_balance INTO v_balance FROM profiles WHERE id = p_user_id;
        RETURN QUERY SELECT TRUE, COALESCE(v_balance, 0);
        RETURN;
    END IF;

    SELECT credits_balance INTO v_balance
    FROM profiles
    WHERE id = p_user_id AND is_active = TRUE
    FOR UPDATE;

    IF NOT FOUND OR v_balance < p_amount THEN
        RETURN QUERY SELECT FALSE, COALESCE(v_balance, 0);
        RETURN;
    END IF;

    v_balance := v_balance - p_amount;

    UPDATE profiles
    SET credits_balance = v_balance, updated_at = NOW()
    WHERE id = p_user_id;

    INSERT INTO credit_ledger (user_id, delta, balance_after, action, reference_id)
    VALUES (p_user_id, -p_amount, v_balance, p_action, p_reference_id);

    RETURN QUERY SELECT TRUE, v_balance;
END;
$$;

CREATE OR REPLACE FUNCTION grant_credits(
    p_user_id UUID,
    p_amount INTEGER,
    p_action TEXT,
    p_reference_id TEXT DEFAULT NULL
)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_balance INTEGER;
BEGIN
    UPDATE profiles
    SET credits_balance = credits_balance + p_amount, updated_at = NOW()
    WHERE id = p_user_id
    RETURNING credits_balance INTO v_balance;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Profile % not found', p_user_id;
    END IF;

    INSERT INTO credit_ledger (user_id, delta, balance_after, action, reference_id)
    VALUES (p_user_id, p_amount, v_balance, p_action, p_reference_id);

    RETURN v_balance;
END;
$$;
```

---

## Fase S2: Verificación JWT y Dependencias FastAPI (`CurrentUser`, `require_permission`)

### Archivos a crear / modificar
- Crear: `backend/domain/auth.py`
- Crear: `backend/ports/billing_repo.py`
- Crear: `backend/adapters/auth/supabase_jwt.py`
- Crear: `backend/routes/deps.py`
- Modificar: `backend/requirements.txt` (`pyjwt[crypto]>=2.8.0`, `supabase>=2.0.0`)

### Paso a paso

#### Paso S2.1 — Entidad `AuthenticatedUser` en `backend/domain/auth.py`
```python
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str
    role: str
    permissions: frozenset[str]
    credits_balance: int
    is_active: bool = True

    def has_permission(self, permission: str) -> bool:
        return self.role == "admin" or permission in self.permissions
```

#### Paso S2.2 — Decodificador JWT en `backend/adapters/auth/supabase_jwt.py`
1. Soportar verificación por `SUPABASE_JWT_SECRET` (algoritmo `HS256`) o `PyJWKClient` (`ES256`/`RS256` vía `f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json"`).
2. Validar `audience="authenticated"`.
3. En caso de `jwt.ExpiredSignatureError` → lanzar `TokenExpiredError`.
4. En caso de `jwt.InvalidTokenError` → lanzar `InvalidTokenError`.

#### Paso S2.3 — Dependencias en `backend/routes/deps.py`
1. `async def get_current_user(request: Request) -> AuthenticatedUser`:
   - Si `os.getenv("SAAS_AUTH_ENABLED", "0") != "1"`: retornar usuario local de desarrollo/tests.
   - Leer header `Authorization: Bearer <token>`. Si falta o no empieza con `"Bearer "` → `HTTPException(401, detail="missing_bearer_token")`.
   - Verificar token con `supabase_jwt.verify(token)`. Si expiró → `HTTPException(401, detail="token_expired")`.
   - Cargar perfil + permisos de `profiles` + `role_permissions` (con caché TTL 30 s en memoria).
   - Si `not user.is_active` → `HTTPException(403, detail="account_disabled")`.
2. `def require_permission(permission: str)`:
   ```python
   def _checker(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
       if not user.has_permission(permission):
           raise HTTPException(status_code=403, detail=f"missing_permission:{permission}")
       return user
   return _checker
   ```

### Caminos Tristes y Fallbacks
- **Reloj ligeramente desfasado entre Supabase y backend**: pasar `leeway=10` (10 segundos) a `jwt.decode(...)`.
- **Usuario recién registrado cuyo trigger aún tarda unos ms**: si el JWT es válido pero `profiles` aún no devuelve fila, reintentar una vez tras `150 ms` o crear el perfil *on-demand* con `role='free'`.

---

## Fase S3: Cobro por Uso Atómico y Reembolso Automático

### Archivos a crear / modificar
- Crear: `backend/application/services/billing_service.py`
- Crear: `backend/adapters/persistence/supabase_billing_repo.py`
- Crear: `backend/adapters/persistence/memory_billing_repo.py` (para tests y `SAAS_AUTH_ENABLED=0`)
- Modificar: `backend/routes/generate_router.py`, `backend/routes/audit_router.py`, `backend/routes/cover_letter_router.py`, `backend/routes/jobs_router.py`

### Paso a paso

#### Paso S3.1 — Costos configurables en `backend/application/services/billing_service.py`
```python
ACTION_COSTS: dict[str, int] = {
    "cv_generate": 3,
    "cv_audit": 2,
    "cover_letter": 2,
    "job_match": 2,
    "job_search": 0,   # 0 en caché o configurable por plan
    "cv_render": 0,
}
```
Implementar `BillingService`:
- `charge(user_id: str, action: str, reference_id: str) -> int`:
  - Llama a `repo.consume_credits(user_id, cost, action, reference_id)`.
  - Si falla → lanza `InsufficientCreditsError(required=cost, balance=balance)` → el router responde `HTTPException(402, detail={"error": "insufficient_credits", "required": cost, "balance": balance})`.
- `refund(user_id: str, action: str, reference_id: str) -> None`:
  - Llama a `repo.grant_credits(user_id, cost, "refund", reference_id)`.
  - Envolver en `try/except Exception` y loguear `logger.critical("REFUND_FAILED user=%s action=%s ref=%s", ...)` si falla Supabase (nunca ocultar el error original de negocio).

#### Paso S3.2 — Integración en endpoints con SSE (`/api/generate`, `/api/analyze-ats`)
- **IMPORTANTE sobre Streaming SSE**:
  - Reservar los créditos (`billing.charge(...)`) **ANTES** de devolver `StreamingResponse(...)`. Si no tiene créditos, responde `402` limpio antes de abrir el stream.
  - Dentro del generador `async def event_stream()`:
    ```python
    charged = True
    try:
        async for event in pipeline(...):
            yield event
    except Exception as exc:
        if charged:
            billing.refund(user.id, "cv_generate", request_id)
        yield sse_error(str(exc))
    ```
  - También hacer `refund` si el pipeline emite un evento de error fatal antes de producir el PDF final!

### Caminos Tristes y Fallbacks
- **5 clics paralelos con saldo 3**: Postgres `FOR UPDATE` garantiza que 1 petición cobra (saldo 0) y las 4 restantes reciben `402`.
- **LLM devuelve 503 o timeout**: el `except` ejecuta `billing.refund` y el usuario recupera sus créditos automáticamente.
- **Usuario desconecta el navegador (`asyncio.CancelledError`) a mitad del stream antes de entregar PDF**: capturar `CancelledError`, reembolsar si aún no se generó el PDF y re-lanzar `CancelledError`.

---

## Fase S4: Aislamiento Multi-Tenant (CVs, PDFs, Búsquedas y Rate Limit por Plan)

### Archivos a modificar
- `backend/application/services/cv_text_store.py`
- `backend/application/services/saved_search_store.py`
- `backend/ports/resume_storage.py` y `backend/adapters/storage/filesystem_storage.py`
- `backend/routes/assets_router.py`
- `backend/application/rate_limit.py`

### Paso a paso

#### Paso S4.1 — `CvTextStore` con propiedad por `user_id`
1. Cambiar `self._entries: dict[str, tuple[float, str, str | None]] = {}` (`(stored_at, text, owner_user_id)`).
2. `put(self, text: str, *, owner_id: str | None = None) -> str`
3. `get(self, cv_id: str, *, owner_id: str | None = None) -> str | None`:
   - Si `entry_owner is not None and owner_id is not None and entry_owner != owner_id`: retornar `None` (mismo comportamiento que "no encontrado" -> `404`).

#### Paso S4.2 — PDFs aislados por `user_id`
1. En `FilesystemStorage`: permitir `namespace: str = "shared"` (pasar `user.id` en rutas autenticadas): guardar en `OUTPUT_DIR / namespace / filename`.
2. En `GET /api/download/{filename}` (`backend/routes/assets_router.py`): exigir `user: AuthenticatedUser = Depends(get_current_user)` (cuando `SAAS_AUTH_ENABLED=1`) y leer desde el namespace `user.id` (o si `user.role == "admin"`, permitir inspección).
3. En la nube (múltiples instancias): implementar `SupabaseStorageAdapter` sobre `ResumeStorage` usando Bucket privado `resumes` con ruta `{user_id}/{filename}` y URL firmada de 15 minutos (`create_signed_url`).

#### Paso S4.3 — Rate Limit por Usuario y Plan (`backend/application/rate_limit.py`)
Agregar parámetro opcional `subject: str | None = None` y `plan: str | None = None` a `enforce_rate_limit(request, scope, limit=None, subject=None, plan=None)`:
- Límites por defecto por rol: `{"free": "5/minute", "starter": "15/minute", "pro": "40/minute", "admin": "120/minute"}`.
- Si `subject` está presente, la clave es `f"{scope}:user:{subject}"` (evita que 20 usuarios detrás de la misma NAT/oficina compartan el límite de IP).

---

## Fase S5: Pagos, Webhooks Idempotentes y Frontend SaaS

### Paso a paso

#### Paso S5.1 — `backend/routes/billing_router.py`
1. `GET /api/billing/me` (autenticado): retorna `{ "email", "role", "credits_balance", "permissions", "recent_ledger" }`.
2. `GET /api/billing/plans` (público): lista paquetes de créditos (`starter_25`, `pro_100`, `business_300`).
3. `POST /api/billing/checkout` (autenticado): crea sesión de pago en Wompi / MercadoPago / Stripe enviando `reference = f"{user.id}:{plan_id}:{uuid4().hex[:8]}"` o `metadata={"user_id": user.id, "plan_id": plan_id}`.
4. `POST /api/billing/webhook/{provider}`:
   - **Paso 1**: Leer raw body (`await request.body()`) y verificar firma (`HMAC-SHA256` en Wompi / `Stripe-Signature` en Stripe). Si falla → `401` + registrar en `security_audit_logs`.
   - **Paso 2**: Extraer `external_id`, `status`, `user_id`, `plan_id`.
   - **Paso 3**: Si `status != "approved"`, registrar o ignorar y responder `200`.
   - **Paso 4**: Intentar `INSERT INTO payment_events (external_id, ...)`. Si lanza error de clave única (`23505` unique violation) → ya fue procesado; responder `200 {"status": "duplicate_ignored"}`.
   - **Paso 5**: Ejecutar `grant_credits(user_id, credits_granted, "topup", external_id)`.

#### Paso S5.2 — Frontend (`frontend/src/`)
1. Instalar `@supabase/supabase-js` en `frontend/`.
2. Crear `frontend/src/lib/supabase.ts` (`VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`).
3. Crear `frontend/src/hooks/useAuth.ts` + componente `AuthModal.tsx` / `CreditsBadge.tsx` (en el header de `ToolApp.tsx` mostrando créditos restantes + botón *"Recargar"*).
4. En `frontend/src/lib/api.ts` y `frontend/src/lib/jobsApi.ts`:
   - Inyectar header `Authorization: Bearer ${token}` en cada petición.
   - Si responde `401`: intentar `supabase.auth.refreshSession()` una vez y reintentar.
   - Si responde `402`: abrir modal de *"Sin créditos suficientes — Recargar plan"* sin borrar el formulario del usuario.

#### Paso S5.3 — Panel Admin (`backend/routes/admin_router.py`)
Proteger todo el router con `dependencies=[Depends(require_permission("admin:manage"))]`:
- `GET /api/admin/users?q=&limit=50`
- `POST /api/admin/users/{user_id}/credits` (`{"delta": 20, "reason": "soporte_ticket_123"}`) — guarda en `credit_ledger` y `security_audit_logs`.
- `PATCH /api/admin/users/{user_id}` (`{"role": "pro", "is_active": true}`) — registra en `security_audit_logs`.

---

## Tests Obligatorios del Módulo SaaS

Crear `backend/tests/test_saas_auth_and_billing.py`:
1. `test_protected_endpoint_rejects_missing_and_expired_jwt_when_auth_enabled` (`401`).
2. `test_missing_permission_returns_403` (`free` intentando `/api/admin/users`).
3. `test_insufficient_credits_returns_402_and_does_not_call_llm`.
4. `test_llm_failure_automatically_refunds_credits`.
5. `test_parallel_requests_cannot_overdraft_credits` (concurrencia sobre `MemoryBillingRepo`).
6. `test_webhook_is_idempotent_for_duplicate_external_id`.
7. `test_user_a_cannot_read_user_b_cv_or_pdf` (`404`).

### Comandos de verificación
```powershell
Push-Location backend
.\venv\Scripts\python.exe -m pytest tests\test_saas_auth_and_billing.py -q
.\venv\Scripts\python.exe -m pytest -q
Pop-Location
```
