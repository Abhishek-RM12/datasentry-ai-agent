# Correction State Machine Report (Phase 3)

## Scope
Implementation and verification of the deterministic exception lifecycle state machine, revocation workflow, atomic concurrency-safe correction application, and reconciliation run completion rules.

## Implemented
1. **Centralized Lifecycle State Machine ([`state_machine.py`](file:///d:/projects/apex/DATASENTRY/backend/app/reconciliation/state_machine.py)):**
   - Enforced transitions:
     - `Open -> Approved | Rejected | Resolved`
     - `Approved -> Applied | Pending Verification | Open` (via authorized revocation only)
     - `Applied -> Pending Verification | Verified`
     - `Pending Verification -> Verified`
     - Terminal locked states (`Verified`, `Resolved`, `Rejected`): zero outbound transitions via ordinary correction endpoints.
   - Normalized legacy statuses (`Needs Investigation`, `Investigating`, `Correction Suggested`, `Awaiting Approval`) -> `Open`, and legacy unverified `Applied` -> `Pending Verification`.
2. **Backend Enforcement & Revocation ([`orchestrator.py`](file:///d:/projects/apex/DATASENTRY/backend/app/agents/orchestrator.py), [`operations.py`](file:///d:/projects/apex/DATASENTRY/backend/app/api/operations.py)):**
   - Added `POST /api/exceptions/{exception_id}/revoke` (`PERM_REVOKE_APPROVAL`) requiring a minimum 3-character audit reason, transitioning `Approved -> Open`, recording an `ApprovalDecision(decision="revoked")` and `APPROVAL_REVOKED` `AuditEvent`.
   - Rejects `manual_resolved` and `rejected` once an exception leaves `Open` (`HTTP 409 Conflict`), prevents silent reopening of `Rejected`/`Resolved`, and rejects mutations on `Verified` items (`HTTP 409`).
3. **Concurrency-Safe Atomic Application & Verification (`orchestrator.py`):**
   - On PostgreSQL dialects, acquires row-level `SELECT ... FOR UPDATE` (`with_for_update()`).
   - Across both SQLite and PostgreSQL, executes atomic conditional state `UPDATE` (`WHERE id = :id AND firm_id = :fid AND status = 'Approved'`) verifying `rowcount == 1`, backed by unique database constraints on `LedgerAdjustment.exception_id` and `JournalEntry.exception_id` (`IntegrityError` caught and converted to `HTTP 409`).
   - Transitions atomically from `Approved` through the `Applied` milestone into `Pending Verification` so no applied correction is treated as complete before verification.
   - `verify_applied_correction` accepts `Applied` or `Pending Verification`, uses atomic conditional `UPDATE` + `verified_at is None` check, enforces SoD (`applier != verifier`), and updates `exception.adjustment` and `exception.journal_entry`.
4. **Reconciliation Run Completion Rules (`_recalculate_run_open_state`):**
   - `Flagged`: any `Critical` exception remains `Open` or `Rejected`.
   - `Pending Correction`: non-critical `Open`, `Approved`, or `Rejected` items remain.
   - `Pending Verification`: all exceptions are applied (`Applied` or `Pending Verification`) and awaiting verification (`Completed` is strictly blocked).
   - `Completed`: zero exceptions remain outside `("Verified", "Resolved")`.

## Tested and Passed
Verified in [`test_state_machine_and_concurrency.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_state_machine_and_concurrency.py) (`3 passed`), [`test_reconciliation.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_reconciliation.py), and [`test_financial_security.py`](file:///d:/projects/apex/DATASENTRY/backend/tests/test_financial_security.py):
- Every valid and invalid edge in `validate_exception_transition` unit tests.
- Full API lifecycle (`Open -> Approved -> Open (revoke) -> Approved -> Pending Verification -> Verified`), confirming `HTTP 409` on invalid transitions, double application, double verification, and post-approval `manual_resolved`/`rejected`.
- Multithreaded `ThreadPoolExecutor(max_workers=4)` concurrent `POST /apply-correction` test against SQLite: exactly `1` `HTTP 200`, `3` `HTTP 409`, and `1` `LedgerAdjustment` row in the database.
- `run_status` transitioning `Pending Correction -> Pending Verification -> Completed` strictly in order, never marking `Completed` while `Pending Verification`.
- `TransactionRecord` rows verified untouched before and after lifecycle completion.

## Tested and Failed
- Intermediate failure caught and fixed during Phase 3 verification: `verify_applied_correction` called `db.refresh(exception)` before flushing changes to `exception.adjustment.verified_by`, causing `verified_by` to return `None` in the API response. Fixed by calling `db.refresh(exception)` immediately after the conditional `UPDATE` and flushing `exception.adjustment` before `_recalculate_run_open_state`.
- Final regression run: `0` failures (`45 passed`).

## Not Tested
- PostgreSQL `with_for_update()` locking path was inspected in code and guarded by dialect branching (`dialect_name != "sqlite"`), but runtime tests executed exclusively on SQLite.

## Remaining Limitations
- Because SQLite does not support `SELECT ... FOR UPDATE`, SQLite concurrency safety relies on the atomic conditional `UPDATE` (`WHERE status = 'Approved'`), SQLite transaction locking, and database `UNIQUE(exception_id)` constraints.
- Rejected exceptions are terminal (`Rejected` cannot reopen directly); an accountant must create a new reconciliation run or handle out-of-band if a rejection is later reversed.
