# LLM Connectivity Test Report: DataSentry

> **Test Date**: 2026-12-11  
> **Configured Provider**: `gemini`  
> **Configured Model**: `gemini-3.5-flash-lite`  
> **Endpoint Tested**: `POST https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent` (via `x-goog-api-key` header)

---

## 1. Existing Behavior vs. Implemented Diagnostic Utility

- **Previously**: DataSentry had no backend connectivity probe or observable diagnostic state; `GET /api/settings` reported `"llm_configured": true/false` solely from env var presence without ever testing provider reachability or model validity.
- **Implemented**:
  - `GET /api/diagnostics/llm-status` (JWT-authenticated) — returns current `LLMDiagnosticTracker` state (`not_configured`, `not_tested`, `connected`, `failed`, `unknown`).
  - `POST /api/diagnostics/llm-test` (JWT-authenticated) — executes `test_llm_connectivity()` against the configured `LLM_PROVIDER` and `LLM_MODEL` using a benign prompt (`"Reply with exact plain text: GEMINI API WORKING"`), returning `success`, `provider`, `model`, `response_preview`, `latency_ms`, `error_category`, and `safe_error_message` without modifying transactions, runs, or audit events.
  - `backend/scripts/test_gemini_live.py` — standalone CLI probe executing `test_llm_connectivity()` + one sample discrepancy investigation without printing `LLM_API_KEY`.

---

## 2. Tests Executed & Actual Results

### A. Sandboxed CLI Probe (Expected Network Block Verification)
- **Command**: `.\.venv\Scripts\python.exe scripts\test_gemini_live.py` (inside restricted sandbox)
- **Result**:
  - `success`: `false`
  - `error_category`: `"network_error"` (`ConnectError`)
  - `explanation_source`: `"deterministic_fallback"`
  - `status`: `"failed"`, `provider_contacted`: `false`
  - Verified zero secret leakage and clean `deterministic_fallback` behavior when network is unreachable.

### B. Unsandboxed Live CLI Connectivity Probe (`backend/scripts/test_gemini_live.py`)
- **Result**:
  - `Configured provider`: `gemini`
  - `Configured model`: `gemini-3.5-flash-lite`
  - `API key configured`: `True`
  - `success`: `true`
  - `response_preview`: `"GEMINI API WORKING"`
  - `latency_ms`: `3953`
  - `error_category`: `null`

### C. Live Authenticated UI Diagnostic Probe (`POST /api/diagnostics/llm-test`)
- **Trigger**: Clicked **Test Connection** on `http://127.0.0.1:5173/settings` while authenticated as `arjun.mehta@apexca.demo`.
- **Actual Observed Result**:
  - HTTP `200 OK`
  - `success`: `true`
  - `provider`: `"gemini"`
  - `model`: `"gemini-3.5-flash-lite"`
  - `response_preview`: `"GEMINI API WORKING"`
  - `latency_ms`: `1691`
  - UI updated from `Status: not_tested` to `Status: connected (1691 ms)` with toast notification `Connected to gemini:gemini-3.5-flash-lite (1691 ms).`
  - Verified **0** raw/partial API keys in DOM, response JSON, or server logs.

---

## 3. Security & Side-Effect Verification
- Unauthenticated `GET /api/diagnostics/llm-status` and `POST /api/diagnostics/llm-test` both return `HTTP 401` (verified in `test_llm_integration.py`).
- Automated test `test_diagnostic_endpoint_and_orchestration_integration` verified that `POST /api/diagnostics/llm-test` leaves `TransactionRecord`, `ReconciliationRun`, and `AuditEvent` row counts unchanged.
