from collections import defaultdict
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.agents.llm_service import llm_diagnostics, test_llm_connectivity
from app.agents.orchestrator import (
    apply_approved_correction,
    apply_exception_decision,
    confirm_exception_accounting_treatment,
    reinvestigate_single_exception,
    revoke_exception_approval,
    verify_applied_correction,
)
from app.api.reconciliations import _serialize_exception, _serialize_txn
from app.audit.service import record_audit_event
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import (
    PERM_APPLY_CORRECTION,
    PERM_APPROVE_CORRECTION,
    PERM_CONFIRM_TREATMENT,
    PERM_EXPORT_REPORTS,
    PERM_INVESTIGATE_EXCEPTION,
    PERM_MANAGE_ACCOUNTS,
    PERM_MANAGE_SETTINGS,
    PERM_REVOKE_APPROVAL,
    PERM_RUN_LLM_TEST,
    PERM_VERIFY_CORRECTION,
    PERM_VIEW_WORKSPACE,
)
from app.core.security import get_firm_exception, get_firm_run, require_permission
from app.models.entities import (
    AccountHead,
    AuditEvent,
    Client,
    DiscrepancyException,
    Firm,
    FirmSettings,
    JournalEntry,
    ReconciliationRun,
    TransactionRecord,
    User,
)
from app.reconciliation.accounting import ensure_firm_default_accounts
from app.reconciliation.currency import format_money
from app.reconciliation.state_machine import TERMINAL_COMPLETED_STATUSES
from app.reports.generator import (
    build_report_payload,
    export_report_csv,
    export_report_pdf,
    export_report_xlsx,
    log_report_generation,
)
from app.schemas.schemas import (
    AccountHeadCreateRequest,
    AccountingTreatmentConfirmRequest,
    ExceptionDecisionRequest,
    ExceptionRevokeRequest,
    SettingsUpdateRequest,
)

router = APIRouter(tags=["operations"])


@router.get("/dashboard/overview")
def get_dashboard_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    firm_id = current_user.firm_id
    clients = db.query(Client).filter(Client.firm_id == firm_id).all()
    client_map = {c.id: c for c in clients}
    runs = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.firm_id == firm_id)
        .order_by(ReconciliationRun.created_at.desc())
        .all()
    )
    txns_count = db.query(TransactionRecord).filter(TransactionRecord.firm_id == firm_id).count()
    exceptions = (
        db.query(DiscrepancyException)
        .filter(DiscrepancyException.firm_id == firm_id)
        .order_by(DiscrepancyException.created_at.desc())
        .all()
    )

    completed_runs = sum(1 for r in runs if r.status == "Completed")
    unresolved_exceptions = [e for e in exceptions if e.status not in TERMINAL_COMPLETED_STATUSES]
    pending_approvals = [e for e in exceptions if e.status in {"Open", "Approved", "Applied", "Pending Verification"}]

    status_counts = defaultdict(int)
    for r in runs:
        status_counts[r.status] += 1

    # Aggregate real monthly/period activity from runs
    period_buckets: dict[str, dict[str, int]] = {}
    for r in reversed(runs):
        label = r.period_label
        s = r.summary_json or {}
        if label not in period_buckets:
            period_buckets[label] = {"period": label, "reconciled": 0, "exceptions": 0}
        period_buckets[label]["reconciled"] += int(s.get("matched_transactions", 0))
        period_buckets[label]["exceptions"] += int(s.get("unresolved_exceptions", 0))

    match_rates = [float((r.summary_json or {}).get("match_rate_pct", 0.0)) for r in runs if r.summary_json]
    avg_match_rate = round(sum(match_rates) / len(match_rates), 1) if match_rates else 0.0

    recent_runs = [
        {
            "id": r.id,
            "run_code": r.run_code,
            "client_id": r.client_id,
            "client_name": client_map[r.client_id].business_name if r.client_id in client_map else "",
            "currency": r.currency or (client_map[r.client_id].currency if r.client_id in client_map else "USD"),
            "period_label": r.period_label,
            "status": r.status,
            "match_rate_pct": (r.summary_json or {}).get("match_rate_pct", 0.0),
            "unresolved_exceptions": (r.summary_json or {}).get("unresolved_exceptions", 0),
            "is_demo_data": r.is_demo_data,
            "created_at": r.created_at.isoformat(),
        }
        for r in runs[:6]
    ]

    run_ccy_map = {r.id: (r.currency or (client_map[r.client_id].currency if r.client_id in client_map else "USD")) for r in runs}
    priority_order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    sorted_exc = sorted(
        unresolved_exceptions,
        key=lambda e: (priority_order.get(e.severity, 9), -abs(e.difference_amount)),
    )
    recent_exceptions = [
        {
            "id": e.id,
            "run_id": e.run_id,
            "client_id": e.client_id,
            "client_name": client_map[e.client_id].business_name if e.client_id in client_map else "",
            "currency": run_ccy_map.get(e.run_id, "USD"),
            "exception_code": e.exception_code,
            "category": e.category,
            "severity": e.severity,
            "status": e.status,
            "title": e.title,
            "difference_amount": format_money(e.difference_amount, run_ccy_map.get(e.run_id, "USD")),
        }
        for e in sorted_exc[:6]
    ]

    return {
        "kpis": {
            "total_clients": len(clients),
            "reconciliations_completed": completed_runs,
            "total_runs": len(runs),
            "transactions_processed": txns_count,
            "unresolved_discrepancies": len(unresolved_exceptions),
            "pending_approvals": len(pending_approvals),
            "average_match_rate": avg_match_rate,
        },
        "status_overview": dict(status_counts),
        "monthly_activity": list(period_buckets.values()),
        "recent_runs": recent_runs,
        "recent_exceptions": recent_exceptions,
        "has_demo_data": any(c.is_demo_data for c in clients),
        "llm_mode": "llm" if settings.is_llm_configured else "deterministic_demo",
        "llm_diagnostics": llm_diagnostics.snapshot(),
    }


@router.get("/transactions")
def list_transactions(
    client_id: int | None = Query(default=None),
    run_id: int | None = Query(default=None),
    source_type: str = Query(default=""),
    match_status: str = Query(default=""),
    q: str = Query(default=""),
    limit: int = Query(default=250, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    firm_id = current_user.firm_id
    query = db.query(TransactionRecord).filter(TransactionRecord.firm_id == firm_id)
    if client_id is not None:
        query = query.filter(TransactionRecord.client_id == client_id)
    if run_id is not None:
        query = query.filter(TransactionRecord.run_id == run_id)
    if source_type:
        query = query.filter(TransactionRecord.source_type == source_type)
    if match_status:
        query = query.filter(TransactionRecord.match_status == match_status)

    rows = query.order_by(TransactionRecord.run_id.desc(), TransactionRecord.row_number.asc()).limit(limit).all()
    clients = {c.id: c.business_name for c in db.query(Client).filter(Client.firm_id == firm_id).all()}
    run_objs = db.query(ReconciliationRun).filter(ReconciliationRun.firm_id == firm_id).all()
    runs = {r.id: r.run_code for r in run_objs}
    run_ccy = {r.id: (r.currency or "USD") for r in run_objs}

    if q.strip():
        needle = q.strip().lower()
        rows = [
            t for t in rows
            if needle in t.description.lower() or needle in t.reference.lower() or needle in t.source_row_id.lower()
        ]

    out = []
    for t in rows:
        item = _serialize_txn(t, run_ccy.get(t.run_id, "USD"))
        item["run_id"] = t.run_id
        item["run_code"] = runs.get(t.run_id, "")
        item["client_id"] = t.client_id
        item["client_name"] = clients.get(t.client_id, "")
        out.append(item)
    return out


@router.get("/exceptions")
def list_exceptions(
    client_id: int | None = Query(default=None),
    run_id: int | None = Query(default=None),
    status_filter: str = Query(default=""),
    category: str = Query(default=""),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    firm_id = current_user.firm_id
    query = db.query(DiscrepancyException).filter(DiscrepancyException.firm_id == firm_id)
    if client_id is not None:
        query = query.filter(DiscrepancyException.client_id == client_id)
    if run_id is not None:
        query = query.filter(DiscrepancyException.run_id == run_id)
    if status_filter:
        query = query.filter(DiscrepancyException.status == status_filter)
    if category:
        query = query.filter(DiscrepancyException.category == category)

    items = query.order_by(DiscrepancyException.run_id.desc(), DiscrepancyException.exception_code.asc()).all()
    clients = {c.id: c.business_name for c in db.query(Client).filter(Client.firm_id == firm_id).all()}
    run_objs = db.query(ReconciliationRun).filter(ReconciliationRun.firm_id == firm_id).all()
    runs = {r.id: r.run_code for r in run_objs}
    run_ccy = {r.id: (r.currency or "USD") for r in run_objs}

    out = []
    for e in items:
        s = _serialize_exception(db, e, run_ccy.get(e.run_id, "USD"))
        s["client_name"] = clients.get(e.client_id, "")
        s["run_code"] = runs.get(e.run_id, "")
        out.append(s)
    return out


@router.get("/accounts")
def list_account_heads(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    accounts = ensure_firm_default_accounts(db, current_user.firm_id)
    db.commit()
    return [
        {
            "id": a.id,
            "firm_id": a.firm_id,
            "code": a.code,
            "name": a.name,
            "account_type": a.account_type,
            "normal_balance": a.normal_balance,
            "is_bank_cash": a.is_bank_cash,
            "is_active": a.is_active,
            "is_demo_default": a.is_demo_default,
        }
        for a in accounts
    ]


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
def create_account_head(
    payload: AccountHeadCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_ACCOUNTS)),
):
    code_clean = payload.code.strip().upper()
    existing = (
        db.query(AccountHead)
        .filter(AccountHead.firm_id == current_user.firm_id, AccountHead.code == code_clean)
        .first()
    )
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Account code '{code_clean}' already exists.")
    head = AccountHead(
        firm_id=current_user.firm_id,
        code=code_clean,
        name=payload.name.strip(),
        account_type=payload.account_type,
        normal_balance=payload.normal_balance,
        is_bank_cash=payload.is_bank_cash,
        is_active=True,
        is_demo_default=False,
    )
    db.add(head)
    db.flush()
    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="ACCOUNT_HEAD_CREATED",
        entity_type="account_head",
        entity_id=head.code,
        after_json={"code": head.code, "name": head.name, "account_type": head.account_type},
        details=f"Added firm Chart of Accounts head {head.code} - {head.name}.",
    )
    db.commit()
    db.refresh(head)
    return {
        "id": head.id,
        "firm_id": head.firm_id,
        "code": head.code,
        "name": head.name,
        "account_type": head.account_type,
        "normal_balance": head.normal_balance,
        "is_bank_cash": head.is_bank_cash,
        "is_active": head.is_active,
        "is_demo_default": head.is_demo_default,
    }


@router.get("/journal-entries")
def list_journal_entries(
    run_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    q = db.query(JournalEntry).filter(JournalEntry.firm_id == current_user.firm_id)
    if run_id is not None:
        q = q.filter(JournalEntry.run_id == run_id)
    entries = q.order_by(JournalEntry.id.desc()).all()
    return [
        {
            "id": je.id,
            "entry_code": je.entry_code,
            "client_id": je.client_id,
            "run_id": je.run_id,
            "exception_id": je.exception_id,
            "adjustment_id": je.adjustment_id,
            "currency": je.currency,
            "accounting_date": je.accounting_date,
            "description": je.description,
            "status": je.status,
            "total_debits": format_money(je.total_debits, je.currency),
            "total_credits": format_money(je.total_credits, je.currency),
            "approved_by_user_id": je.approved_by_user_id,
            "approved_by": je.approved_by,
            "applied_by_user_id": je.applied_by_user_id,
            "applied_by": je.applied_by,
            "verified_by_user_id": je.verified_by_user_id,
            "verified_by": je.verified_by,
            "audit_ref": je.audit_ref,
        }
        for je in entries
    ]


@router.post("/exceptions/{exception_id}/confirm-treatment")
def confirm_treatment_endpoint(
    exception_id: int,
    payload: AccountingTreatmentConfirmRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_CONFIRM_TREATMENT)),
):
    exc, run = get_firm_exception(db, exception_id, current_user.firm_id)
    try:
        updated = confirm_exception_accounting_treatment(
            db,
            exception=exc,
            run=run,
            treatment_mode=payload.treatment_mode,
            description=payload.description,
            accounting_date=payload.accounting_date,
            assumptions_acknowledged=payload.assumptions_acknowledged,
            lines=[ln.model_dump() for ln in payload.lines],
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(err)) from err

    return {"exception": _serialize_exception(db, updated), "run_status": run.status}


@router.post("/exceptions/{exception_id}/decision")
def decide_exception(
    exception_id: int,
    payload: ExceptionDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_APPROVE_CORRECTION)),
):
    exc, run = get_firm_exception(db, exception_id, current_user.firm_id)

    try:
        updated = apply_exception_decision(
            db,
            exception=exc,
            run=run,
            decision=payload.decision,
            comment=payload.comment,
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            accounting_treatment=(
                {
                    **payload.accounting_treatment.model_dump(),
                    "lines": [ln.model_dump() for ln in payload.accounting_treatment.lines],
                }
                if payload.accounting_treatment
                else None
            ),
        )
    except PermissionError as perm_err:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(perm_err)) from perm_err
    except ValueError as exc_err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc_err)) from exc_err
    return {
        "exception": _serialize_exception(db, updated, run.currency),
        "run_status": run.status,
        "run_summary": run.summary_json,
    }


@router.post("/exceptions/{exception_id}/revoke")
def revoke_exception_endpoint(
    exception_id: int,
    payload: ExceptionRevokeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_REVOKE_APPROVAL)),
):
    exc, run = get_firm_exception(db, exception_id, current_user.firm_id)

    try:
        updated = revoke_exception_approval(
            db,
            exception=exc,
            run=run,
            comment=payload.comment,
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    except ValueError as exc_err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc_err)) from exc_err

    return {
        "exception": _serialize_exception(db, updated, run.currency),
        "run_status": run.status,
        "run_summary": run.summary_json,
    }


@router.post("/exceptions/{exception_id}/apply-correction")
def apply_correction_endpoint(
    exception_id: int,
    payload: ExceptionDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_APPLY_CORRECTION)),
):
    exc, run = get_firm_exception(db, exception_id, current_user.firm_id)

    try:
        updated = apply_approved_correction(
            db,
            exception=exc,
            run=run,
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            notes=payload.comment if payload else "",
        )
    except PermissionError as perm_err:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(perm_err)) from perm_err
    except ValueError as exc_err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc_err)) from exc_err

    return {
        "exception": _serialize_exception(db, updated, run.currency),
        "run_status": run.status,
        "run_summary": run.summary_json,
    }


@router.post("/exceptions/{exception_id}/verify")
def verify_correction_endpoint(
    exception_id: int,
    payload: ExceptionDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VERIFY_CORRECTION)),
):
    exc, run = get_firm_exception(db, exception_id, current_user.firm_id)

    try:
        updated = verify_applied_correction(
            db,
            exception=exc,
            run=run,
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
            notes=payload.comment if payload else "",
        )
    except PermissionError as perm_err:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(perm_err)) from perm_err
    except ValueError as exc_err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc_err)) from exc_err

    return {
        "exception": _serialize_exception(db, updated, run.currency),
        "run_status": run.status,
        "run_summary": run.summary_json,
    }


@router.post("/exceptions/{exception_id}/investigate")
def investigate_exception(
    exception_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVESTIGATE_EXCEPTION)),
):
    exc, run = get_firm_exception(db, exception_id, current_user.firm_id)

    updated, trace = reinvestigate_single_exception(
        db,
        exception=exc,
        run=run,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return {
        "exception": _serialize_exception(db, updated),
        "trace": trace,
        "llm_diagnostics": llm_diagnostics.snapshot(),
    }


@router.get("/diagnostics/llm-status")
def get_llm_status(
    _: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    return llm_diagnostics.snapshot()


@router.post("/diagnostics/llm-test")
def run_llm_connectivity_test(
    _: User = Depends(require_permission(PERM_RUN_LLM_TEST)),
):
    """
    Protected real LLM connectivity test.
    Disabled in production environments; never modifies financial/audit data or exposes API keys.
    """
    if settings.ENVIRONMENT == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Live diagnostic probe endpoint is disabled in production environments.",
        )
    result = test_llm_connectivity()
    return {
        **result,
        "diagnostics": llm_diagnostics.snapshot(),
    }


@router.get("/reports/{run_id}/summary")
def get_report_summary(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPORT_REPORTS)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)
    return build_report_payload(db, run)


@router.get("/reports/{run_id}/export")
def export_report(
    run_id: int,
    format: str = Query(default="csv", pattern="^(csv|xlsx|pdf)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPORT_REPORTS)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)

    payload = build_report_payload(db, run)
    log_report_generation(db, run, format)
    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="REPORT_EXPORTED",
        entity_type="reconciliation_run",
        entity_id=run.run_code,
        client_id=run.client_id,
        run_id=run.id,
        after_json={"format": format, "status": run.status},
        details=f"Exported {format.upper()} reconciliation report for {run.run_code}.",
    )
    db.commit()

    filename_base = f"DataSentry_{run.run_code}_{run.period_label.replace(' ', '_')}"
    if format == "csv":
        data = export_report_csv(payload)
        return Response(
            content=data,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.csv"'},
        )
    if format == "xlsx":
        data = export_report_xlsx(payload)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.xlsx"'},
        )
    data = export_report_pdf(payload)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename_base}.pdf"'},
    )


@router.get("/audit-trail")
def list_audit_trail(
    client_id: int | None = Query(default=None),
    run_id: int | None = Query(default=None),
    action: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    firm_id = current_user.firm_id
    query = db.query(AuditEvent).filter(AuditEvent.firm_id == firm_id)
    if client_id is not None:
        query = query.filter(AuditEvent.client_id == client_id)
    if run_id is not None:
        query = query.filter(AuditEvent.run_id == run_id)
    if action:
        query = query.filter(AuditEvent.action == action)

    events = query.order_by(AuditEvent.created_at.desc()).limit(limit).all()
    clients = {c.id: c.business_name for c in db.query(Client).filter(Client.firm_id == firm_id).all()}
    return [
        {
            "id": e.id,
            "firm_id": e.firm_id,
            "client_id": e.client_id,
            "client_name": clients.get(e.client_id, "Workspace") if e.client_id else "Workspace",
            "run_id": e.run_id,
            "actor_user_id": e.actor_user_id,
            "actor_name": e.actor_name,
            "actor_email": e.actor_email,
            "actor_role": e.actor_role,
            "action": e.action,
            "entity_type": e.entity_type,
            "entity_id": e.entity_id,
            "before_json": e.before_json,
            "after_json": e.after_json,
            "details": e.details,
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]


@router.get("/settings")
def get_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    cfg = db.query(FirmSettings).filter(FirmSettings.firm_id == current_user.firm_id).first()
    if not cfg:
        firm = db.get(Firm, current_user.firm_id)
        cfg = FirmSettings(firm_id=current_user.firm_id, firm_name=firm.name if firm else current_user.firm_name)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return {
        "firm_id": cfg.firm_id,
        "firm_name": cfg.firm_name,
        "default_currency": cfg.default_currency,
        "date_drift_window_days": cfg.date_drift_window_days,
        "materiality_threshold": format_money(cfg.materiality_threshold, cfg.default_currency),
        "require_partner_approval_above": format_money(cfg.require_partner_approval_above, cfg.default_currency),
        "enforce_segregation_of_duties": cfg.enforce_segregation_of_duties,
        "prevent_self_approval": cfg.prevent_self_approval,
        "prevent_same_user_apply_verify": cfg.prevent_same_user_apply_verify,
        "llm_provider": settings.normalized_provider if settings.is_llm_configured else "deterministic_demo",
        "llm_model": settings.effective_llm_model,
        "llm_configured": settings.is_llm_configured,
        "llm_diagnostics": None if settings.ENVIRONMENT == "production" else llm_diagnostics.snapshot(),
        "auth_mode": settings.AUTH_MODE,
        "database_backend": "managed" if settings.ENVIRONMENT == "production" else ("postgresql" if "postgresql" in settings.DATABASE_URL else "sqlite"),
    }


@router.put("/settings")
def update_settings(
    payload: SettingsUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_SETTINGS)),
):
    firm = db.get(Firm, current_user.firm_id)
    cfg = db.query(FirmSettings).filter(FirmSettings.firm_id == current_user.firm_id).first()
    if not cfg:
        cfg = FirmSettings(firm_id=current_user.firm_id, firm_name=firm.name if firm else current_user.firm_name)
        db.add(cfg)
        db.flush()

    before = {
        "firm_name": cfg.firm_name,
        "date_drift_window_days": cfg.date_drift_window_days,
        "materiality_threshold": format_money(cfg.materiality_threshold, cfg.default_currency),
        "enforce_segregation_of_duties": cfg.enforce_segregation_of_duties,
        "prevent_self_approval": cfg.prevent_self_approval,
        "prevent_same_user_apply_verify": cfg.prevent_same_user_apply_verify,
    }
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(cfg, k, v)
    if payload.firm_name and firm:
        firm.name = cfg.firm_name

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="SETTINGS_UPDATED",
        entity_type="firm_settings",
        entity_id=f"FIRM-{current_user.firm_id}",
        before_json=before,
        after_json={
            "firm_name": cfg.firm_name,
            "date_drift_window_days": cfg.date_drift_window_days,
            "materiality_threshold": format_money(cfg.materiality_threshold, cfg.default_currency),
            "enforce_segregation_of_duties": cfg.enforce_segregation_of_duties,
            "prevent_self_approval": cfg.prevent_self_approval,
            "prevent_same_user_apply_verify": cfg.prevent_same_user_apply_verify,
        },
        details="Updated firm reconciliation tolerances and workspace settings.",
    )
    db.commit()
    return get_settings(db, current_user)
