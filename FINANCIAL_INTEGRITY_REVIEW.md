# Financial Integrity Review: DataSentry

> **Review Date**: 2026-12-11  
> **Scope**: Monetary precision (`Decimal` vs. `float`), deterministic preservation, LLM output schema enforcement, and production configuration hardening.

---

## Issue 1 — `float` Conversion in LLM Service & Orchestration Monetary Flows
- **Original Problem**: `llm_service.py` converted monetary inputs (`expected_amount`, `actual_amount`, `difference_amount`) using `float(...)` for deterministic explanations and prompt serialization; `orchestrator.py` converted `Decimal` values to `float(...)` before writing to SQLAlchemy `Numeric(14, 2)` columns and recalculating remaining variance.
- **Root Cause**: Convenience `float(...)` casting introduced IEEE-754 binary floating-point rounding exposure across currency formatting, variance summation, and ORM persistence.
- **Files Changed**:
  - `backend/app/agents/llm_service.py`
  - `backend/app/agents/orchestrator.py`
- **Fix Implemented**:
  - Added `_to_decimal()` in `llm_service.py` and `_to_dec()` in `orchestrator.py` using `Decimal(..., ROUND_HALF_UP)` to `0.01`.
  - Updated `_deterministic_investigation()`, `_sanitize_context_for_prompt()`, `execute_reconciliation_pipeline()`, `apply_exception_decision()`, `apply_approved_correction()`, and `reinvestigate_single_exception()` to compute and format monetary values strictly in `Decimal`, passing `Decimal` objects directly into SQLAlchemy `Numeric(14, 2)` columns.
  - Formatted prompt monetary amounts as fixed 2-decimal `Decimal` strings (`"12595.00"`).
- **Test Proving the Fix**: `test_decimal_monetary_precision` and `test_correction_workflow_states_and_original_record_preservation` in `backend/tests/test_financial_security.py`.
- **Remaining Limitations**:
  - JSON summary fields in `ReconciliationRun.summary_json` and REST JSON API responses serialize monetary numbers as JSON `float` for frontend chart/locale compatibility (`Number.toLocaleString`). For multi-currency or >15-digit institutional sums, JSON API fields should be serialized as exact fixed-point decimal strings.
  - SQLite (`datasentry.db`) stores `Numeric` values internally as `REAL`/affinity types unless migrated to PostgreSQL `NUMERIC(14, 2)`.

---

## Issue 2 — Loose LLM Output Coercion & Confidence Inconsistency
- **Original Problem**: `LLMInvestigationOutput` allowed non-string list elements in `additional_evidence` via `str(item)`, lacked upper length bounds per evidence item, did not enforce `StrictStr` on text fields, and accepted inconsistent pairs like `confidence_label="High"` with `confidence_score=35`.
- **Root Cause**: Implicit coercion in validators and missing cross-field model validation.
- **Files Changed**:
  - `backend/app/agents/llm_service.py`
- **Fix Implemented**:
  - Enforced `StrictStr` and `isinstance(..., str)` checks on `possible_explanation`, `recommended_action`, `confidence_label`, and every element of `additional_evidence`.
  - Enforced `3 <= len(item) <= 280` per evidence item (max 3 items).
  - Added `@model_validator` enforcing `High` (`80–100`), `Medium` (`50–79`), and `Low` (`0–49`).
- **Test Proving the Fix**: `test_llm_rejects_non_string_types_and_oversized_evidence` (4 parameterized cases) and `test_llm_rejects_confidence_label_score_mismatch` (3 parameterized cases) in `backend/tests/test_financial_security.py`.
- **Remaining Limitations**: Validation ensures structural and range integrity of the AI explanation, not semantic accounting correctness; human review remains mandatory.

---

## Issue 3 — Unhandled Empty, Blocked, or Unexpected Gemini Envelopes
- **Original Problem**: `_call_gemini` and `test_llm_connectivity` accessed `data["candidates"][0]["content"]["parts"][0]["text"]` directly without checking `promptFeedback.blockReason`, `finishReason`, empty `candidates`, or missing `text` parts.
- **Root Cause**: Optimistic dictionary indexing assuming a populated single candidate.
- **Files Changed**:
  - `backend/app/agents/llm_service.py`
- **Fix Implemented**:
  - Extracted `_extract_gemini_text()` to explicitly classify `promptFeedback.blockReason` / `finishReason` safety blocks as `blocked_response`, empty `candidates` / `parts` / whitespace `text` as `empty_response`, and malformed payloads as `invalid_json`, triggering `deterministic_fallback` cleanly.
- **Test Proving the Fix**: `test_gemini_empty_and_blocked_responses` (5 parameterized cases) in `backend/tests/test_financial_security.py`.
- **Remaining Limitations**: Multi-candidate ranking or safety-setting tuning is not exposed in UI settings.

---

## Issue 4 — Production Configuration & Secret Exposure Risks
- **Original Problem**: Default dev `SECRET_KEY` and `AUTH_MODE="demo"` were permitted regardless of environment, and `.gitignore` was missing at the repository root.
- **Root Cause**: No startup/settings environment guard for `ENVIRONMENT="production"` and no root `.gitignore`.
- **Files Changed**:
  - `backend/app/core/config.py`
  - `.gitignore`
- **Fix Implemented**:
  - Added `ENVIRONMENT` (`development | staging | production`) and `@model_validator` on `Settings` rejecting default/short `SECRET_KEY` (`<32` chars), `AUTH_MODE="demo"`, unsupported `LLM_PROVIDER`, or missing `LLM_API_KEY` in production.
  - Created `.gitignore` excluding `.env`, `backend/.env`, `*.db`, `backend/storage/`, `.venv/`, `node_modules/`, and logs.
- **Test Proving the Fix**: `test_production_configuration_validation` in `backend/tests/test_financial_security.py`.
- **Remaining Limitations**: Local runtime still runs with `AUTH_MODE="demo"`, SQLite, and single-process in-memory `llm_diagnostics`; production deployment requires PostgreSQL, Alembic migrations, HTTPS termination, and external IdP/SSO or hardened password policy.
