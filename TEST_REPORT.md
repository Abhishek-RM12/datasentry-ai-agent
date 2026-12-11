# Test Report: DataSentry

> **Test Date**: 2026-12-11  
> **Backend Suite**: `pytest` (Python 3.13.4, FastAPI `TestClient`, SQLAlchemy)  
> **Frontend Build**: TypeScript (`tsc -b`) + Vite (`vite build`)  
> **Browser E2E & Visual QA**: Live browser verification at `http://127.0.0.1:5173/` + `http://127.0.0.1:8000`

---

## 1. Automated Backend Tests (`pytest -v`)

Executed after final edits from `d:\projects\apex\DATASENTRY\backend`:

```text
tests/test_reconciliation.py::test_parse_decimal_and_dates PASSED                      [ 25%]
tests/test_reconciliation.py::test_deterministic_engine_all_discrepancy_types PASSED   [ 50%]
tests/test_reconciliation.py::test_auth_and_end_to_end_reconciliation_lifecycle PASSED [ 75%]
tests/test_reconciliation.py::test_seeded_meridian_and_rejection_flow PASSED           [100%]

4 passed in 6.11s (total task duration 13s)
```

### Coverage Verified
1. **Normalization & Decimal Safety**: Currency symbol stripping, accounting parentheses `(425.00)` -> `-425.00`, `DR` suffix parsing, and multi-format date normalization (`DD/MM/YYYY`, `DD-MM-YYYY`, `YYYY-MM-DD`).
2. **Deterministic Reconciliation Engine**: Exact matches, date-drift matches (`±5` days), amount mismatches, intra-file duplicates, bank service charges, missing cashbook entries, missing bank entries, ambiguous descriptions, and exact debit/credit totals.
3. **API Lifecycle & Safety Guards**: Unauthenticated `401` enforcement, client creation, strict `client_id` isolation (Client B sees 0 transactions from Client A), invalid file extension rejection (`.txt` -> `400`), real CSV + XLSX upload, full 7-stage pipeline execution with `AgentExecutionLog` entries, human approval gate (`Pending Approval` -> `Completed` only when all exceptions cleared), immutable `AuditEvent` logging, and valid `CSV`/`XLSX`/`PDF` binary report generation.
4. **Rejection & Manual Resolution Flow**: Verified `reject` keeps run non-completed while `manual_resolved` clears the exception cleanly.

---

## 2. Frontend TypeScript & Production Build

Executed after final edits from `d:\projects\apex\DATASENTRY\frontend`:

```text
> tsc -b && vite build
✓ 2253 modules transformed.
dist/index.html                   0.80 kB │ gzip:   0.46 kB
dist/assets/index-CdJST2xb.css   23.38 kB │ gzip:   5.29 kB
dist/assets/index-DxPy-HTf.js   739.32 kB │ gzip: 209.10 kB
✓ built in 11.77s
```

- Zero TypeScript errors under `strict: true`, `noUnusedLocals: true`, and `noUnusedParameters: true`.

---

## 3. Live Browser End-to-End & Visual QA Summary

- **Console Errors**: `0`
- **Failed HTTP/API Requests (`>= 400`)**: `0`
- **Verified E2E User Journey**:
  - Signed in on `/auth` with demo credentials (`arjun.mehta@apexca.demo`).
  - Inspected Overview KPIs, Recharts bar chart, Status Overview, Recent Runs, and Priority Exceptions.
  - Opened Client Detail drawer on `/clients` via row click and closed via `Escape`.
  - Executed a full new reconciliation run for **Kestrel Manufacturing Inc.** (Step 1 → Step 2 → Step 3 Kestrel `.csv` + `.xlsx` sample upload → Step 4 Column Mapping → Step 5 Pipeline → Step 6 Split-Pane Workbench).
  - Inspected `EXP-002` on Meridian Logistics (`REC-2026-1101`), approved correction with an audit comment, confirmed status updated to `Approved`, toast notification rendered, and `EXCEPTION_APPROVED` persisted in `/audit-trail`.
  - Verified `/transactions` (92 rows), `/exceptions` (16 rows), `/reports`, `/audit-trail`, and `/settings`.
