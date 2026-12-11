# DataSentry — AI-Powered Financial Reconciliation Agent for Accounting Firms
**Event:** Vlinder AI Agent Hackathon – Track 1: Autopilot  
**Document Type:** Technical Architecture, Safety & Verification Brief  

---

## Page 1 — Project Overview & Problem

### The Reconciliation Problem in Accounting Practices
Chartered Accountant (CA) firms, bookkeeping providers, and multi-client controllers spend substantial billable time reconciling external client bank statements against internal cashbooks every close cycle. Client records arrive in inconsistent `.csv` and `.xlsx` exports with non-standard headers, mixed date formats, omitted bank fees, duplicate vendor or clearing entries, cheque/settlement date drift, and amount variances.

Manual spreadsheet cross-checking is slow, hard to audit across teams, and vulnerable to silent formula drift or accidental modification of source records.

### How DataSentry Solves It
DataSentry automates file ingestion, header mapping, date/currency normalization, deterministic multi-pass transaction matching, and structured discrepancy triage—while reserving every consequential accounting decision for authorized accountants.

**Core Value Proposition:** *"Upload financial records. Let DataSentry investigate discrepancies, reconcile transactions, and prepare an auditable financial reconciliation report."*

### Target Beneficiaries
- **Chartered Accountant (CA) Firms:** Enforce maker-checker review and audit-ready evidence across engagement teams.
- **Accounting & Advisory Practices:** Standardize bank-vs-cashbook close workflows across diverse client formats.
- **Bookkeeping Service Providers:** Accelerate recurring monthly reconciliations with multi-firm data isolation.
- **Multi-Client Controllers:** Maintain strict client-level financial separation, multi-currency precision, and exportable schedules.

### End-to-End Reconciliation Workflow
`Bank Statement + Cashbook -> Data Processing -> Transaction Matching -> Discrepancy Investigation -> Human Approval -> Reconciliation Report`

1. **Ingest & Validate:** Upload `.csv`/`.xlsx` files into firm-isolated storage with binary signature, macro, and schema validation.
2. **Process & Normalize:** Confirm auto-detected column mappings; convert dates to ISO `YYYY-MM-DD` and amounts to exact ISO 4217 `Decimal` values.
3. **Deterministic Match:** Execute exact, date-drift, duplicate, bank-fee, and amount-mismatch classification.
4. **AI Investigation:** Generate evidence-backed discrepancy hypotheses (`llm_gemini:gemini-3.5-flash-lite` or labeled fallback/demo mode).
5. **Human Governance:** Confirm GL treatment (`Pending Accountant Input`), approve, apply balanced double-entry journals, and independently verify.
6. **Report & Audit:** Export CSV, XLSX, and formatted PDF reconciliation statements backed by an immutable audit trail.

---

## Page 2 — System Architecture

### Core Separation of Responsibilities
- **Core Separation:** `Deterministic Backend = Financial Truth` vs. `Google Gemini = Contextual Hypothesis`. All monetary arithmetic (`Decimal`, `ROUND_HALF_UP`), matching, duplicate detection, variance totals, journal debit/credit balancing, RBAC permissions, Segregation of Duties, and lifecycle state transitions execute solely in deterministic Python/SQLAlchemy code.
- **Google Gemini Layer = Contextual Investigation & Explanations:** Synthesizes possible root causes, supporting evidence cues, and plain-language action recommendations from sanitized untrusted transaction data—and **never calculates monetary values, confirms treatments, or approves/applies/verifies corrections**.

### Layered Architecture Components
- **Frontend Cockpit:** React, TypeScript, Vite, Tailwind CSS, Axios client (`90s` request timeout), controlled string/BigInt currency formatting (`money.ts`), collapsible navigation, split-pane Evidence Inspector.
- **FastAPI API Gateway & Auth Layer:** REST JSON endpoints with HS256 JWT verification against authoritative DB `user.firm_id`, 5-role RBAC permission dependencies, CORS restrictions, and tenant ownership guards (`HTTP 404` IDOR opacity).
- **Controlled Agent Orchestrator (11 Tools):** `inspect_uploaded_file`, `map_financial_columns`, `normalize_transactions`, `match_transactions`, `detect_duplicates`, `find_unmatched_records`, `investigate_discrepancy`, `suggest_correction`, `request_approval`, `apply_approved_correction`, and `generate_reconciliation_report`, logging execution telemetry in `AgentExecutionLog`.
- **LLM Service Abstraction (`llm_service.py`):** Configured for Google Gemini (`gemini-3.5-flash-lite`) or OpenAI with `<untrusted_transaction_data>` delimiter neutralization, strict non-coercive Pydantic output validation, observable diagnostics, and explicit `deterministic_fallback` / `deterministic_demo` labels.
- **Database & Private Storage:** `16` SQLAlchemy 2.x ORM models with composite multi-tenant foreign keys; tested and verified on local SQLite (`PRAGMA foreign_keys=ON`, `busy_timeout=30000`), configured for PostgreSQL `15+` (`psycopg[binary]`, `with_for_update()` row locking) in production (*PostgreSQL runtime untested*). Uploads reside in non-public `storage/{firm_id}/{client_id}/{document_id}/` directories.

---

## Page 3 — Safety, Security & Human Control

1. **Financial Precision:** `Decimal` arithmetic (`ROUND_HALF_UP`) across ISO 4217 `0`-, `2`-, and `3`-decimal scales (`Numeric(20, 4)`), rejecting `NaN`/`Infinity` and cross-currency mismatches without silent FX conversion, and serializing all API/report monetary values as exact decimal strings (`"1250.50"`, `"12.345"`).
2. **Human Approval Gate:** No correction applies automatically; discrepancies follow `Open -> Approved -> Pending Verification -> Verified` (plus `Open -> Rejected`, `Open -> Resolved`, and audited `Approved -> Open` revocation), blocking invalid transitions with `HTTP 409`.
3. **Segregation of Duties (SoD):** Enforces five backend canonical roles (`Associate / Preparer`, `Approver`, `Correction Applier`, `Verifier`, `Firm Administrator`); excludes Firm Administrators from financial sign-offs and blocks preparer self-approval and applier self-verification (`HTTP 403`).
4. **Multi-Tenant Isolation:** Every firm-owned table carries `firm_id` and composite parent-child foreign keys; registration provisions isolated firm tenants regardless of tampered payload fields; foreign IDs return `HTTP 404`.
5. **Immutable Source Records:** Original uploaded CSV/XLSX files and persisted `TransactionRecord` rows remain strictly unmodified across matching, investigation, approval, application, and verification.
6. **Double-Entry Integrity:** `JournalEntry` and `JournalLine` models enforce `Total Debits = Total Credits > 0` in backend logic and DB `CheckConstraint`s, backed by `UNIQUE(exception_id)` and atomic conditional updates preventing concurrent double-application.
7. **AI Security Boundaries:** Prompt-injection tags neutralize control chars and angle brackets in transaction narrations; strict Pydantic validation rejects non-string fields, boolean scores, and confidence label/score mismatches; Gemini never touches amounts or approvals.
8. **Pending Accountant Input Escalation:** GL entries are never auto-invented; discrepancies start in `Pending Accountant Input` and block approval (`HTTP 409`) until an authorized `Approver` confirms active firm `AccountHead`s and assumptions (or `No GL Posting` for timing items).
9. **File Upload & Access Security:** Rejects path traversal (`..`, `/`, `\`, `:`), spoofed MIME/magic signatures, VBA macros (`xl/vbaProject.bin`), zip bombs (`> 60 MB`), and row/column overflows; parses inside cleaned temp files and streams downloads with `nosniff` and `no-store`.
10. **Governance Auditability & Prod Guards:** Append-only `AuditEvent` records capture actor ID, role, before/after state, and currency. Production mode blocks default `SECRET_KEY`, wildcard `CORS_ORIGINS`, demo seeding, demo auth (`HTTP 403`), `sample_data/` access, dev diagnostics, and raw stack traces.

---

## Page 4 — Evidence, Testing & Current Readiness

### Verified Evidence Summary
- **Backend Automated Regression & Adversarial Suite (`pytest -v`):** **TESTED — PASSED** (`56 passed, 0 failed, 0 skipped, 1 warning [StarletteDeprecationWarning]` in `96.49s`, exit code `0`) covering the Phase 1–8 regression suite: multi-tenancy, RBAC/SoD, 4-thread race conditions, balanced double-entry journals, `Decimal`/string precision, upload malware/traversal security, Gemini failure/prompt-injection handling, copy DB migration, and a 14-step INR end-to-end flow.
- **Frontend TypeScript Check & Vite Production Build (`tsc -b ; npm run build`):** **TESTED — PASSED** (`2,254` modules transformed, built in `11.62s`, exit code `0`, `0` TypeScript errors).
- **Database Integrity & Secret Scan:** **TESTED — PASSED** (`PRAGMA integrity_check = [('ok',)]`, `PRAGMA foreign_key_check = []` across `16` SQLite tables; `0` hardcoded `AIza`/`sk-` secrets in `backend/app/` or `frontend/src/`).
- **Live Gemini Runtime Verification (`gemini-3.5-flash-lite`):** **TESTED — PASSED** (Connectivity probe `success=True` returning `GEMINI API WORKING`; live synthetic investigation verified both transient upstream `HTTP 503 -> deterministic_fallback` and live `llm_gemini:gemini-3.5-flash-lite` JSON output ignoring prompt injection while leaving `Decimal('45.00')` untouched).
- **Live Interactive Chrome QA (5-Role Workflow on `http://127.0.0.1:5173`):** **TESTED — PASSED (pre-patch)** (`0` JS console errors across Firm registration, 5 role logins, INR client `CL-101`, CSV/XLSX upload, Gemini re-investigation, GL confirmation, apply/verify, CSV/XLSX/PDF export, and Audit Trail; 4 defects found—Audit Trail `$` vs `₹`, 30s client timeout, SQLite lock contention, bottom-right toast occlusion—were subsequently fixed in source and re-verified via API tests and Vite build).

### Explicit Limitations & Unverified Items (`NOT TESTED` / `REQUIRES CONFIGURATION`)
- **PostgreSQL Runtime Execution (`NOT TESTED`):** Local environment lacked PostgreSQL server (`127.0.0.1:5432` closed, `psql` absent); `with_for_update()` locking and PostgreSQL schema behavior must be executed against a disposable PostgreSQL `15+` database prior to production cutover. SQLite tests do not prove PostgreSQL runtime locking.
- **Post-Patch Live Browser Re-Check (`NOT TESTED`):** Final browser verification of the post-QA fixes (top-right Toast, Audit Trail `₹` symbol propagation) and interactive UI cross-firm denial was not re-run in Chrome after the final code patch.
- **Accountant & Operational Prerequisites (`REQUIRES ACCOUNTANT / ADMIN CONFIGURATION`):** Starter template Chart of Accounts (`8` heads) must be customized per firm; no direct ERP posting exists for Tally, Zoho Books, QuickBooks, or Xero; production `.env` secrets, HTTPS reverse-proxy rate limiting, and live `SMTP_*` transport must be provisioned.

### Readiness Verdict & Closing Statement
DataSentry is **ready for controlled demonstration and supervised staging evaluation**, and **not yet certified for unattended public production** until PostgreSQL runtime testing, SMTP email delivery wiring, and post-patch staging browser checks are completed. By anchoring all financial math, permissions, and double-entry balances in deterministic Python and SQL constraints while isolating Gemini strictly to evidence-cited investigation behind mandatory human sign-off, DataSentry delivers practical automation without sacrificing accounting accountability.
