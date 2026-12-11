from __future__ import annotations

from typing import FrozenSet

ROLE_PREPARER = "Associate / Preparer"
ROLE_APPROVER = "Approver"
ROLE_APPLIER = "Correction Applier"
ROLE_VERIFIER = "Verifier"
ROLE_ADMIN = "Firm Administrator"

CANONICAL_ROLES: tuple[str, ...] = (
    ROLE_PREPARER,
    ROLE_APPROVER,
    ROLE_APPLIER,
    ROLE_VERIFIER,
    ROLE_ADMIN,
)

LEGACY_ROLE_MAP: dict[str, str] = {
    "senior audit associate": ROLE_PREPARER,
    "senior associate, ca": ROLE_PREPARER,
    "senior associate": ROLE_PREPARER,
    "staff accountant": ROLE_PREPARER,
    "associate": ROLE_PREPARER,
    "preparer": ROLE_PREPARER,
    "associate / preparer": ROLE_PREPARER,
    "approver": ROLE_APPROVER,
    "reviewer": ROLE_APPROVER,
    "manager": ROLE_APPROVER,
    "correction applier": ROLE_APPLIER,
    "applier": ROLE_APPLIER,
    "verifier": ROLE_VERIFIER,
    "partner": ROLE_VERIFIER,
    "firm administrator": ROLE_ADMIN,
    "admin": ROLE_ADMIN,
    "administrator": ROLE_ADMIN,
}

# Granular permission keys enforced on backend routes
PERM_VIEW_WORKSPACE = "view_workspace"
PERM_MANAGE_CLIENTS = "manage_clients"
PERM_PREPARE_RECONCILIATION = "prepare_reconciliation"
PERM_INVESTIGATE_EXCEPTION = "investigate_exception"
PERM_APPROVE_CORRECTION = "approve_correction"
PERM_REVOKE_APPROVAL = "revoke_approval"
PERM_APPLY_CORRECTION = "apply_correction"
PERM_VERIFY_CORRECTION = "verify_correction"
PERM_CONFIRM_TREATMENT = "confirm_treatment"
PERM_MANAGE_SETTINGS = "manage_settings"
PERM_MANAGE_USERS = "manage_users"
PERM_MANAGE_ACCOUNTS = "manage_accounts"
PERM_EXPORT_REPORTS = "export_reports"
PERM_RUN_LLM_TEST = "run_llm_test"

# Strict separation: Firm Administrator is NOT automatically granted financial approve/apply/verify permissions.
ROLE_PERMISSIONS: dict[str, FrozenSet[str]] = {
    ROLE_PREPARER: frozenset({
        PERM_VIEW_WORKSPACE,
        PERM_MANAGE_CLIENTS,
        PERM_PREPARE_RECONCILIATION,
        PERM_INVESTIGATE_EXCEPTION,
        PERM_EXPORT_REPORTS,
        PERM_RUN_LLM_TEST,
    }),
    ROLE_APPROVER: frozenset({
        PERM_VIEW_WORKSPACE,
        PERM_INVESTIGATE_EXCEPTION,
        PERM_APPROVE_CORRECTION,
        PERM_REVOKE_APPROVAL,
        PERM_CONFIRM_TREATMENT,
        PERM_EXPORT_REPORTS,
    }),
    ROLE_APPLIER: frozenset({
        PERM_VIEW_WORKSPACE,
        PERM_APPLY_CORRECTION,
        PERM_EXPORT_REPORTS,
    }),
    ROLE_VERIFIER: frozenset({
        PERM_VIEW_WORKSPACE,
        PERM_VERIFY_CORRECTION,
        PERM_EXPORT_REPORTS,
    }),
    ROLE_ADMIN: frozenset({
        PERM_VIEW_WORKSPACE,
        PERM_MANAGE_CLIENTS,
        PERM_MANAGE_SETTINGS,
        PERM_MANAGE_USERS,
        PERM_MANAGE_ACCOUNTS,
        PERM_EXPORT_REPORTS,
        PERM_RUN_LLM_TEST,
    }),
}


def normalize_role(role: str | None) -> str:
    if not role:
        return ROLE_PREPARER
    cleaned = " ".join(role.strip().lower().split())
    return LEGACY_ROLE_MAP.get(cleaned, ROLE_PREPARER)


def is_canonical_role(role: str) -> bool:
    return role in CANONICAL_ROLES


def has_permission(role: str, permission: str) -> bool:
    canonical = role if role in CANONICAL_ROLES else normalize_role(role)
    return permission in ROLE_PERMISSIONS.get(canonical, frozenset())


def permissions_for_role(role: str) -> list[str]:
    canonical = role if role in CANONICAL_ROLES else normalize_role(role)
    return sorted(ROLE_PERMISSIONS.get(canonical, frozenset()))
