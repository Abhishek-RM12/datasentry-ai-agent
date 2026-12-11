# DataSentry — AI-Powered Financial Reconciliation Agent for Accounting Firms

**DataSentry** is a multi-tenant financial reconciliation workspace designed for Chartered Accountant (CA) firms, bookkeeping service providers, and accounting teams. It automates bank-statement-to-cashbook reconciliation through **deterministic `Decimal` financial arithmetic**, **Google Gemini contextual discrepancy investigation**, and **segregation-of-duties human approval gates**.

> **Hackathon Brief:** A concise 4-page technical overview and evidence summary is available in [`DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf`](./DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf) ([Markdown source](./DATASENTRY_HACKATHON_PROJECT_BRIEF.md)).

---

## 1. Problem Statement

Accounting practices receive client financial records across inconsistent `.csv` bank statements and `.xlsx` cashbooks—with varying column headers, date formats, currencies, bank charges, duplicate entries, clearing-date lags, and partial settlements.

Reconciling these records manually in spreadsheets is slow, difficult to audit across multi-person teams, and prone to formula drift or unapproved edits to source ledger entries.

---

## 2. Target Users

- **Chartered Accountant (CA) Firms:** Teams requiring maker-checker segregation between Preparers, Approvers, Correction Appliers, Verifiers, and Firm Administrators.
- **Small & Mid-Sized Accounting Practices:** Engagement teams closing monthly books for multiple client entities across diverse spreadsheet formats.
- **Bookkeeping Service Providers:** Practices handling recurring high-volume reconciliations that need strict firm-and-client data isolation.
- **Multi-Currency Controllers:** Teams tracking balances across 0-, 2-, and 3-decimal ISO 4217 currencies without floating-point rounding drift.

---

## 3. How DataSentry Works

DataSentry executes a guided **6-stage reconciliation workflow**:

1. **Select Client:** Choose a firm-scoped client record (with strict `firm_id` tenant isolation).
2. **Select Reconciliation Type:** Bank Statement vs. Cashbook Reconciliation.
3. **Upload Financial Files:** Drag-and-drop `.csv` and `.xlsx` uploads validated for file signatures, OOXML macro safety (`vbaProject.bin`), row/column caps, size limits, and SHA-256 hashes inside private `storage/{firm_id}/{client_id}/{document_id}/` directories.
4. **Confirm Column Mapping:** Auto-detects `Transaction Date`, `Description`, `Debit`, `Credit`, `Amount`, `Transaction Reference`, and `Balance` with live sample row previews and manual override.
5. **Run Deterministic Reconciliation + Controlled Investigation:** Executes the backend pipeline—reading files, validating structure, normalizing dates and ISO 4217 `Decimal` amounts, running exact/date-drift/amount-mismatch/duplicate/bank-fee matching, queuing exceptions as `Pending Accountant Input`, and invoking Gemini (or explicitly labeled deterministic fallback/demo mode) for contextual explanations.
6. **Review, Govern & Export:** Inspect discrepancy evidence, confirm general-ledger (GL) account heads, approve, atomically apply balanced double-entry journals, independently verify, inspect the append-only audit trail, and export `.csv`, `.xlsx`, or `.pdf` reports.

---

## 4. Main Features

- **Deterministic Multi-Pass Matching Engine:** Matches exact transactions, clearing date drift, amount variances, duplicates, and omitted bank charges using Python `Decimal` (`ROUND_HALF_UP`) and `Numeric(20, 4)` persistence.
- **Evidence-Backed AI Investigation (`gemini-3.5-flash-lite` / OpenAI / Demo):** Summarizes likely root causes and supporting evidence cues while keeping AI strictly advisory and isolated from monetary math and ledger state transitions.
- **Controlled Correction State Machine:** Enforces `Open -> Approved -> Pending Verification -> Verified` (plus `Rejected`, `Resolved`, and audited `Approved -> Open` revocation), blocking invalid transitions and concurrent duplicate applications/verifications with `HTTP 409 Conflict`.
- **Double-Entry Accounting Integrity:** Creates separate `LedgerAdjustment`, `JournalEntry`, and `JournalLine` records (`Total Debits = Total Credits > 0`) while keeping original imported bank and cashbook transactions strictly immutable.
- **Multi-Tenant RBAC & Segregation of Duties:** Five backend-enforced roles (`Associate / Preparer`, `Approver`, `Correction Applier`, `Verifier`, `Firm Administrator`) preventing preparer self-approval, applier self-verification, and cross-firm data access.
- **Audit-Ready Reporting:** Exports summary and transaction-level schedules to CSV, multi-sheet styled XLSX, and formatted ReportLab PDF alongside append-only `AuditEvent` logs.

---

## 5. System Architecture

DataSentry enforces a strict architectural separation:
- **Deterministic Backend = Authoritative Financial Truth:** Normalization, matching, totals, currency rules, GL balancing, RBAC/SoD checks, concurrency locks, and state transitions.
- **Google Gemini = Contextual Investigation Only:** Interprets unstructured narrations inside sanitized `<untrusted_transaction_data>` delimiters, validated against strict non-coercive Pydantic schemas, with observable fallback tagging (`llm_gemini:...` vs. `deterministic_fallback` / `deterministic_demo`).

```mermaid
flowchart TB
    FE["Presentation Tier<br/>React 18 · TypeScript · Vite · Tailwind CSS<br/>6-Stage Wizard · Split Evidence Inspector · money.ts"]
    API["FastAPI Application & Security Layer<br/>PyJWT HS256 + DB firm_id · 5-Role RBAC & SoD · Upload Vault Guards"]

    subgraph CORE["Authoritative vs. Advisory Split"]
        DET["Deterministic Financial Engine (Authoritative)<br/>ISO 4217 Decimal Math · Matching & Variance<br/>State Machine · Balanced JournalEntry/JournalLine<br/>Atomic Locks (with_for_update / Conditional UPDATE)"]
        AI["Controlled AI Layer (Advisory Only)<br/>11 Logged Orchestrator Tools · Gemini / OpenAI<br/>Prompt-Injection Delimiters · Strict JSON Validation<br/>Observable deterministic_fallback (No Math / Approvals)"]
    end

    DB["Persistence & Private Vault<br/>SQLAlchemy 2.x (16 Models, Composite FKs)<br/>SQLite (Verified) / PostgreSQL Target (Untested)<br/>storage/{firm_id}/{client_id}/{document_id}/ · AuditEvent"]

    FE -->|"HTTPS REST JSON (Decimal Strings) + Multipart"| API
    API --> DET
    API --> AI
    AI -.->|"Sanitized Read-Only Row Context"| DET
    DET --> DB
    AI -->|"AgentExecutionLog Telemetry"| DB
```

---

## 6. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Axios, Lucide React, Recharts, integer/string `money.ts` formatter |
| **Backend** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, Pydantic Settings, PyJWT, HTTPX |
| **Data Processing & Reports** | Python `Decimal`, Pandas, OpenPyXL (`.xlsx`), Python `csv`, ReportLab (`.pdf`) |
| **Persistence** | SQLAlchemy 2.x (16 ORM models with composite tenant FKs), SQLite (verified locally), PostgreSQL `16` via `psycopg[binary]` (configured target; runtime untested) |
| **AI Provider Integration** | Google Gemini Developer API (`gemini-3.5-flash-lite`) with OpenAI & Deterministic Demo/Fallback modes |
| **Testing** | Pytest, FastAPI `TestClient`, TypeScript `tsc -b`, Vite production bundler |

---

## 7. Security & Human-in-the-Loop Approach

1. **No AI Authority Over Money or Approvals:** Gemini cannot compute balances, select GL accounts, or advance exception states; untrusted narrations are sanitized inside `<untrusted_transaction_data>` delimiters.
2. **Pending Accountant Input Escalation:** Unconfirmed discrepancies default to `Pending Accountant Input` and block approval (`HTTP 409`) until an authorized `Approver` selects active firm `AccountHead`s or explicitly marks `No GL Posting`.
3. **Firm-Level Tenant Isolation:** Every tenant-owned record carries `firm_id` plus database-level composite foreign keys; cross-firm IDs return opaque `HTTP 404` responses, and uploads reside outside static web serving under `storage/{firm_id}/{client_id}/{document_id}/`.
4. **Precision & Immutability:** Monetary API responses serialize `Decimal` values as exact strings (e.g., `"1250.50"`, `"12.345"`), disallow implicit float math and cross-currency mismatches, and never mutate original source transactions.
5. **Production Configuration Guards:** Setting `ENVIRONMENT=production` blocks default `SECRET_KEY`, `AUTH_MODE=demo`, wildcard `CORS_ORIGINS`, sample downloads, diagnostic probes, and raw error tracebacks.

See [`SECURITY.md`](./SECURITY.md) for the complete security architecture.

---

## 8. Project Structure

```text
DATASENTRY/
├── backend/
│   ├── app/
│   │   ├── agents/           # llm_service.py (Gemini/OpenAI/Demo + diagnostics) & 11-tool orchestrator.py
│   │   ├── api/              # auth.py, users.py, clients.py, documents.py, reconciliations.py, operations.py
│   │   ├── audit/            # Append-only AuditEvent service
│   │   ├── core/             # config.py, database.py, migrations.py, rbac.py, security.py
│   │   ├── file_processing/  # processor.py (signature, macro, zip-bomb & column validation)
│   │   ├── models/           # entities.py (16 SQLAlchemy ORM models)
│   │   ├── reconciliation/   # engine.py, accounting.py, state_machine.py, currency.py
│   │   ├── reports/          # generator.py (CSV, XLSX, ReportLab PDF)
│   │   ├── schemas/          # schemas.py (Pydantic v2 decimal-string serialization)
│   │   ├── services/         # seed_data.py (demo-only synthetic firm & dataset seeder)
│   │   └── main.py           # FastAPI entry point, lifespan migrations, CORS & safe error handlers
│   ├── scripts/              # test_gemini_live.py (manual live Gemini probe)
│   ├── tests/                # Pytest regression, RBAC, SoD, state machine, concurrency & security suites
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/       # EvidenceInspector.tsx, ui/ (Badge, Skeleton, Toast)
│   │   ├── layouts/          # AppShell.tsx (collapsible 8-module navigation)
│   │   ├── pages/            # Auth, Overview, Clients, Reconciliation, Transactions, Exceptions, Reports, AuditTrail, Settings
│   │   ├── services/         # api.ts (Axios client, typed wrappers, blob export downloader)
│   │   ├── types/            # index.ts (string-monetary domain interfaces)
│   │   └── utils/            # money.ts (BigInt / decimal-string precision formatter)
│   └── package.json
├── sample_data/              # Synthetic demo CSV/XLSX statements (Meridian & Kestrel)
├── .env.example              # Safe template configuration (placeholders only)
├── .gitignore
├── docker-compose.yml        # Optional local PostgreSQL 16 container
├── SECURITY.md
├── PRODUCTION_DEPLOYMENT_GUIDE.md
├── ACCOUNTANT_SETUP_GUIDE.md
├── SYSTEM_LIMITATIONS.md
├── DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf
├── PHASE_8_SECURITY_REVIEW_REPORT.md
└── DATASENTRY_FINAL_PROJECT_COMPLETION_REPORT.md
```

---

## 9. Installation & Local Setup

### Prerequisites
- Python `3.11+` (verified on Python `3.13`)
- Node.js `18+` and `npm`
- Optional: Docker (`docker-compose.yml`) or PostgreSQL `15+`

### 1. Configure Environment Variables
Copy `.env.example` into `backend/.env` (or project root `.env`) and customize as needed:

```powershell
# PowerShell
Copy-Item .env.example backend\.env
```

```bash
# macOS / Linux
cp .env.example backend/.env
```

Key environment variables (never commit `.env` or real credentials):

| Variable | Default / Example | Purpose |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `development` | `development`, `staging`, or `production` (enforces strict security checks) |
| `AUTH_MODE` | `demo` | `demo` enables demo workspace seeding & quick role presets; `production` disables them |
| `DATABASE_URL` | `sqlite:///./datasentry.db` | SQLAlchemy connection string (`postgresql+psycopg://...` recommended in production) |
| `DIRECT_URL` | *(empty)* | Optional direct non-pooled PostgreSQL URL |
| `SECRET_KEY` | dev placeholder | HS256 JWT signing key (must be `>=32` random characters in production) |
| `LLM_PROVIDER` | `none` | `none`, `gemini`, or `openai` |
| `LLM_API_KEY` | *(empty)* | Provider API key (never exposed to frontend or logs) |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Configured LLM model identifier |
| `UPLOAD_STORAGE_DIR` | `./storage` | Tenant-isolated document storage root |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Explicit allowed origins (wildcard `*` is rejected) |
| `SMTP_*` | *(optional locally)* | SMTP host/port/user/password/TLS settings for team invites & password resets |

### 2. Install & Run the Backend

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On startup (`ENVIRONMENT=development` and `AUTH_MODE=demo`), FastAPI applies schema migrations, initializes SQLite tables, and seeds synthetic sample firms in `sample_data/`. Swagger API docs run at `http://127.0.0.1:8000/docs`.

### 3. Install & Run the Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173/`.

---

## 10. Running Tests & Verification

```bash
# Backend automated test suite (runs against isolated temp SQLite DBs & mocked HTTP)
cd backend
pytest -v

# Optional: manual live Gemini connectivity & discrepancy probe (requires LLM_PROVIDER=gemini & valid LLM_API_KEY in backend/.env)
python scripts/test_gemini_live.py

# Frontend TypeScript check & production build
cd frontend
npm run build
```

---

## 11. Synthetic Demo Workflow

When `ENVIRONMENT=development` and `AUTH_MODE=demo`, DataSentry provisions sample synthetic data (`sample_data/` — Meridian Logistics & Kestrel Manufacturing) and demo personas (default sign-in shown on the login screen: `arjun.mehta@apexca.demo` / `DemoCA2026!`, disabled whenever `ENVIRONMENT=production` or `AUTH_MODE=production`).

To walk through the full controlled lifecycle:
1. Sign in (or register a new isolated firm as **Firm Administrator**).
2. Create an accountant team across distinct roles (`Associate / Preparer`, `Approver`, `Correction Applier`, `Verifier`) under **Settings**.
3. Start a **Reconciliation** run, upload bank statement & cashbook files, verify mappings, and execute the pipeline.
4. Inspect exceptions in the **Evidence Inspector**, investigate with Gemini, confirm GL accounts, approve as `Approver`, apply adjustment as `Correction Applier`, and independently verify as `Verifier`.
5. Export the completed reconciliation report (`.csv`, `.xlsx`, `.pdf`) and inspect **Audit Trail**.

---

## 12. Known Limitations & Deployment Readiness

**Readiness Verdict:** Verified for **controlled demonstration and supervised staging evaluation**; **not yet certified for unattended public production** until the unverified cutover gates below are completed.

- **PostgreSQL Runtime (`NOT TESTED` locally):** Application logic uses SQLAlchemy with dialect-aware `with_for_update()` locking and `psycopg[binary]`, and unit/concurrency/FK tests passed on SQLite, **but PostgreSQL runtime execution has not yet been tested in this environment**.
- **Post-Patch Live Browser Re-Check (`NOT TESTED`):** A full 5-role Chrome walkthrough passed prior to final UI/timeout patches (`0` console errors); interactive browser re-verification of those post-QA fixes remains pending.
- **No External Accounting ERP Sync:** `JournalEntry` and `LedgerAdjustment` records are stored inside DataSentry only; DataSentry does **not** post directly to Tally, Zoho Books, QuickBooks, or Xero.
- **Accountant & Infrastructure Prerequisites:** Each newly provisioned firm receives 8 starter template `AccountHead` rows that must be reviewed/customized by a qualified accountant; live `SMTP_*` delivery, HTTPS TLS termination, reverse-proxy rate limiting, and strong production secrets must be configured before public launch.

See [`SYSTEM_LIMITATIONS.md`](./SYSTEM_LIMITATIONS.md), [`PRODUCTION_DEPLOYMENT_GUIDE.md`](./PRODUCTION_DEPLOYMENT_GUIDE.md), [`ACCOUNTANT_SETUP_GUIDE.md`](./ACCOUNTANT_SETUP_GUIDE.md), and [`DATASENTRY_FINAL_PROJECT_COMPLETION_REPORT.md`](./DATASENTRY_FINAL_PROJECT_COMPLETION_REPORT.md) for full details.
