# Implementation Plan: DataSentry

> **Goal**: Deliver an end-to-end, production-quality autonomous financial reconciliation workspace for accounting firms following approved Direction 1 (Ledger-Grade Audit Cockpit).

---

## Stage 1 — Repository & Toolchain Verification *(Complete)*
- Verified empty greenfield workspace at `d:\projects\apex\DATASENTRY`.
- Verified Python 3.13.4 (`C:\Users\ABHISHEK RM\AppData\Local\Programs\Python\Python313\python.exe`), Node.js v22.17.1, npm 10.9.2, and Docker 28.4.0.

## Stage 2 — Design Research, Art Direction & Motion Specs *(Complete)*
- Completed live benchmarking and documented 3 directions in `DESIGN_RESEARCH.md` (Direction 1 approved).
- Created Stitch project `projects/5920925732692717919` and design system `assets/1100962405404213096`.
- Generated 3 primary Stitch prototypes (Overview, Reconciliation Workbench, Column Mapping).
- Documented `DESIGN_SYSTEM.md`, `UI_IMPLEMENTATION_GUIDE.md`, and `MOTION_DESIGN_SPEC.md`.

## Stage 3 — Backend Foundation & Database *(In Progress)*
- Configure FastAPI app, SQLAlchemy models, PostgreSQL/SQLite session management, and `.env.example`.
- Implement demo-ready JWT authentication (with clear development-mode labeling) and firm settings.
- Build client management CRUD with strict `client_id` isolation.
- Build secure CSV/XLSX upload validation, SHA-256 duplicate-file guard, column detection heuristic, and row preview.

## Stage 4 — Deterministic Reconciliation Engine & Sample Datasets
- Build `Decimal`-safe normalization and multi-pass matching engine (Exact, Date Drift, Amount Mismatch, Intra-file Duplicates, Bank Charges, Unmatched Bank/Cashbook).
- Create realistic multi-row synthetic datasets in `sample_data/` (`meridian_bank_statement_nov2026.csv`, `meridian_cashbook_nov2026.xlsx`, and `kestrel_discrepancy_suite.csv` / `.xlsx`) covering all 8 required discrepancy scenarios across 35+ transactions.
- Seed realistic initial client portfolio (`Meridian Logistics Pvt Ltd`, `Vanguard Retail Corp`, `Kestrel Manufacturing`, `Solstice Pharma Pvt`) using real reconciliation runs executed through the engine—never hardcoded fake metrics.

## Stage 5 — Controlled Agent Orchestrator & Reporting
- Implement provider-independent LLM service (`OpenAI` / `Gemini` / `Deterministic Demo Mode`) with strict tool-calling boundary.
- Implement all 11 controlled backend tools with Pydantic validation and `AgentExecutionLog` persistence.
- Implement human approval workflow (`approve`, `reject`, `manual_resolve`) + immutable `AuditEvent` logging.
- Implement downloadable CSV, styled OpenPyXL XLSX, and ReportLab PDF reconciliation reports.

## Stage 6 — Frontend Implementation (React + TypeScript + Tailwind)
- Build Vite + React + TypeScript + Tailwind + Lucide + Recharts application.
- Implement Authentication views (Login, Register, Forgot Password) with working demo credentials.
- Implement persistent collapsible Cockpit Shell (8 sidebar items, workspace identity, user profile).
- Implement Overview Dashboard, Client Management, Guided 6-Stage Reconciliation Workflow (Client → Type → Drag-Drop Upload with real progress → Column Mapping + Preview → Live Processing Stage Tracker → Split-Pane Results & 420px Evidence Inspector), Transactions Ledger, Global Exceptions Queue, Reports & Export, Audit Trail, and Settings.

## Stage 7 — Automated Testing, Live Browser Visual QA & Verification
- Write and run comprehensive Pytest suite covering matching, discrepancy detection, totals, approval guards, file validation, and client isolation.
- Run TypeScript & Vite production build check.
- Launch backend + frontend servers and invoke `frontend-visual-qa` in a live browser across `1440×900`, `1366×768`, `768×1024`, and `390×844` viewports, auditing all core screens and interactive flows.
- Fix any visual/functional defects, re-verify, and produce `FRONTEND_VISUAL_QA.md`, `TEST_REPORT.md`, and `README.md`.
