# Final Regression Test Report: DataSentry

> **Report Date**: 2026-12-11  
> **Backend Suite**: `pytest -v` (`backend/tests/test_financial_security.py`, `test_llm_integration.py`, `test_reconciliation.py`)  
> **Frontend Build**: `tsc -b && vite build`  
> **Live Browser Verification**: `http://127.0.0.1:5173/` (`Approved -> Applied -> Verified` flow)

---

## 1. Automated Backend Regression Suite (`32 passed, 0 failed`)

### A. Financial Integrity & Security Tests (`tests/test_financial_security.py` — 16 test cases)
1. `test_decimal_monetary_precision`: Verified `0.10 + 0.20 = 0.30` exact Decimal arithmetic and Decimal string formatting in `llm_service.py` without binary `float` drift.
2. `test_llm_rejects_non_string_types_and_oversized_evidence` (4 cases): Verified rejection of integer/boolean text fields, non-string evidence array elements, and evidence strings exceeding 280 characters.
3. `test_llm_rejects_confidence_label_score_mismatch` (3 cases): Verified `High` (`<80`), `Medium` (`>79` or `<50`), and `Low` (`>49`) inconsistencies trigger `validation_error` + `deterministic_fallback`.
4. `test_gemini_empty_and_blocked_responses` (5 cases): Verified `promptFeedback.blockReason`, `finishReason="SAFETY"`, empty `candidates`, missing `parts`, and whitespace `text` trigger `blocked_response` / `empty_response` + `deterministic_fallback`.
5. `test_prompt_injection_delimiters_and_role_isolation`: Verified `systemInstruction` separation, untrusted-data warning, and angle-bracket escaping (`[/untrusted_transaction_data]`) on malicious bank descriptions.
6. `test_correction_workflow_states_and_original_record_preservation`: Verified premature `/apply-correction` returns `409`, `Approved` keeps run `"Pending Correction"` with open variance unchanged, `/apply-correction` creates `LedgerAdjustment` and transitions to `Applied`, `/verify` transitions to `Verified`, double-apply returns `409`, original `TransactionRecord` rows remain untouched, and `AuditEvent` logs `EXCEPTION_APPROVED`, `CORRECTION_APPLIED`, and `CORRECTION_VERIFIED`.
7. `test_production_configuration_validation`: Verified `ENVIRONMENT="production"` rejects default/short `SECRET_KEY`, `AUTH_MODE="demo"`, unsupported `LLM_PROVIDER`, and missing `LLM_API_KEY`.

### B. Gemini Integration & Diagnostics Tests (`tests/test_llm_integration.py` — 12 test cases)
- Verified successful Gemini 200 JSON response (`x-goog-api-key` header, `llm_gemini:gemini-3.5-flash-lite`), `403` invalid key (`auth_error`), `404` unsupported model (`unsupported_model`), `429` rate limit (`rate_limit`), 5 malformed JSON / schema cases, `ReadTimeout` (`timeout`), `deterministic_demo` labeling, `401` auth guard on `/api/diagnostics/*`, zero DB/audit mutation on connectivity test, and full orchestration calling Gemini with deterministic amounts preserved.

### C. Core Reconciliation Engine & Lifecycle Tests (`tests/test_reconciliation.py` — 4 test cases)
- Verified Decimal/date parsing, all discrepancy categories, invalid upload rejection, client isolation, explicit `Approved -> Applied -> Completed` lifecycle, `Rejected -> Resolved` flow, and CSV/XLSX/PDF report generation.

---

## 2. Frontend Production Build
- `tsc -b && vite build` passed with exit code `0`.

---

## 3. Live Browser Verification (`Approved -> Applied -> Verified`)
- Verified on `http://127.0.0.1:5173/reconciliation?runId=1` (`1440x900`) for `EXP-002`:
  - `Approved` -> **Apply Approved Correction** -> `Applied` + green **Posted Ledger Adjustment (`ADJ-0001`, `$145.00`, `GL 6415 — Wire / Settlement Variance`)** -> **Verify Applied Correction** -> `Verified` (`Verified by Arjun Mehta, CA`).
  - **0 console errors** and **0 failed network requests**.
  - Also fixed a minor post-verification UX issue in `ReconciliationPage.tsx` so `loadRunDetail` preserves the currently selected `exception_code` after decision/apply/verify actions.

---

## 4. Honest Remaining Production & Compliance Limitations
Passing these automated and browser regression tests **does not make this deployment production-ready**. Known gaps before real CA firm production custody include:
1. **Authentication & RBAC**: Local runtime uses `AUTH_MODE=demo` with a single associate user; production requires external IdP/SSO or hardened user management, password-reset email delivery, and multi-user segregation of duties (enforcing distinct preparer, approver, applier, and verifier accounts).
2. **Database & Migrations**: Local dev runs on SQLite (`datasentry.db`); production must use PostgreSQL with Alembic schema migrations (existing SQLite files created prior to `LedgerAdjustment` require recreation or migration).
3. **ERP Ledger Integration**: `LedgerAdjustment` records internal DataSentry adjustment entries and does not yet sync journal entries to external accounting software (Xero, QuickBooks, Tally, NetSuite).
4. **JSON Float Serialization Boundary**: Summary JSON and REST payloads serialize `Decimal` outputs as JSON numbers (`float`); high-value multi-currency ledgers should serialize amounts as exact decimal strings over the wire.
5. **Diagnostics Persistence**: `llm_diagnostics` is stored in-memory per FastAPI worker process and resets on restart.
