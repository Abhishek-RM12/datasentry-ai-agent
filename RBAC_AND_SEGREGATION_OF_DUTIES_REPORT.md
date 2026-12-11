# RBAC and Segregation of Duties Report (Phase 2)

## Scope
Implementation and verification of canonical backend role-based access control (RBAC), firm user management, inactive-user blocking, and configurable Segregation of Duties (SoD) across DataSentry.

## Implemented
1. **Canonical Backend Roles ([`rbac.py`](file:///d:/projects/apex/DATASENTRY/backend/app/core/rbac.py)):**
   - Enforced exactly five canonical roles: `Associate / Preparer`, `Approver`, `Correction Applier`, `Verifier`, `Firm Administrator`.
   - Mapped legacy role names via `LEGACY_ROLE_MAP` and `normalize_role(...)` (`Senior Audit Associate` / `Staff Accountant` -> `Associate / Preparer`).
   - Enforced strict role-permission matrix (`ROLE_PERMISSIONS`):
     - `Associate / Preparer`: `view_workspace`, `manage_clients`, `prepare_reconciliation`, `investigate_exception`, `export_reports`, `run_llm_test`.
     - `Approver`: `view_workspace`, `investigate_exception`, `approve_correction`, `revoke_approval`, `confirm_treatment`, `export_reports`.
     - `Correction Applier`: `view_workspace`, `apply_correction`, `export_reports`.
     - `Verifier`: `view_workspace`, `verify_correction`, `export_reports`.
     - `Firm Administrator`: `view_workspace`, `manage_clients`, `manage_settings`, `manage_users`, `manage_accounts`, `export_reports`, `run_llm_test` (intentionally excluded from financial `approve_correction`, `revoke_approval`, `apply_correction`, and `verify_correction`).
2. **Self-Registration Hardening & Firm User Management ([`auth.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/auth.py), [`users.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/users.py)):**
   - `POST /api/auth/register` ignores client-supplied role strings, provisions an isolated `Firm` + `FirmSettings` + default starter `AccountHead` catalog, and assigns `Firm Administrator` to the registering founder.
   - Added `/api/users` (`GET`, `POST`, `PUT /{user_id}/role`, `PUT /{user_id}/status`), strictly tenant-scoped to `current_user.firm_id` and restricted to `Firm Administrator`. Prevents deactivating self or removing the last active `Firm Administrator` (`HTTP 409`).
3. **Backend Route & Service Enforcement ([`security.py`](file:///d:/projects/apex/DATASENTRY/backend/app/core/security.py), [`orchestrator.py`](file:///d:/projects/apex/DATASENTRY/backend/app/agents/orchestrator.py)):**
   - `get_current_user` rejects deactivated accounts (`user.is_active == False`) with `HTTP 403`. `POST /api/auth/login` also blocks inactive accounts (`HTTP 403`).
   - Added `require_permission(permission)` FastAPI dependencies across [`clients.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/clients.py), [`reconciliations.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/reconciliations.py), [`operations.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/operations.py), and [`users.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/users.py).
   - Enforced configurable SoD flags (`enforce_segregation_of_duties`, `prevent_self_approval`, `prevent_same_user_apply_verify` on `FirmSettings`):
     - Preparer who created the run (`created_by_user_id`) cannot approve its corrections (`HTTP 403`) when `prevent_self_approval` is enabled.
     - User who applied a correction (`applied_by_user_id`) cannot verify that correction (`HTTP 403`) when `prevent_same_user_apply_verify` is enabled.
   - Added `actor_user_id` and `actor_role` attribution across `ReconciliationRun`, `ApprovalDecision`, `LedgerAdjustment`, `JournalEntry`, and `AuditEvent`.
4. **Minimal Frontend Integration ([`AuthPage.tsx`](file:///d:/projects/apex/DATASENTRY/frontend/src/pages/AuthPage.tsx), [`EvidenceInspector.tsx`](file:///d:/projects/apex/DATASENTRY/frontend/src/components/EvidenceInspector.tsx), [`SettingsPage.tsx`](file:///d:/projects/apex/DATASENTRY/frontend/src/pages/SettingsPage.tsx)):**
   - Removed free-text role input from registration UI; added quick Demo Persona selector buttons for the 5 seeded demo accounts.
   - Gated visible inspector buttons by user permissions (while backend enforces authoritatively) and added SoD settings + Team & Role Management panel for `Firm Administrator`.

## Tested and Passed
Verified in [`test_rbac_and_sod.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_rbac_and_sod.py) (`4 passed`), [`test_reconciliation.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_reconciliation.py), and [`test_financial_security.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_financial_security.py):
- Unauthenticated `HTTP 401` on protected endpoints and `HTTP 403` for every forbidden role/permission combination (including `Firm Administrator` blocked from financial approval/application/verification/run creation).
- Registration ignoring arbitrary `role` values and forcing `Firm Administrator`; legacy role normalization (`Senior Audit Associate` -> `Associate / Preparer`).
- Self-approval prevention (`HTTP 403`) and same-user apply/verify prevention (`HTTP 403`), plus SoD configurability via `FirmSettings`.
- Inactive user rejection (`HTTP 403`) on both existing tokens and fresh `/auth/login`.
- Cross-firm `Firm Administrator` user isolation (`HTTP 404` on foreign user IDs).
- Audit trail recording `actor_user_id` and `actor_role`.

## Tested and Failed
- `0` failures in the final Phase 4 verification run (`45 passed, 0 failed`).

## Not Tested
- Live interactive browser click-through of role switching in `AuthPage.tsx`, `SettingsPage.tsx` team role updates, and permission-filtered `EvidenceInspector.tsx` buttons was not executed in a headless browser session during this backend/build task (only `tsc -b && vite build` was run).

## Remaining Limitations
- Individual client-level permission scoping within a firm (e.g., restricting an associate to a subset of the firm's clients) is not implemented; permissions apply firm-wide.
- In single-accountant practices, a `Firm Administrator` can toggle `prevent_self_approval` / `prevent_same_user_apply_verify` off via `PUT /api/settings`, though all changes are audit-logged.
- Invite/password-reset email delivery remains simulated in `AUTH_MODE="demo"`.
