# Agent Invocation Trace: DataSentry

> **Verification Date**: 2026-12-11  
> **Traced Model**: `gemini` / `gemini-3.5-flash-lite`  
> **Trace Mechanisms**: Python `datasentry.agent.*` structured logs with `trace_id`, `AgentExecutionLog` DB rows, and live UI Evidence Inspector updates.

---

## 1. Existing vs. Instrumented Path

- **Previously**: Discrepancy investigation ran only inside Stage 6 of `execute_reconciliation_pipeline()` (`orchestrator.py`), used no correlation `trace_id`, swallowed exceptions silently, and had no single-discrepancy investigation endpoint.
- **Implemented**:
  - Added correlation `trace_id` propagation across both batch Stage 6 reconciliation runs (`execute_reconciliation_pipeline`) and single-discrepancy UI re-investigation (`reinvestigate_single_exception` via `POST /api/exceptions/{exception_id}/investigate`).
  - Every stage emits structured log markers (`discrepancy_selected`, `agent_invoking_investigation_service`, `investigation_initiated`, `llm_request_dispatched`, `llm_response_received`, `llm_response_validated`, `investigation_completed`) and records `trace_id`, `explanation_source`, `latency_ms`, and `fallback_error_category` in `AgentExecutionLog`.

---

## 2. Verified Live End-to-End Trace (UI -> FastAPI -> Agent -> Gemini -> UI)

Executed live in the browser at `http://127.0.0.1:5173/reconciliation?runId=1` (`1440x900`):

1. **Discrepancy Selected**:
   - User selected `EXP-001` (*Clearing date variance (4d): WIRE IN - VANGUARD SUPPLY CHAIN*, `$15,800.00`, initially `Deterministic Demo Mode (No LLM Key Configured)` from earlier pre-`.env` seed).
2. **Investigation Initiated**:
   - User clicked **Re-investigate** in `EvidenceInspector.tsx`, sending authenticated `POST /api/exceptions/1/investigate` (`HTTP 200 OK`).
3. **Agent Invokes Investigation Service**:
   - `reinvestigate_single_exception()` in `backend/app/agents/orchestrator.py` generated correlation ID `REC-2026-1101-EXP-001-a3cedb05` and called `investigate_with_llm_or_demo(ctx, correlation_id=...)`.
4. **Gemini API Request**:
   - `_call_gemini()` dispatched `POST https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent` with `x-goog-api-key` header and `responseMimeType: "application/json"`.
5. **Gemini Response Received**:
   - Upstream returned `HTTP 200 OK` in `2219 ms`.
6. **Response Parsed and Validated**:
   - `_parse_and_validate_output()` validated JSON against `LLMInvestigationOutput` (`confidence_label="High"`, `confidence_score=95`, non-empty `possible_explanation`, `recommended_action`, and `additional_evidence`).
   - Deterministic `expected_amount` (`15800.0`), `actual_amount` (`15800.0`), and `difference_amount` (`0.0`) remained untouched; exception status remained `Correction Suggested` (human approval not bypassed).
7. **Structured Investigation Result Returned & Displayed**:
   - Backend persisted updated `DiscrepancyException`, `AgentExecutionLog` (`investigate_discrepancy`, `2225 ms` total tool duration), and `AuditEvent` (`EXCEPTION_INVESTIGATED`).
   - Frontend `EvidenceInspector.tsx` updated immediately to display `LLM Investigation (llm_gemini:gemini-3.5-flash-lite)` alongside Gemini's explanation and `Agent Logs (11)` structured metric chips.

---

## 3. Standalone Agent Probe Verification (`scripts/test_gemini_live.py`)
- Executed live against `EXP` sample (`BNK-0009` vs `CB-0008`, `$145.00` variance):
  - `trace_id`: `"manual-live-probe"`
  - `explanation_source`: `"llm_gemini:gemini-3.5-flash-lite"`
  - `latency_ms`: `1839`
  - `confidence_label`: `"Medium"`, `confidence_score`: `75`
  - `fallback_error_category`: `null`
