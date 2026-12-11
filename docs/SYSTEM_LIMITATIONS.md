# DataSentry System Limitations & Operational Boundaries

## 1. Accounting & External ERP Boundaries
- **No External Accounting Platform Posting:** DataSentry creates internal `LedgerAdjustment` and balanced `JournalEntry` / `JournalLine` records in its own database only. It does **not** automatically post transactions or journals to Tally, Zoho Books, QuickBooks Online, Xero, or SAP.
- **REQUIRES ACCOUNTANT CONFIGURATION — Starter Chart of Accounts:** Newly registered firms receive 8 template reference accounts (`is_demo_default=True`, e.g., `1010 Operating Bank Account`, `6410 Bank Service Charges & Wire Fees`). Firms must configure entity-specific GL codes, GST/VAT/TDS heads, and client bank sub-ledgers before operational use.
- **Unsupported Automated Accounting Treatments:** Split multi-invoice allocations, FX gain/loss revaluations, withholding tax splits, and multi-period accruals are not auto-derived. Complex or ambiguous items remain `Pending Accountant Input` until an authorized **Approver** confirms exact GL lines or `No GL Posting`.
- **No Unapproved / Autonomous Posting:** Reconciliations cannot mark `Completed` while exceptions remain open, rejected, or unverified (`Pending Verification`). Rejected items are terminal for that run and require creating a new run or out-of-band adjustment.

## 2. Multi-Currency & Precision Boundaries
- **Supported Currencies:** Explicit ISO 4217 table in [`backend/app/reconciliation/currency.py`](../backend/app/reconciliation/currency.py) covering 0-, 2-, and 3-decimal currencies (`JPY`, `KWD`, `USD`, `INR`, `EUR`, `GBP`, etc.). Currencies outside this whitelist require adding their ISO minor-unit scale explicitly before onboarding clients in that currency.
- **No Silent FX Conversion:** Cross-currency bank statements or mixed-currency transactions within a run are rejected (`HTTP 400`). No exchange-rate table or FX translation engine is implemented.
- **Schema Storage Cap:** Database columns use `Numeric(20, 4)`, capping individual transaction/journal amounts at 16 integer digits and 4 decimal places.

## 3. Infrastructure & Runtime Verification Status
- **PostgreSQL Runtime (`NOT TESTED`):** PostgreSQL server runtime is unavailable in the local Windows workspace (`psql: None`, port `5432` closed). While `psycopg[binary]` is installed and `with_for_update()` + composite foreign keys exist in code, live PostgreSQL concurrency, schema DDL creation, and locking remain unverified until run against a real PostgreSQL instance.
- **SQLite Concurrency Limitation:** Local development runs on SQLite, which lacks `SELECT ... FOR UPDATE` row locking and relies on table/database write locks (`timeout=30`, `busy_timeout=30000`), conditional atomic `UPDATE`s, and unique DB constraints. SQLite must not be used under multi-worker production concurrency.
- **SMTP Email Delivery (`NOT TESTED`):** `SMTP_*` environment placeholders are documented, and `/api/auth/forgot-password` records audit events, but no SMTP mail-sending client or HTML email queue is implemented yet.
- **Authentication Rate Limiting:** Login and password-reset endpoints lack built-in rate-limiting/lockout middleware; production deployments require an upstream WAF/reverse-proxy rate limit.

## 4. Live Browser & Live Gemini Verification Boundaries
- **Live Browser Post-Patch Re-Check (`NOT TESTED`):** Live interactive Chrome QA ran end-to-end across all 5 roles with `0` JS console errors prior to applying 4 targeted fixes (`AuditTrailPage.tsx` client currency fallback, top-right `Toast.tsx` placement, `90s` `axios` timeout, and SQLite `busy_timeout=30000`). A subsequent live browser click-through after those final fixes (and explicit negative cross-firm UI steps) remains `NOT TESTED`, though frontend `tsc -b` + `vite build` and all 56 backend API tests ran and passed after all edits.
- **Live Gemini Latency & Free-Tier `503` Behavior:** Live probe tests verified connectivity to `gemini-3.5-flash-lite` (~121–122s latency on test network) and observed a real transient upstream `HTTP 503` gracefully degrading to `deterministic_fallback` while preserving exact monetary values and anti-injection barriers. Production deployments must monitor API quotas/latency and consider async worker queues if LLM calls exceed interactive HTTP timeouts.

## 5. Backup & Recovery Limitations
- Local SQLite database snapshots (`datasentry.db`) are single-host files only. Automated point-in-time recovery (PITR), cross-region replication, and synchronized `UPLOAD_STORAGE_DIR` object-storage backups must be provisioned by operations prior to production go-live. See [`PRODUCTION_DEPLOYMENT_GUIDE.md`](./PRODUCTION_DEPLOYMENT_GUIDE.md).
