# Gemini Integration Audit: DataSentry

> **Audit Date**: 2026-12-11  
> **Target Stack**: FastAPI, Python 3.13, httpx, Pydantic Settings  
> **Files Audited**: `backend/app/core/config.py`, `backend/app/agents/llm_service.py`, `backend/app/agents/orchestrator.py`, `backend/app/api/operations.py`, `frontend/src/components/EvidenceInspector.tsx`, `frontend/src/pages/SettingsPage.tsx`

---

## 1. Existing Behavior (Pre-Audit Findings)

1. **Environment Loading & Configuration (`backend/app/core/config.py`)**:
   - `Settings.model_config` originally specified `env_file=".env"`, which depended on the current working directory (`CWD`).
   - Neither `DATASENTRY/.env` nor `DATASENTRY/backend/.env` existed; instead, `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, and `LLM_API_KEY` had been placed into `.env.example`, which Pydantic Settings does not load.
   - As a result, at runtime `settings.LLM_PROVIDER` defaulted to `"none"`, `settings.LLM_MODEL` defaulted to `"gpt-4o-mini"`, and `settings.is_llm_configured` evaluated to `False`.

2. **API Key Handling & Request Construction (`backend/app/agents/llm_service.py`)**:
   - `_call_gemini()` originally appended the API key directly to the request URL (`?key={settings.LLM_API_KEY}`), risking credential leakage in `httpx` exception traces or server logs.
   - `_call_gemini()` fell back to `"gemini-2.0-flash"` if `LLM_MODEL` was empty, rather than `gemini-3.5-flash-lite`.

3. **Silent Exception Swallowing & Ambiguous Fallback (`backend/app/agents/llm_service.py`)**:
   - `investigate_with_llm_or_demo()` wrapped provider calls in `except Exception: pass`, silently swallowing HTTP 401/403 auth failures, 404 unsupported models, 429 rate limits, network timeouts, and malformed JSON.
   - On failure, it called `_deterministic_investigation(context)` which hardcoded `"explanation_source": "deterministic_demo"`—making failed LLM requests indistinguishable from intentional unconfigured Demo Mode.

4. **Model Output Validation (`backend/app/agents/llm_service.py`)**:
   - `_call_gemini()` only ran `json.loads(text)` and loose `.get(...)` coercions (`str(...)`, `int(...)`), failing to reject out-of-range `confidence_score` values, invalid `confidence_label` strings, boolean coercion, or missing required keys.

5. **Observability & Frontend Source Rendering (`operations.py`, `EvidenceInspector.tsx`, `SettingsPage.tsx`)**:
   - No diagnostic state tracker or protected connectivity endpoint existed; `SettingsPage.tsx` inferred LLM readiness solely from `settings.is_llm_configured`.
   - `EvidenceInspector.tsx` rendered any source other than `"deterministic_demo"` as `"AI Investigation (...)"`, which would mislabel `"deterministic_fallback"` as AI-generated.
   - No single-discrepancy UI action existed to trigger and trace agent investigation on a selected exception without re-running an entire file upload cycle.

---

## 2. Changes Implemented

1. **Deterministic `.env` Resolution & Model Defaults (`backend/app/core/config.py`)**:
   - Configured `env_file` to load both `ROOT_DIR / ".env"` and `BACKEND_DIR / ".env"` (with process environment variables preserving highest precedence).
   - Added `effective_llm_model` property defaulting Gemini to `gemini-3.5-flash-lite` when `LLM_MODEL` is unset.
   - Copied the configured Gemini runtime values into `backend/.env` and sanitized `.env.example` back to empty `LLM_API_KEY=`.

2. **Header-Based Auth, Secret Scrubbing & Strict Validation (`backend/app/agents/llm_service.py`)**:
   - Moved Gemini authentication from URL query param to the `x-goog-api-key` HTTP header.
   - Added `_redact_secrets()` to scrub keys and auth headers from all error messages and logs.
   - Added Pydantic `LLMInvestigationOutput` validator checking `possible_explanation`, `confidence_label` (`High|Medium|Low`), `confidence_score` (`int` 0–100, rejecting booleans/floats), `recommended_action`, and `additional_evidence`.

3. **Observable Diagnostic State & Explicit Fallback (`backend/app/agents/llm_service.py`)**:
   - Added thread-safe in-memory `LLMDiagnosticTracker` (`llm_diagnostics`) distinguishing `not_configured`, `not_tested`, `connected`, `failed`, and `unknown`.
   - Classified failures into explicit categories (`auth_error`, `unsupported_model`, `rate_limit`, `timeout`, `network_error`, `invalid_json`, `validation_error`, `provider_error`).
   - Replaced silent `except Exception: pass` with structured logging and explicit `"deterministic_fallback"` source labeling.

4. **Orchestration, Protected Diagnostics & UI Distinction (`orchestrator.py`, `operations.py`, `EvidenceInspector.tsx`, `SettingsPage.tsx`)**:
   - Added `GET /api/diagnostics/llm-status` and `POST /api/diagnostics/llm-test` (protected by `Depends(get_current_user)`).
   - Added correlation `trace_id` logging across `orchestrator.py` and added `POST /api/exceptions/{exception_id}/investigate` (`reinvestigate_single_exception`) with `"Re-investigate"` action in `EvidenceInspector.tsx`.
   - Updated `EvidenceInspector.tsx` to explicitly distinguish `deterministic_demo`, `deterministic_fallback`, and `llm_gemini:...`.
   - Updated `SettingsPage.tsx` to show live diagnostic state and a `"Test Connection"` button.

---

## 3. Unresolved Issues & Operational Notes
- Historical exceptions persisted in SQLite *before* `backend/.env` was created still retain their original `"deterministic_demo"` source until re-investigated (`Re-investigate` button) or re-run; newly executed runs and re-investigations invoke Gemini live.
- Diagnostic health state (`llm_diagnostics`) is stored in-memory per backend worker process and resets to `"not_tested"` on server restart until the first probe or investigation call.
