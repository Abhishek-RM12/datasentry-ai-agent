# DataSentry Security Architecture & Controls

## 1. Authentication Architecture
- **Password Hashing:** Salted PBKDF2-HMAC-SHA256 with `120,000` iterations and constant-time comparison (`hmac.compare_digest`) in [`security.py`](file:///d:/projects/apex/DATASENTRY/backend/app/core/security.py).
- **JWT Tokens:** HS256 signed JWTs carrying `sub` (integer `user.id`), `email`, `role`, `firm_id`, `iat`, and `exp` (configurable via `ACCESS_TOKEN_EXPIRE_MINUTES`, default `720`).
- **Authoritative Database Lookup & Firm Consistency Check:** Every authenticated request resolves the `User` row from the database (`get_current_user`). The database `user.firm_id` is authoritative; the JWT `firm_id` claim must match `user.firm_id` and map to an active `Firm` (`HTTP 401` on mismatch or missing claim). Client-supplied tenant identifiers in headers, query strings, or request bodies are never trusted for authorization.
- **Inactive Account Blocking:** Deactivated accounts (`user.is_active == False`) are rejected with `HTTP 403` on both login (`POST /api/auth/login`) and existing JWT requests (`get_current_user`).
- **Demo Account Restrictions in Production:** Seeded demo personas (`is_demo=True`) and `Firm(is_demo=True)` are blocked at startup seeding, `/api/auth/login` (`HTTP 403`), `get_current_user` (`HTTP 403`), and `/api/reconciliations/{id}/load-sample` (`HTTP 403`) whenever `ENVIRONMENT="production"` or `AUTH_MODE="production"`.

## 2. Firm-Level Multi-Tenant Isolation
- **Hierarchical Tenant Ownership:** Every firm-owned table (`users`, `firm_settings`, `clients`, `uploaded_documents`, `reconciliation_runs`, `transaction_records`, `match_pairs`, `discrepancy_exceptions`, `approval_decisions`, `ledger_adjustments`, `account_heads`, `journal_entries`, `journal_lines`, `agent_execution_logs`, `audit_events`) carries a non-null `firm_id` foreign key.
- **Composite Parent-Child Foreign Keys:** Database-level composite `ForeignKeyConstraint`s (e.g., `(client_id, firm_id)`, `(run_id, client_id, firm_id)`, `(account_head_id, firm_id)`) prevent cross-firm parent-child linkage even beneath the API layer.
- **IDOR Prevention & Opacity:** All tenant-scoped lookups route through `get_firm_client`, `get_firm_run`, `get_firm_exception`, and `get_firm_document` in [`security.py`](file:///d:/projects/apex/DATASENTRY/backend/app/core/security.py), returning `HTTP 404` for foreign resource IDs without leaking existence.
- **Registration Isolation:** `POST /api/auth/register` ignores arbitrary `firm_id`, `role`, and `is_demo` payload fields, provisioning an isolated `Firm`, `FirmSettings`, starter `AccountHead` rows, and assigning `Firm Administrator` (`is_demo=False`) strictly for that newly created firm.

## 3. Canonical RBAC & Segregation of Duties (SoD)
Implemented in [`rbac.py`](file:///d:/projects/apex/DATASENTRY/backend/app/core/rbac.py) and enforced via FastAPI `require_permission(...)` dependencies:
- **Associate / Preparer:** Client management, reconciliation preparation/upload/execution, exception investigation, report export.
- **Approver:** Discrepancy investigation, accounting treatment confirmation, exception approval/rejection/manual resolution, approval revocation.
- **Correction Applier:** Executing approved adjustments & balanced journal entries (`POST /api/exceptions/{id}/apply-correction`).
- **Verifier:** Independent verification of applied corrections (`POST /api/exceptions/{id}/verify`).
- **Firm Administrator:** Managing firm users (`/api/users`), workspace settings (`/api/settings`), Chart of Accounts (`/api/accounts`), and clients (`/api/clients`). Intentionally excluded from financial `approve_correction`, `revoke_approval`, `apply_correction`, and `verify_correction`.
- **Segregation of Duties (SoD):** Controlled by `FirmSettings` flags (`enforce_segregation_of_duties`, `prevent_self_approval`, `prevent_same_user_apply_verify`):
  - The preparer who created a run (`created_by_user_id`) cannot approve corrections on that run (`HTTP 403`).
  - The user who applied a correction (`applied_by_user_id`) cannot verify that same correction (`HTTP 403`), even if their role is later changed.

## 4. Correction Lifecycle, Concurrency & Accounting Integrity
- **State Machine ([`state_machine.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/state_machine.py)):** Strictly enforces `Open -> Approved -> Pending Verification -> Verified` (plus `Open -> Rejected`, `Open -> Resolved`, and audited `Approved -> Open` revocation). Invalid transitions return `HTTP 409 Conflict`.
- **Concurrency Safety:** Uses PostgreSQL `SELECT ... FOR UPDATE` (`with_for_update()`) on non-SQLite dialects, atomic conditional `UPDATE ... WHERE status = ...` checks, and `UNIQUE(exception_id)` / `UNIQUE(adjustment_id)` DB constraints preventing duplicate adjustment or journal creation under parallel requests.
- **Balanced Double-Entry Invariant ([`accounting.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/accounting.py)):** Database `CheckConstraint`s (`total_debits = total_credits`, `total_debits > 0`, non-negative single-sided `JournalLine`s) + `Pending Accountant Input` blocking approval without explicit Chart of Accounts confirmation.
- **Immutability:** `TransactionRecord` rows are never mutated by approvals, adjustments, journal postings, or AI investigations.

## 5. File Upload & Storage Security
Implemented in [`processor.py`](file:///d:/projects/apex/DATASENTRY/backend/app/file_processing/processor.py) and [`documents.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/documents.py):
- **Firm-Isolated Directory Layout:** `storage/{firm_id}/{client_id}/{document_id}/{server_random_filename}` (no public static file serving; server-side filename prevents collisions and overwrite attacks).
- **Format & Content Validation:** Rejects traversal tokens (`..`, `/`, `\`, `:`), NUL bytes, unsupported extensions (`.csv`/`.xlsx` only), spoofed MIME headers, non-ZIP `.xlsx` payloads, non-text `.csv` magic bytes (`PK`, `%PDF-`, `MZ`, `\x7fELF`), OOXML VBA macros (`vbaProject.bin`), zip bombs (`> 60 MB` uncompressed), oversized files (`MAX_UPLOAD_SIZE_MB`), and excessive rows/columns (`MAX_UPLOAD_ROWS`, `MAX_UPLOAD_COLS`).
- **Temp File Cleanup:** Validation staging files are unlinked in `finally:` blocks regardless of parse outcome.
- **Download Protection:** Controlled streaming via `GET /api/documents/{id}/download` with `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, containment verification (`.is_relative_to(...)`), and `AUDIT_EVENT` (`DOCUMENT_DOWNLOADED`). `sample_data/` fallback is disabled in production (`ENVIRONMENT="production"` or `AUTH_MODE != "demo"`).

## 6. Financial Precision & AI Security Boundaries
- **Precision:** Calculations use Python `Decimal` (`ROUND_HALF_UP`) tailored to ISO 4217 decimal scales (`0`, `2`, `3` decimals) via [`currency.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/currency.py); API responses serialize monetary values as exact decimal strings.
- **AI Isolation ([`llm_service.py`](file:///d:/projects/apex/DATASENTRY/backend/app/agents/llm_service.py)):** Untrusted transaction fields are sanitized (`<` / `>` neutralized, control chars stripped, bounded length) and wrapped inside `<untrusted_transaction_data>` tags with system-level anti-injection rules. Model output is strictly schema-validated (no coercion on text/evidence/boolean scores, label-vs-score consistency enforced). Gemini cannot calculate amounts, alter balances, confirm accounting treatments, approve, apply, or verify corrections. API credentials are passed via request headers (`x-goog-api-key`), redacted from diagnostics/logs, and never exposed to the frontend.

## 7. Production Error Handling, CORS & Audit Trail
- **Production Error Masking:** Global exception handler in [`main.py`](file:///d:/projects/apex/DATASENTRY/backend/app/main.py) suppresses stack traces and filesystem paths when `ENVIRONMENT="production"`.
- **CORS:** `Settings` rejects wildcard `"*"` origins; `CORSMiddleware` limits methods to `GET, POST, PUT, DELETE, OPTIONS` and headers to `Authorization, Content-Type`.
- **Audit Trail:** Immutable `AuditEvent` records (`firm_id`, `actor_user_id`, `actor_role`, `before_json`, `after_json`) cover auth, user management, uploads/downloads/deletes, reconciliation runs, investigations, treatment confirmations, approvals, revocations, applications, verifications, and report exports without logging raw credentials.

## 8. Known Security Limitations
- No rate-limiting / account lockout middleware on `/api/auth/login` (rely on reverse proxy / WAF in production).
- Single firm-wide client visibility per role (per-client ACL restrictions within a firm are not implemented).
- Password reset (`POST /api/auth/forgot-password`) and user invites are audit-logged / configured via `SMTP_*` placeholders, but live SMTP email delivery requires wiring an email transport worker prior to public onboarding.
- SQLite does not support row-level `SELECT ... FOR UPDATE`; PostgreSQL is mandatory for multi-worker concurrency in production.
