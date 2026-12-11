# Architecture Specification: DataSentry

> **Product**: DataSentry — Autonomous Financial Reconciliation Agent for Accounting Firms  
> **UI Direction**: Ledger-Grade Audit Cockpit (Light-First Precision)  
> **Backend**: Python 3.13 + FastAPI + SQLAlchemy 2.x + Pydantic v2 + Pandas + OpenPyXL + ReportLab  
> **Frontend**: React + TypeScript + Vite + Tailwind CSS + Lucide React + Recharts  
> **Database**: PostgreSQL (primary production target via `DATABASE_URL`) with automatic local SQLite fallback for zero-config dev/test execution

---

## 1. System Overview & Separation of Responsibilities

DataSentry enforces a strict **Deterministic Accounting Core + Controlled AI Investigation Layer** boundary:

```text
┌────────────────────────────────────────────────────────────────────────────┐
│                        React + TypeScript Frontend                         │
│  Auth Shell │ Sidebar Cockpit │ 6-Step Recon Wizard │ Split Workbench & QA │
└──────────────────────────────────────┬─────────────────────────────────────┘
                                       │ REST JSON + Multipart Upload + Blob Export
┌──────────────────────────────────────▼─────────────────────────────────────┐
│                           FastAPI Application Layer                          │
│  /auth  /dashboard  /clients  /reconciliations  /transactions  /exceptions │
│  /reports  /audit-trail  /settings                                         │
├──────────────────────────────────────┬─────────────────────────────────────┤
│      Controlled Agent Orchestrator   │   Deterministic Financial Engine    │
│  (11 Pydantic-Validated Tools)       │   (Python Decimal + Pandas)         │
│  • inspect_uploaded_file             │   • Strict Decimal(2) arithmetic    │
│  • map_financial_columns             │   • Date & amount normalization     │
│  • normalize_transactions            │   • Exact, Fuzzy & Date-Drift match │
│  • match_transactions                │   • Duplicate detection             │
│  • detect_duplicates                 │   • Bank charge & variance math     │
│  • find_unmatched_records            │   • Reconciliation totals & bridge  │
│  • investigate_discrepancy ──► LLM Abstraction (OpenAI/Gemini OR           │
│  • suggest_correction          clearly labelled Deterministic Demo Mode)   │
│  • request_approval                  │                                     │
│  • apply_approved_correction         │   Immutable Audit Event Writer      │
│  • generate_reconciliation_report    │   (Before/After JSON + Actor)       │
├──────────────────────────────────────┴─────────────────────────────────────┤
│                  SQLAlchemy 2.x ORM  (PostgreSQL / SQLite)                 │
│     Private Client-Isolated File Storage (Non-Public Local Vault)          │
└────────────────────────────────────────────────────────────────────────────┘
```

### Core Architectural Invariants
1. **The LLM Never Computes or Alters Monetary Figures**: All balances, debits, credits, differences, and match totals are computed exclusively in deterministic Python using `Decimal` arithmetic (`ROUND_HALF_UP`).
2. **Fact vs. Inference Separation**: Every exception stores deterministic `expected_amount`, `actual_amount`, `difference_amount`, and raw source row snapshots separately from the AI/heuristic `possible_explanation`, `evidence_cited`, and `confidence_score`.
3. **Human-in-the-Loop Gate**: Corrections cannot mutate ledger reconciliation state or mark an exception resolved without an explicit human `Approve`, `Reject`, or `Mark Manually Resolved` action logged with user identity and comment.
4. **Strict Client Isolation**: All queries, uploads, reconciliations, exceptions, reports, and audit logs filter by `client_id` and store uploaded files inside private client-scoped directories (`backend/storage/clients/{client_id}/`) never exposed via static file mounts.
5. **Immutable Original Source Data**: Uploaded CSV/XLSX files and parsed `TransactionRecord` rows are never overwritten; approvals append `ApprovalDecision` + adjustment metadata and `AuditEvent` records containing `before_state` and `after_state`.

---

## 2. Database Schema (SQLAlchemy Models)

| Model | Purpose | Key Fields |
| :--- | :--- | :--- |
| `User` | Accountant / Reviewer / Partner identity | `id`, `email`, `full_name`, `role`, `firm_name`, `hashed_password`, `is_demo` |
| `Client` | CA firm client entity | `id`, `client_code`, `name`, `business_name`, `contact_email`, `contact_phone`, `financial_year`, `created_at` |
| `UploadedDocument` | Private uploaded CSV/XLSX metadata | `id`, `client_id`, `source_type` (`bank`/`cashbook`), `original_filename`, `storage_path`, `file_hash`, `row_count`, `detected_columns_json`, `uploaded_at` |
| `ReconciliationRun` | Reconciliation session & summary totals | `id`, `client_id`, `reconciliation_type`, `period_label`, `status`, `processing_stage`, `stages_log_json`, `bank_doc_id`, `cashbook_doc_id`, `column_mappings_json`, `summary_json`, `created_by`, `created_at`, `completed_at` |
| `TransactionRecord` | Normalized immutable bank/cashbook lines | `id`, `run_id`, `client_id`, `source_type`, `row_number`, `source_row_id`, `txn_date`, `description`, `reference`, `debit`, `credit`, `signed_amount`, `balance`, `raw_json`, `match_status` |
| `MatchPair` | Deterministic link between bank & cashbook | `id`, `run_id`, `bank_txn_id`, `cashbook_txn_id`, `match_type` (`exact`/`date_drift`/`amount_mismatch`), `confidence`, `amount_diff`, `date_diff_days` |
| `DiscrepancyException` | Investigated anomaly requiring triage/approval | `id`, `run_id`, `client_id`, `exception_code` (`EXP-001`), `category`, `severity`, `status`, `bank_txn_id`, `cashbook_txn_id`, `expected_amount`, `actual_amount`, `difference_amount`, `possible_explanation`, `evidence_json`, `confidence_label`, `confidence_score`, `recommended_action`, `explanation_source`, `resolved_by`, `resolved_at` |
| `ApprovalDecision` | Human-in-the-loop sign-off record | `id`, `exception_id`, `run_id`, `decision` (`approved`/`rejected`/`manual_resolved`), `comment`, `decided_by`, `before_status`, `after_status`, `created_at` |
| `AgentExecutionLog` | Traceable tool execution history | `id`, `run_id`, `tool_name`, `stage`, `status`, `input_summary_json`, `output_summary_json`, `duration_ms`, `created_at` |
| `AuditEvent` | Append-only governance trail | `id`, `client_id`, `run_id`, `actor_name`, `actor_email`, `action`, `entity_type`, `entity_id`, `before_json`, `after_json`, `details`, `created_at` |

---

## 3. Reconciliation Processing Stages & Agent Pipeline

When an accountant confirms column mappings and starts processing (`POST /api/reconciliations/{run_id}/run`), the backend executes 7 real sequential stages and records `AgentExecutionLog` entries for each tool:

1. **Reading Uploaded Files** (`inspect_uploaded_file`): Reads CSV/XLSX from private client vault via Pandas/OpenPyXL.
2. **Validating Financial Records** (`map_financial_columns`): Applies user-confirmed column mappings, validates date/numeric parseability, flags malformed rows.
3. **Normalizing Dates and Amounts** (`normalize_transactions`): Standardizes dates to ISO `YYYY-MM-DD`, converts Debit/Credit or signed Amount into canonical `Decimal` values, computes opening/closing totals.
4. **Matching Transactions** (`match_transactions`):
   - *Pass 1 (Exact Match)*: Same date, exact `signed_amount`, matching reference or high description similarity.
   - *Pass 2 (Date Drift Match)*: Exact `signed_amount`, matching reference or description (`>= 0.75` token similarity) within `±5` days.
   - *Pass 3 (Amount Mismatch Match)*: Same/near date (`±3` days) with matching reference or strong counterparty similarity (`>= 0.80`) and differing amount (e.g., wire fee deduction or typo).
5. **Detecting Discrepancies** (`detect_duplicates`, `find_unmatched_records`):
   - Detects intra-file duplicates (same date, same amount, same/similar description/reference within the same source).
   - Identifies unmatched bank debits matching bank service fee patterns (`SWIFT`, `CHARGE`, `MAINT`, `FEE`, `SMS`, `GST`).
   - Classifies remaining unmatched bank entries (`missing_cashbook`) and unmatched cashbook entries (`missing_bank`).
6. **Investigating Exceptions** (`investigate_discrepancy`, `suggest_correction`):
   - Passes structured, sanitized discrepancy context (never raw file paths or arbitrary DB access) to the LLM Abstraction Layer (or clearly labelled Deterministic Investigation Engine when no API key is configured).
   - Produces structured `possible_explanation`, `evidence_cited`, `confidence_score`, and `recommended_action`, then transitions actionable items to `Correction Suggested` / `Awaiting Approval` via `request_approval`.
7. **Preparing Reconciliation Results**: Computes final deterministic summary metrics and persists `Completed` (only if 0 unresolved exceptions) or `Pending Approval` / `Flagged` status.

---

## 4. API Surface Summary

- `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/forgot-password`, `GET /api/auth/me`
- `GET /api/dashboard/overview` (real database aggregates + recent runs + high-priority exceptions + monthly activity)
- `GET/POST/PUT /api/clients`, `GET /api/clients/{id}` (with client-scoped runs & documents)
- `GET/POST /api/reconciliations`, `POST /api/reconciliations/{id}/upload`, `GET /api/reconciliations/{id}/preview`, `PUT /api/reconciliations/{id}/mappings`, `POST /api/reconciliations/{id}/run`, `GET /api/reconciliations/{id}`, `GET /api/reconciliations/{id}/agent-logs`
- `GET /api/transactions` (filterable by `client_id`, `run_id`, `source_type`, `match_status`, search query)
- `GET /api/exceptions`, `GET /api/exceptions/{id}`, `POST /api/exceptions/{id}/decision` (`approve`, `reject`, `manual_resolve` with audit comment)
- `GET /api/reports/{run_id}/summary`, `GET /api/reports/{run_id}/export?format=csv|xlsx|pdf`
- `GET /api/audit-trail` (filterable by `client_id`, `action`, `run_id`)
- `GET/PUT /api/settings` (firm workspace name, materiality threshold, date drift window, LLM status)
