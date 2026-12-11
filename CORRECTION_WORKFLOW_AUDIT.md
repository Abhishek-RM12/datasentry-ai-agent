# Correction Workflow Audit: DataSentry

> **Review Date**: 2026-12-11  
> **Scope**: `DiscrepancyException` approval, ledger adjustment posting, verification, and run completion semantics.

---

## 1. Original Problem
In the prior implementation of `apply_exception_decision()` (`backend/app/agents/orchestrator.py`), clicking **Approve Correction** (`decision="approved"`) set `exception.status = "Approved"`, recorded an `ApprovalDecision` row, and **immediately excluded the exception from `remaining_open`** (`status.notin_(["Approved", "Resolved"])`)—transitioning `ReconciliationRun.status` to `"Completed"` and dropping `unresolved_variance` to `$0.00` **without actually creating or applying any accounting adjustment**.

## 2. Root Cause
Approval of an AI/heuristic suggestion was conflated with execution and verification of an accounting correction. There was no `LedgerAdjustment` entity and no distinct `Applied` or `Verified` lifecycle states.

## 3. Files Changed
- `backend/app/models/entities.py` (`LedgerAdjustment` table + expanded `DiscrepancyException.status` lifecycle)
- `backend/app/models/__init__.py`
- `backend/app/agents/orchestrator.py` (`apply_exception_decision`, `apply_approved_correction`, `verify_applied_correction`, `_recalculate_run_open_state`)
- `backend/app/api/operations.py` (`POST /api/exceptions/{id}/apply-correction`, `POST /api/exceptions/{id}/verify`, updated open-exception filters)
- `backend/app/api/clients.py`, `backend/app/api/reconciliations.py`, `backend/app/reports/generator.py`
- `frontend/src/types/index.ts`, `frontend/src/components/ui/Badge.tsx`, `frontend/src/components/EvidenceInspector.tsx`, `frontend/src/pages/ReconciliationPage.tsx`, `frontend/src/pages/ExceptionsPage.tsx`, `frontend/src/pages/AuditTrailPage.tsx`

## 4. Fix Implemented (Explicit 3-Stage Correction Lifecycle)
1. **`Approved` (Authorization Only)**:
   - `POST /api/exceptions/{id}/decision` with `decision="approved"` moves status to `"Approved"` and logs `EXCEPTION_APPROVED` with `correction_applied: false`.
   - The exception **remains unresolved**, `unresolved_variance` is **not** reduced, and the run **cannot** become `"Completed"` (transitions to `"Pending Correction"` if all open items are approved awaiting application).
2. **`Applied` (Controlled Ledger Adjustment)**:
   - `POST /api/exceptions/{id}/apply-correction` enforces `exception.status == "Approved"` (returns `409 Conflict` if unapproved or already applied).
   - Preserves original `TransactionRecord` rows untouched (`debit`, `credit`, `signed_amount`, `description` immutable).
   - Inserts an immutable `LedgerAdjustment` row (`ADJ-XXXX`, deterministic `adjustment_amount`, `account_head`, `direction`, `original_bank_amount`, `original_cashbook_amount`, `approved_by`, `applied_by`).
   - Transitions exception status to `"Applied"`, reduces `unresolved_variance`, and logs `CORRECTION_APPLIED` with before/after JSON to `AuditEvent`.
3. **`Verified` (Secondary Review)**:
   - `POST /api/exceptions/{id}/verify` enforces `exception.status == "Applied"`, stamps `verified_by`/`verified_at` on `LedgerAdjustment`, transitions exception status to `"Verified"`, and logs `CORRECTION_VERIFIED` to `AuditEvent`.
4. **Run Completion Gate**:
   - `ReconciliationRun.status` transitions to `"Completed"` **only** when zero exceptions remain outside `{"Applied", "Verified", "Resolved"}`.

## 5. Migration Notes (Non-Silent Workflow Change)
- **Database Schema**: Existing local SQLite databases created before this change do not automatically receive the new `ledger_adjustments` table via `ALTER`. Recreating `datasentry.db` (or running an Alembic migration in PostgreSQL) creates `ledger_adjustments`.
- **Semantic Change**: Previously, existing exceptions in `"Approved"` status were treated as resolved. Under the corrected workflow, any pre-existing `"Approved"` exception now appears as open (`Approved`, pending application) until **Apply Approved Correction** is executed or it is manually marked **Resolved**.

## 6. Test Proving the Fix
- `test_correction_workflow_states_and_original_record_preservation` (`backend/tests/test_financial_security.py`) and `test_auth_and_end_to_end_reconciliation_lifecycle` (`backend/tests/test_reconciliation.py`) prove:
  - Premature `/apply-correction` before approval returns `409`.
  - `Approved` keeps `run_status == "Pending Correction"` and `unresolved_variance == 45.0`.
  - Premature `/verify` before `/apply-correction` returns `409`.
  - `/apply-correction` creates `LedgerAdjustment`, sets `Applied`, reduces `unresolved_variance` to `0.0`, and completes the run.
  - `/verify` sets `Verified`, `TransactionRecord` rows remain identical, and `AuditEvent` logs `EXCEPTION_APPROVED`, `CORRECTION_APPLIED`, and `CORRECTION_VERIFIED`.

## 7. Remaining Limitations
- `LedgerAdjustment` posts an internal DataSentry adjustment record rather than pushing journal entries into an external ERP/accounting API (Xero, QuickBooks, Tally, NetSuite).
- Segregation-of-duties (preventing the same user from both applying and verifying a correction) is not yet enforced at the RBAC layer because the v1 demo workspace runs with a single associate user.
