# Phase 5 — Financial Precision & String Serialization Report

## Summary Status
- **Phase 5 Status:** IMPLEMENTED & TESTED — PASSED
- **Scope:** Exact Python `Decimal` monetary arithmetic (`ROUND_HALF_UP`), ISO 4217 multi-currency scale enforcement (`0`, `2`, and `3` decimals), currency mismatch rejection without silent conversion, database `Numeric(20, 4)` + `reconciliation_runs.currency` migration, exact decimal string serialization across all API & report boundaries, and controlled frontend string/BigInt formatting.

## Implemented
1. **Shared ISO 4217 Currency & Precision Module ([`currency.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/currency.py)):**
   - Explicit `ISO_4217_DECIMALS` scale mapping (`0` decimals e.g. `JPY`/`KRW`, `3` decimals e.g. `KWD`/`BHD`/`OMR`, `2` decimals default e.g. `USD`/`INR`/`EUR`/`GBP`).
   - Explicit rounding policy: `ROUND_HALF_UP` to the currency minor-unit quantum (`Decimal("1")`, `Decimal("0.01")`, or `Decimal("0.001")`).
   - Rejects `NaN`, `sNaN`, `Infinity`, `-Infinity`, `bool`, and malformed non-numeric strings with `ValueError`.
   - `format_money(...)` and `normalize_summary_money(...)` guarantee exact fixed-point decimal strings without scientific notation or float drift.
   - `detect_inline_currency_token(...)` catches mismatched ISO codes or unique currency symbols in uploaded columns/cells.
2. **Database Schema & Non-Destructive Migration ([`entities.py`](file:///d:/projects/apex/DATASENTRY/backend/app/models/entities.py), [`migrations.py`](file:///d:/projects/apex/DATASENTRY/backend/app/core/migrations.py)):**
   - Upgraded monetary columns across `FirmSettings`, `TransactionRecord`, `MatchPair`, `DiscrepancyException`, `LedgerAdjustment`, `JournalEntry`, and `JournalLine` from `Numeric(14, 2)` to `Numeric(20, 4)` (`Mapped[Decimal]`).
   - Added `ReconciliationRun.currency` and backfilled existing runs from `clients.currency`.
   - Migrated `backend/datasentry.db` from backup `backend/datasentry.pre_phase5.backup.db` with identical row counts across all 16 tables and `0` foreign-key violations.
3. **Engine, Accounting, API & Report Serialization ([`engine.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/engine.py), [`accounting.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/accounting.py), [`orchestrator.py`](file:///d:/projects/apex/DATASENTRY/backend/app/agents/orchestrator.py), [`llm_service.py`](file:///d:/projects/apex/DATASENTRY/backend/app/agents/llm_service.py), [`reconciliations.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/reconciliations.py), [`operations.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/operations.py), [`generator.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reports/generator.py)):**
   - Rejects currency mismatches between run & client, currency columns (`Currency`/`CCY`), inline symbols/codes (`€`/`EUR`), or header units (`Debit (INR)`) against expected run currency (`HTTP 400`).
   - Serializes every monetary field across nested run summaries, transactions, match pairs, exceptions, adjustments, journal entries, journal lines, dashboard KPIs, settings, and JSON/CSV/XLSX/PDF reports as exact decimal strings (passing exact `Decimal` to OpenPyXL cells).
4. **Frontend Precision Formatting ([`money.ts`](file:///d:/projects/apex/DATASENTRY/frontend/src/utils/money.ts), [`types/index.ts`](file:///d:/projects/apex/DATASENTRY/frontend/src/types/index.ts)):**
   - Replaced JS `number` monetary types and `.toFixed(2)` / `.toLocaleString()` calls with string/BigInt formatting in `money.ts` across all pages and `EvidenceInspector.tsx`.

## Exact Test Commands & Results
1. **SQLite Migration (`datasentry.db`):**
   - Executed `migrate_legacy_schema_to_multi_tenant(engine)` -> `{'migrated': True, 'reason': 'phase5_currency_and_numeric_precision', ..., 'fk_violations': 0}` (`exit code 0`).
2. **Backend Full Suite (`pytest`):**
   - Command: `Set-Location d:\projects\apex\DATASENTRY\backend ; .\.venv\Scripts\python.exe -m pytest -v`
   - Result: **`50 passed, 0 failed, 1 warning`** (`StarletteDeprecationWarning`) in `291.41s` (`exit code 0`), including all 3 new tests in [`test_financial_precision.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_financial_precision.py).
3. **Frontend TypeScript & Vite Production Build:**
   - Command: `Set-Location d:\projects\apex\DATASENTRY\frontend ; npm run build`
   - Result: **`✓ 2254 modules transformed.`, `✓ built in 29.66s`** (`exit code 0`).

## Remaining Limitations & Notes
- `currency.py` validates against the explicit `ISO_4217_DECIMALS` dictionary; obscure currencies outside that list require explicit addition before use.
- Cross-currency FX conversion remains intentionally disabled unless an explicit exchange rate and FX conversion policy feature is implemented in a future release.
- PostgreSQL runtime verification was not executed here (automated tests and live migration ran on SQLite).
