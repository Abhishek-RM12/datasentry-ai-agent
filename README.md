# DataSentry

**DataSentry** is a multi-tenant financial reconciliation workspace for accounting firms and Chartered Accountant (CA) practices. It reconciles external client bank statements against internal cashbooks by combining deterministic Python `Decimal` arithmetic, contextual exception investigation via Google Gemini, and role-enforced human approval and double-entry verification workflows.

For a concise visual overview of the system design and test evidence, see [`DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf`](./DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf).

---

## Table of Contents

- [Problem Statement](#problem-statement)
- [Target Users](#target-users)
- [Core Features](#core-features)
- [How DataSentry Works](#how-datasentry-works)
- [Architecture Overview](#architecture-overview)
- [Technology Stack](#technology-stack)
- [AI Investigation vs. Deterministic Processing](#ai-investigation-vs-deterministic-processing)
- [Human Approval & Verification Workflow](#human-approval--verification-workflow)
- [Security Architecture](#security-architecture)
- [Project Directory Structure](#project-directory-structure)
- [Prerequisites & Setup](#prerequisites--setup)
- [Environment Configuration](#environment-configuration)
- [Running the Application](#running-the-application)
- [Running Tests](#running-tests)
- [Demo Workflow](#demo-workflow)
- [Known Limitations](#known-limitations)
- [Documentation](#documentation)

---

## Problem Statement

Accounting practices receive client financial exports across heterogeneous `.csv` bank statements and `.xlsx` cashbooks with inconsistent column headers, varied date formats, missing bank charges, duplicate entries, clearing-date lags, and partial settlements.

Performing bank-to-cashbook reconciliation manually in spreadsheets slows down monthly close cycles, makes multi-reviewer sign-off hard to track, and risks accidental edits to original financial records or floating-point rounding drift.

---

## Target Users

- **Chartered Accountant (CA) Firms:** Teams requiring structured maker-checker review across preparers, approvers, correction appliers, and verifiers.
- **Small & Mid-Sized Accounting Practices:** Engagement staff reconciling diverse client formats across recurring close periods.
- **Bookkeeping Service Providers:** Multi-client teams requiring strict firm-and-client tenant separation.
- **Multi-Currency Controllers:** Accountants reconciling 0-, 2-, and 3-decimal ISO 4217 currencies without silent currency conversion or rounding drift.

---

## Core Features

- **Multi-Tenant Workspace Isolation:** Separate firm workspaces with database-enforced composite tenant foreign keys and opaque `HTTP 404` resource scoping.
- **Validated File Ingestion:** `.csv` and `.xlsx` uploads validated for file extensions, binary/MIME signatures, OOXML VBA macros (`vbaProject.bin`), zip bombs (`> 60 MB`), size/row/column bounds, and SHA-256 checksums.
- **Interactive Column Mapping & Preview:** Auto-detects `Transaction Date`, `Description`, `Debit`, `Credit`, `Amount`, `Transaction Reference`, and `Balance` with manual override and sample row inspection.
- **Deterministic Multi-Pass Matching:** Executes exact matches, clearing date-drift matches, amount-variance checks, intra-file duplicate detection, bank charge identification, and balance summaries in Python `Decimal`.
- **Evidence-Backed Discrepancy Investigation:** Uses Google Gemini (`gemini-3.5-flash-lite`) or OpenAI inside prompt-injection delimiters—or explicitly tagged deterministic fallback/demo mode—to summarize possible causes alongside cited rows.
- **Double-Entry Accounting & Verification:** Generates balanced `JournalEntry` and `JournalLine` records (`Total Debits = Total Credits > 0`) upon authorized confirmation, application, and independent verification while leaving source transactions immutable.
- **Audit Trail & Exports:** Records append-only `AuditEvent` entries across security and financial actions and exports reconciliation schedules in CSV, styled multi-sheet XLSX, and PDF formats.

---

## How DataSentry Works

DataSentry structures reconciliation into six sequential steps:

1. **Select Client:** Choose or create a client entity inside the authenticated user's firm workspace with an explicit ISO 4217 currency.
2. **Select Reconciliation Type:** Configure a Bank Statement vs. Cashbook reconciliation run.
3. **Upload Financial Files:** Upload `.csv` / `.xlsx` bank statements and cashbooks into firm-and-client-isolated storage.
4. **Confirm Column Mapping:** Review detected headers and sample rows before invoking the reconciliation engine.
5. **Reconcile & Investigate:** Normalize dates and `Decimal` amounts, run deterministic matching passes, queue exceptions as `Pending Accountant Input`, and run contextual AI or deterministic investigation.
6. **Confirm, Approve, Apply, Verify & Export:** Confirm GL accounts (or `No GL Posting`), pass maker-checker sign-offs, verify completion, inspect the audit log, and download reports.

---

## Architecture Overview

DataSentry is organized as a modular FastAPI backend serving a React + TypeScript single-page workspace over HTTPS JSON APIs:

```mermaid
flowchart TB
    FE["Frontend Workspace (React 18 · TypeScript · Vite · Tailwind CSS)<br/>6-Stage Wizard · Split Evidence Inspector · String/BigInt Currency Formatter"]
    API["FastAPI API & Tenant Security Layer<br/>HS256 JWT + DB firm_id Validation · 5-Role RBAC & SoD · Upload Guards"]

    subgraph ENGINE["Separation of Financial Authority"]
        DET["Deterministic Financial Core<br/>ISO 4217 Decimal Math · Multi-Pass Matching · State Machine<br/>Balanced Double-Entry Journals · Atomic Locks & Constraints"]
        AI["Controlled Investigation Layer (Advisory Only)<br/>11 Logged Tools · Gemini / OpenAI / Demo Modes<br/>Untrusted Data Delimiters · Strict Non-Coercive JSON Validation"]
    end

    DB["Persistence & Private Vault<br/>SQLAlchemy 2.x (16 Models, Composite FKs) · SQLite (Verified) / PostgreSQL Target<br/>storage/{firm_id}/{client_id}/{document_id}/ · Immutable AuditEvent"]

    FE -->|"REST JSON (Decimal Strings) + Multipart Uploads + Blob Exports"| API
    API --> DET
    API --> AI
    AI -.->|"Sanitized Read-Only Discrepancy Context"| DET
    DET --> DB
    AI -->|"AgentExecutionLog Telemetry"| DB
```

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Axios, Lucide React, Recharts |
| **Backend** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, Pydantic Settings, PyJWT, HTTPX |
| **Financial & File Processing** | Python `Decimal`, Pandas, OpenPyXL (`.xlsx`), Python `csv`, ReportLab (`.pdf`) |
| **Database** | SQLAlchemy 2.x (16 relational models), SQLite (verified locally), PostgreSQL (`psycopg[binary]` target for production) |
| **AI Integration** | Google Gemini API (`gemini-3.5-flash-lite`), OpenAI-compatible mode, deterministic fallback/demo synthesizer |
| **Verification** | Pytest, FastAPI `TestClient`, TypeScript compiler (`tsc -b`), Vite bundler |

---

## AI Investigation vs. Deterministic Processing

DataSentry enforces a strict functional boundary between deterministic code and LLM output:

- **Deterministic Backend (Authoritative Financial Truth):** All file parsing, ISO 4217 decimal scaling (`0`, `2`, or `3` decimal places with `ROUND_HALF_UP`), matching logic, totals, difference calculations, journal balancing, RBAC permissions, Segregation of Duties checks, and exception state transitions execute solely in deterministic Python and SQLAlchemy code. Monetary values are serialized in JSON as exact decimal strings (such as `"1250.50"` or `"12.345"`).
- **Gemini Investigation Layer (Advisory Context Only):** Unstructured transaction descriptions are sanitized (`<` / `>` neutralized, control characters stripped) inside `<untrusted_transaction_data>` boundaries before being passed to Gemini. Model responses are validated with strict non-coercive Pydantic rules and tagged explicitly by provenance (`llm_gemini:<model>`, `deterministic_fallback`, or `deterministic_demo`). The model cannot compute authoritative balances, assign GL accounts, or approve, apply, or verify adjustments.

---

## Human Approval & Verification Workflow

Every financial adjustment follows an explicit backend-enforced state machine and four-step governance lifecycle:

```text
Open ──► Approved ──► Pending Verification ──► Verified
  │         │
  ├──► Rejected       └──► (Authorized Revocation) ──► Open
  └──► Resolved (pre-approval manual resolution only)
```

1. **Prepare & Triage (`Associate / Preparer`):** Uploads files, executes reconciliation, and initiates investigation. Exceptions enter `Open` with `Pending Accountant Input`.
2. **Confirm GL & Approve (`Approver`):** Reviews evidence, confirms active debit/credit GL `AccountHead`s totaling the deterministic variance (or explicitly marks `No GL Posting`), and approves (`Open -> Approved`). Blocked by `HTTP 409` without treatment confirmation.
3. **Apply Adjustment (`Correction Applier`):** Atomically generates one `LedgerAdjustment` and (if GL-applicable) one balanced `JournalEntry` + `JournalLine` set (`Approved -> Pending Verification`), leaving source `TransactionRecord` rows unchanged.
4. **Independent Verification (`Verifier`):** Verifies the adjustment (`Pending Verification -> Verified`). When Segregation of Duties is active, preparers cannot approve their own runs and appliers cannot verify their own adjustments (`HTTP 403`). A reconciliation run only moves to `Completed` once zero unresolved or unverified exceptions remain.

---

## Security Architecture

- **Authentication & Firm Binding:** Salted PBKDF2-SHA256 (`120,000` iterations) password hashes and HS256 JWTs checked against authoritative database `user.firm_id` on every request; inactive users and cross-firm identifiers are rejected (`HTTP 403` / opaque `HTTP 404`).
- **Role-Based Access Control:** Enforces five canonical backend roles (`Associate / Preparer`, `Approver`, `Correction Applier`, `Verifier`, `Firm Administrator`), isolating administrative user/account configuration from financial sign-off permissions.
- **Database Integrity & Concurrency Locks:** Uses composite parent-child foreign keys, `UNIQUE` constraints on adjustments and journals, conditional status updates, and `with_for_update()` row locking on PostgreSQL dialects.
- **Upload Vault & Secret Protection:** Stores uploads outside public routes under `storage/{firm_id}/{client_id}/{document_id}/` with randomized server filenames and path-containment verification; API keys remain strictly server-side and are scrubbed from diagnostics and logs.
- **Production Hardening:** Setting `ENVIRONMENT=production` blocks default development secrets, `AUTH_MODE=demo`, wildcard `CORS_ORIGINS`, sample data endpoints, development diagnostic probes, and stack traces in API responses.

Refer to [`SECURITY.md`](./SECURITY.md) for security controls and vulnerability disclosure instructions.

---

## Project Directory Structure

```text
DATASENTRY/
├── backend/
│   ├── app/
│   │   ├── agents/           # llm_service.py (Gemini/OpenAI/Demo + diagnostics) & 11-tool orchestrator.py
│   │   ├── api/              # auth, users, clients, documents, reconciliations, operations routers
│   │   ├── audit/            # Append-only AuditEvent service
│   │   ├── core/             # config.py, database.py, migrations.py, rbac.py, security.py
│   │   ├── file_processing/  # processor.py (signature, macro, zip-bomb & column validation)
│   │   ├── models/           # entities.py (16 SQLAlchemy ORM models)
│   │   ├── reconciliation/   # engine.py, accounting.py, state_machine.py, currency.py
│   │   ├── reports/          # generator.py (CSV, XLSX, ReportLab PDF exporters)
│   │   ├── schemas/          # Pydantic v2 request/response schemas
│   │   ├── services/         # seed_data.py (development/demo workspace seeder)
│   │   └── main.py           # FastAPI entry point, lifespan hooks, CORS & safe error handlers
│   ├── scripts/
│   │   └── test_gemini_live.py
│   ├── tests/                # Pytest test suite (10 test modules + conftest.py)
│   ├── pytest.ini
│   └── requirements.txt
├── docs/
│   ├── ACCOUNTANT_SETUP_GUIDE.md
│   ├── PRODUCTION_DEPLOYMENT_GUIDE.md
│   └── SYSTEM_LIMITATIONS.md
├── frontend/
│   ├── src/
│   │   ├── components/       # EvidenceInspector.tsx & shared UI components
│   │   ├── layouts/          # Collapsible AppShell navigation
│   │   ├── pages/            # Auth, Overview, Clients, Reconciliation, Transactions, Exceptions, Reports, AuditTrail, Settings
│   │   ├── services/         # Typed Axios API client and blob downloader
│   │   ├── types/            # TypeScript domain interfaces
│   │   └── utils/            # Precision-preserving money formatting helpers
│   ├── package.json
│   └── vite.config.ts
├── sample_data/              # Synthetic demo CSV bank statements & XLSX cashbooks
├── .env.example              # Placeholder environment configuration template
├── .gitignore
├── DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf
├── docker-compose.yml        # Optional local PostgreSQL 16 service
├── README.md
└── SECURITY.md
```

---

## Prerequisites & Setup

### Prerequisites
- Python `3.11+` (`3.13` used in development)
- Node.js `18+` and `npm`
- Optional: Docker (`docker-compose.yml`) or PostgreSQL `15+`

### Installation

```bash
git clone https://github.com/Abhishek-RM12/datasentry-ai-agent.git
cd datasentry-ai-agent
```

### Backend Setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -r requirements.txt
```

### Frontend Setup

```bash
cd frontend
npm install
```

---

## Environment Configuration

Copy `.env.example` to `backend/.env` (or root `.env`) before starting locally:

```powershell
# Windows PowerShell (from repository root)
Copy-Item .env.example backend\.env
```

```bash
# macOS/Linux (from repository root)
cp .env.example backend/.env
```

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `development` | `development`, `staging`, or `production` |
| `AUTH_MODE` | `demo` | Enables synthetic demo seeding when `demo`; must be `production` in prod |
| `DATABASE_URL` | `sqlite:///./datasentry.db` | SQLAlchemy DSN (`postgresql+psycopg://...` recommended in production) |
| `DIRECT_URL` | *(empty)* | Optional non-pooled PostgreSQL connection string for setup |
| `SECRET_KEY` | dev placeholder | JWT HS256 secret (non-default `>=32` characters required in production) |
| `LLM_PROVIDER` | `none` | `none`, `gemini`, or `openai` |
| `LLM_API_KEY` | *(empty)* | Server-side AI API key (never committed or exposed to frontend) |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Target model identifier |
| `UPLOAD_STORAGE_DIR` | `./storage` | Isolated upload directory root |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Explicit allowed origins (wildcards rejected) |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000/api` | API base URL used by the Vite frontend |
| `SMTP_*` | *(optional locally)* | Outbound SMTP settings for production email integration |

---

## Running the Application

Start both services in separate terminals from the repository root:

```bash
# Terminal 1: Backend API (http://127.0.0.1:8000, docs at /docs)
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
# Terminal 2: Frontend UI (http://127.0.0.1:5173)
cd frontend
npm run dev
```

*(Optional local PostgreSQL container: `docker compose up -d` and update `DATABASE_URL` in `backend/.env`.)*

---

## Running Tests

```bash
# Backend unit, security, concurrency, precision & integration test suite
cd backend
pytest -v

# Optional live Gemini API probe (requires valid LLM_PROVIDER=gemini & LLM_API_KEY in backend/.env)
python scripts/test_gemini_live.py

# Frontend TypeScript check and Vite production bundle
cd frontend
npm run build
```

Recent local verification against SQLite (`conftest.py` isolated temp databases, mocked external HTTP) passed `56 / 56` `pytest -v` cases (`1` Starlette deprecation warning) and `tsc -b && vite build` (`2,254` modules). See [`docs/SYSTEM_LIMITATIONS.md`](./docs/SYSTEM_LIMITATIONS.md) for what has not yet been tested at runtime.

---

## Demo Workflow

When `ENVIRONMENT=development` and `AUTH_MODE=demo`, startup initializes the SQLite schema and seeds synthetic datasets in `sample_data/` (`meridian_*` and `kestrel_*`). Demo mode and default demo login presets (`arjun.mehta@apexca.demo` / `DemoCA2026!`) are strictly disabled whenever `ENVIRONMENT=production` or `AUTH_MODE=production`.

To explore the complete workflow locally:
1. Sign in via Demo Mode or register a new firm as **Firm Administrator**.
2. Review starter account heads and optionally create distinct role users under **Settings**.
3. Start a new reconciliation under **Reconciliation**, upload a bank statement and cashbook, confirm column mappings, and execute the pipeline.
4. Inspect discrepancies in the **Evidence Inspector**, trigger investigation, confirm GL heads, approve as `Approver`, apply as `Correction Applier`, and verify as `Verifier`.
5. Download reconciliation reports (`.csv`, `.xlsx`, `.pdf`) and inspect **Audit Trail**.

---

## Known Limitations

- **PostgreSQL Runtime (`NOT TESTED` locally):** Application queries include dialect-aware `with_for_update()` locking and `psycopg[binary]`, and unit/concurrency/FK suites passed on SQLite, but PostgreSQL runtime execution has not yet been verified against a live PostgreSQL server.
- **No External Accounting Software Sync:** Adjustments and double-entry `JournalEntry` records are persisted internally inside DataSentry; automatic posting to Tally, Zoho Books, QuickBooks, or Xero is not implemented.
- **Accountant Chart of Accounts Setup Required:** Each firm starts with 8 reference `AccountHead` records that must be customized by a firm administrator or accountant before production use.
- **Operational & Post-Patch Browser Prerequisites:** Password-reset/invite `SMTP_*` email transport, reverse-proxy rate limiting, production environment configuration, and a final post-patch interactive browser check remain pending prior to unattended public deployment.

---

## Documentation

- [`SECURITY.md`](./SECURITY.md) — Vulnerability reporting, authentication, tenant isolation, RBAC, SoD, and upload security controls.
- [`docs/ACCOUNTANT_SETUP_GUIDE.md`](./docs/ACCOUNTANT_SETUP_GUIDE.md) — Firm setup, role assignment, Chart of Accounts configuration, and approval workflow guide.
- [`docs/PRODUCTION_DEPLOYMENT_GUIDE.md`](./docs/PRODUCTION_DEPLOYMENT_GUIDE.md) — Production mode vs. demo mode, environment configuration, PostgreSQL setup, reverse proxy, and backups.
- [`docs/SYSTEM_LIMITATIONS.md`](./docs/SYSTEM_LIMITATIONS.md) — Honest inventory of accounting boundaries, unverified runtime targets, and operational prerequisites.
- [`DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf`](./DATASENTRY_HACKATHON_PROJECT_BRIEF.pdf) — 4-page technical project brief covering problem, architecture, safety controls, and test evidence.
