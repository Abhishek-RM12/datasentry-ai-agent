from __future__ import annotations

EXCEPTION_STATUS_OPEN = "Open"
EXCEPTION_STATUS_APPROVED = "Approved"
EXCEPTION_STATUS_APPLIED = "Applied"
EXCEPTION_STATUS_PENDING_VERIFICATION = "Pending Verification"
EXCEPTION_STATUS_VERIFIED = "Verified"
EXCEPTION_STATUS_RESOLVED = "Resolved"
EXCEPTION_STATUS_REJECTED = "Rejected"

CANONICAL_EXCEPTION_STATUSES: tuple[str, ...] = (
    EXCEPTION_STATUS_OPEN,
    EXCEPTION_STATUS_APPROVED,
    EXCEPTION_STATUS_APPLIED,
    EXCEPTION_STATUS_PENDING_VERIFICATION,
    EXCEPTION_STATUS_VERIFIED,
    EXCEPTION_STATUS_RESOLVED,
    EXCEPTION_STATUS_REJECTED,
)

# Fully closed states that allow a reconciliation run to reach Completed.
TERMINAL_COMPLETED_STATUSES: tuple[str, ...] = (
    EXCEPTION_STATUS_VERIFIED,
    EXCEPTION_STATUS_RESOLVED,
)

# Terminal states that cannot be reopened through ordinary correction endpoints.
TERMINAL_IMMUTABLE_STATUSES: tuple[str, ...] = (
    EXCEPTION_STATUS_VERIFIED,
    EXCEPTION_STATUS_RESOLVED,
    EXCEPTION_STATUS_REJECTED,
)

# Allowed explicit state transitions
ALLOWED_EXCEPTION_TRANSITIONS: dict[str, frozenset[str]] = {
    EXCEPTION_STATUS_OPEN: frozenset({
        EXCEPTION_STATUS_APPROVED,
        EXCEPTION_STATUS_REJECTED,
        EXCEPTION_STATUS_RESOLVED,
    }),
    EXCEPTION_STATUS_APPROVED: frozenset({
        EXCEPTION_STATUS_APPLIED,
        EXCEPTION_STATUS_PENDING_VERIFICATION,
        EXCEPTION_STATUS_OPEN,  # Only via authorized revocation with audit logging
    }),
    EXCEPTION_STATUS_APPLIED: frozenset({
        EXCEPTION_STATUS_PENDING_VERIFICATION,
        EXCEPTION_STATUS_VERIFIED,
    }),
    EXCEPTION_STATUS_PENDING_VERIFICATION: frozenset({
        EXCEPTION_STATUS_VERIFIED,
    }),
    EXCEPTION_STATUS_VERIFIED: frozenset(),
    EXCEPTION_STATUS_RESOLVED: frozenset(),
    EXCEPTION_STATUS_REJECTED: frozenset(),
}

LEGACY_STATUS_MAP: dict[str, str] = {
    "Needs Investigation": EXCEPTION_STATUS_OPEN,
    "Investigating": EXCEPTION_STATUS_OPEN,
    "Correction Suggested": EXCEPTION_STATUS_OPEN,
    "Awaiting Approval": EXCEPTION_STATUS_OPEN,
    "Open": EXCEPTION_STATUS_OPEN,
    "Approved": EXCEPTION_STATUS_APPROVED,
    "Applied": EXCEPTION_STATUS_PENDING_VERIFICATION,
    "Pending Verification": EXCEPTION_STATUS_PENDING_VERIFICATION,
    "Verified": EXCEPTION_STATUS_VERIFIED,
    "Resolved": EXCEPTION_STATUS_RESOLVED,
    "Rejected": EXCEPTION_STATUS_REJECTED,
}


def validate_exception_transition(current_status: str, target_status: str, *, context: str = "") -> None:
    """
    Validate an exception lifecycle transition against the strict state machine.
    Raises ValueError (mapped to HTTP 409 Conflict) on any invalid transition.
    """
    allowed = ALLOWED_EXCEPTION_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        prefix = f"{context}: " if context else ""
        raise ValueError(
            f"{prefix}Invalid exception state transition '{current_status}' -> '{target_status}'."
        )
