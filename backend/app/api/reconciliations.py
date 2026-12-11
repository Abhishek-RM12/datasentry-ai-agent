from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.agents.orchestrator import execute_reconciliation_pipeline
from app.audit.service import record_audit_event
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PERM_PREPARE_RECONCILIATION, PERM_VIEW_WORKSPACE
from app.core.security import get_firm_client, get_firm_run, require_permission
from app.file_processing.processor import (
    _read_dataframe,
    detect_column_mappings,
    store_document_bytes,
    validate_and_parse_upload,
)
from app.models.entities import (
    AgentExecutionLog,
    ApprovalDecision,
    Client,
    DiscrepancyException,
    MatchPair,
    ReconciliationRun,
    TransactionRecord,
    UploadedDocument,
    User,
)
from app.reconciliation.currency import format_money, normalize_summary_money, validate_currency_code
from app.schemas.schemas import MappingUpdateRequest, ReconciliationCreate
from app.services.seed_data import ensure_sample_files_exist

router = APIRouter(prefix="/reconciliations", tags=["reconciliations"])


def _serialize_txn(t: TransactionRecord | None, currency: str = "USD") -> dict | None:
    if not t:
        return None
    return {
        "id": t.id,
        "source_type": t.source_type,
        "row_number": t.row_number,
        "source_row_id": t.source_row_id,
        "txn_date": t.txn_date,
        "description": t.description,
        "reference": t.reference,
        "currency": currency,
        "debit": format_money(t.debit, currency),
        "credit": format_money(t.credit, currency),
        "signed_amount": format_money(t.signed_amount, currency),
        "balance": format_money(t.balance, currency) if t.balance is not None else None,
        "match_status": t.match_status,
        "raw_json": t.raw_json,
    }


def _serialize_exception(db: Session, e: DiscrepancyException, currency: str | None = None) -> dict:
    ccy = validate_currency_code(
        currency
        or (e.run.currency if getattr(e, "run", None) and getattr(e.run, "currency", None) else None)
        or (e.proposed_treatment_json or {}).get("currency"),
        default="USD",
    )
    decisions = (
        db.query(ApprovalDecision)
        .filter(ApprovalDecision.exception_id == e.id, ApprovalDecision.firm_id == e.firm_id)
        .order_by(ApprovalDecision.created_at.desc())
        .all()
    )
    return {
        "id": e.id,
        "run_id": e.run_id,
        "client_id": e.client_id,
        "currency": ccy,
        "exception_code": e.exception_code,
        "category": e.category,
        "severity": e.severity,
        "status": e.status,
        "title": e.title,
        "expected_amount": format_money(e.expected_amount, ccy),
        "actual_amount": format_money(e.actual_amount, ccy),
        "difference_amount": format_money(e.difference_amount, ccy),
        "possible_explanation": e.possible_explanation,
        "evidence": e.evidence_json,
        "confidence_label": e.confidence_label,
        "confidence_score": e.confidence_score,
        "recommended_action": e.recommended_action,
        "correction_payload": e.correction_payload_json,
        "accounting_treatment_status": e.accounting_treatment_status,
        "proposed_treatment": e.proposed_treatment_json,
        "explanation_source": e.explanation_source,
        "resolved_by": e.resolved_by,
        "resolved_at": e.resolved_at.isoformat() if e.resolved_at else None,
        "created_at": e.created_at.isoformat(),
        "bank_txn": _serialize_txn(e.bank_txn, ccy),
        "cashbook_txn": _serialize_txn(e.cashbook_txn, ccy),
        "decisions": [
            {
                "id": d.id,
                "decision": d.decision,
                "comment": d.comment,
                "decided_by_user_id": d.decided_by_user_id,
                "decided_by": d.decided_by,
                "decided_by_role": d.decided_by_role,
                "before_status": d.before_status,
                "after_status": d.after_status,
                "created_at": d.created_at.isoformat(),
            }
            for d in decisions
        ],
        "adjustment": (
            {
                "adjustment_code": e.adjustment.adjustment_code,
                "account_head": e.adjustment.account_head,
                "direction": e.adjustment.direction,
                "adjustment_amount": format_money(e.adjustment.adjustment_amount, ccy),
                "original_bank_amount": format_money(e.adjustment.original_bank_amount, ccy),
                "original_cashbook_amount": format_money(e.adjustment.original_cashbook_amount, ccy),
                "approved_by_user_id": e.adjustment.approved_by_user_id,
                "approved_by": e.adjustment.approved_by,
                "applied_by_user_id": e.adjustment.applied_by_user_id,
                "applied_by": e.adjustment.applied_by,
                "applied_at": e.adjustment.applied_at.isoformat(),
                "verified_by_user_id": e.adjustment.verified_by_user_id,
                "verified_by": e.adjustment.verified_by,
                "verified_at": e.adjustment.verified_at.isoformat() if e.adjustment.verified_at else None,
                "notes": e.adjustment.notes,
            }
            if e.adjustment
            else None
        ),
        "journal_entry": (
            {
                "id": e.journal_entry.id,
                "entry_code": e.journal_entry.entry_code,
                "currency": e.journal_entry.currency,
                "accounting_date": e.journal_entry.accounting_date,
                "description": e.journal_entry.description,
                "treatment_type": e.journal_entry.treatment_type,
                "status": e.journal_entry.status,
                "total_debits": format_money(e.journal_entry.total_debits, e.journal_entry.currency),
                "total_credits": format_money(e.journal_entry.total_credits, e.journal_entry.currency),
                "bank_txn_id": e.journal_entry.bank_txn_id,
                "cashbook_txn_id": e.journal_entry.cashbook_txn_id,
                "source_expected_amount": format_money(e.journal_entry.source_expected_amount, e.journal_entry.currency),
                "source_actual_amount": format_money(e.journal_entry.source_actual_amount, e.journal_entry.currency),
                "source_difference_amount": format_money(e.journal_entry.source_difference_amount, e.journal_entry.currency),
                "approved_by_user_id": e.journal_entry.approved_by_user_id,
                "approved_by": e.journal_entry.approved_by,
                "applied_by_user_id": e.journal_entry.applied_by_user_id,
                "applied_by": e.journal_entry.applied_by,
                "verified_by_user_id": e.journal_entry.verified_by_user_id,
                "verified_by": e.journal_entry.verified_by,
                "lines": [
                    {
                        "id": ln.id,
                        "line_number": ln.line_number,
                        "account_head_id": ln.account_head_id,
                        "account_code": ln.account_code,
                        "account_name": ln.account_name,
                        "debit_amount": format_money(ln.debit_amount, e.journal_entry.currency),
                        "credit_amount": format_money(ln.credit_amount, e.journal_entry.currency),
                        "description": ln.description,
                    }
                    for ln in sorted(e.journal_entry.lines, key=lambda x: x.line_number)
                ],
            }
            if e.journal_entry
            else None
        ),
    }


def _serialize_doc(doc: UploadedDocument | None) -> dict | None:
    if not doc:
        return None
    return {
        "id": doc.id,
        "source_type": doc.source_type,
        "original_filename": doc.original_filename,
        "file_ext": doc.file_ext,
        "file_size_bytes": doc.file_size_bytes,
        "file_hash": doc.file_hash,
        "row_count": doc.row_count,
        "detected_columns": doc.detected_columns_json,
        "suggested_mapping": doc.suggested_mapping_json,
        "preview_rows": doc.preview_rows_json,
        "uploaded_at": doc.uploaded_at.isoformat(),
    }


@router.get("")
def list_reconciliations(
    client_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    q = db.query(ReconciliationRun).filter(ReconciliationRun.firm_id == current_user.firm_id)
    if client_id is not None:
        q = q.filter(ReconciliationRun.client_id == client_id)
    runs = q.order_by(ReconciliationRun.created_at.desc()).all()
    clients = {c.id: c for c in db.query(Client).filter(Client.firm_id == current_user.firm_id).all()}
    return [
        {
            "id": r.id,
            "run_code": r.run_code,
            "client_id": r.client_id,
            "client_name": clients[r.client_id].business_name if r.client_id in clients else "Unknown",
            "client_code": clients[r.client_id].client_code if r.client_id in clients else "",
            "reconciliation_type": r.reconciliation_type,
            "period_label": r.period_label,
            "currency": r.currency or (clients[r.client_id].currency if r.client_id in clients else "USD"),
            "status": r.status,
            "processing_stage": r.processing_stage,
            "summary": normalize_summary_money(
                r.summary_json,
                r.currency or (clients[r.client_id].currency if r.client_id in clients else "USD"),
            ),
            "is_demo_data": r.is_demo_data,
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat(),
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in runs
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_reconciliation(
    payload: ReconciliationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    client = get_firm_client(db, payload.client_id, current_user.firm_id)

    if payload.reconciliation_type != "bank_vs_cashbook":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only Bank Statement vs Cashbook Reconciliation is supported in v1.",
        )

    if payload.currency and payload.currency != client.currency:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Run currency '{payload.currency}' is incompatible with client currency '{client.currency}'. "
                "Currency conversion is not performed without an explicit FX rate and policy."
            ),
        )
    run_currency = validate_currency_code(payload.currency or client.currency, default=client.currency)

    seq = (db.query(ReconciliationRun).filter(ReconciliationRun.firm_id == current_user.firm_id).count() or 0) + 1101
    run_code = f"REC-2026-{seq}"
    while (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.firm_id == current_user.firm_id, ReconciliationRun.run_code == run_code)
        .first()
    ):
        seq += 1
        run_code = f"REC-2026-{seq}"

    run = ReconciliationRun(
        firm_id=current_user.firm_id,
        run_code=run_code,
        client_id=client.id,
        reconciliation_type=payload.reconciliation_type,
        period_label=payload.period_label.strip(),
        currency=run_currency,
        status="Draft",
        processing_stage="Created",
        is_demo_data=False,
        created_by_user_id=current_user.id,
        created_by=current_user.full_name,
    )
    db.add(run)
    db.flush()

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="RECONCILIATION_CREATED",
        entity_type="reconciliation_run",
        entity_id=run.run_code,
        client_id=client.id,
        run_id=run.id,
        details=f"Started new Bank vs Cashbook reconciliation for {client.business_name} ({run.period_label}).",
    )
    db.commit()
    db.refresh(run)
    return {
        "id": run.id,
        "run_code": run.run_code,
        "client_id": run.client_id,
        "period_label": run.period_label,
        "currency": run.currency,
        "reconciliation_type": run.reconciliation_type,
        "status": run.status,
    }


@router.post("/{run_id}/upload")
async def upload_financial_file(
    run_id: int,
    source_type: str = Form(...),
    allow_duplicate: bool = Form(default=False),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)
    client = get_firm_client(db, run.client_id, current_user.firm_id)
    if source_type not in {"bank", "cashbook"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="source_type must be 'bank' or 'cashbook'.")

    meta = await validate_and_parse_upload(upload=file)

    if not allow_duplicate:
        dup_doc = (
            db.query(UploadedDocument)
            .filter(
                UploadedDocument.firm_id == current_user.firm_id,
                UploadedDocument.client_id == client.id,
                UploadedDocument.source_type == source_type,
                UploadedDocument.file_hash == meta["file_hash"],
            )
            .first()
        )
        if dup_doc and dup_doc.id not in {run.bank_doc_id, run.cashbook_doc_id}:
            pass

    doc = UploadedDocument(
        firm_id=current_user.firm_id,
        client_id=client.id,
        source_type=source_type,
        original_filename=meta["original_filename"],
        file_ext=meta["file_ext"],
        file_size_bytes=meta["file_size_bytes"],
        file_hash=meta["file_hash"],
        storage_path="",
        row_count=meta["row_count"],
        detected_columns_json=meta["detected_columns"],
        suggested_mapping_json=meta["suggested_mapping"],
        preview_rows_json=meta["preview_rows"],
        uploaded_by=current_user.full_name,
    )
    db.add(doc)
    db.flush()

    stored_path: Path | None = None
    try:
        stored_path = store_document_bytes(
            firm_id=current_user.firm_id,
            client_id=client.id,
            document_id=doc.id,
            source_type=source_type,
            ext=meta["file_ext"],
            raw_bytes=meta["raw_bytes"],
        )
        doc.storage_path = str(stored_path)

        if source_type == "bank":
            run.bank_doc_id = doc.id
        else:
            run.cashbook_doc_id = doc.id

        mappings = dict(run.column_mappings_json or {})
        mappings[f"{source_type}_mapping"] = meta["suggested_mapping"]["mapping"]
        run.column_mappings_json = mappings

        if run.bank_doc_id and run.cashbook_doc_id:
            run.status = "Mapping Ready"

        record_audit_event(
            db,
            firm_id=current_user.firm_id,
            actor_user_id=current_user.id,
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_role=current_user.role,
            action="FILE_UPLOADED",
            entity_type="uploaded_document",
            entity_id=str(doc.id),
            client_id=client.id,
            run_id=run.id,
            after_json={"filename": doc.original_filename, "source_type": source_type, "row_count": doc.row_count},
            details=f"Uploaded {source_type} file '{doc.original_filename}' ({doc.row_count} rows).",
        )
        db.commit()
    except Exception:
        db.rollback()
        if stored_path is not None and stored_path.exists():
            try:
                stored_path.unlink()
            except OSError:
                pass
        raise
    db.refresh(doc)
    return _serialize_doc(doc)


@router.post("/{run_id}/load-sample")
def load_sample_pack(
    run_id: int,
    pack: str = Query(default="kestrel"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    """Load real CSV and XLSX files from sample_data/ into this run for rapid demonstration."""
    if settings.ENVIRONMENT == "production" or settings.AUTH_MODE != "demo":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sample demo datasets cannot be loaded in production mode.",
        )
    run = get_firm_run(db, run_id, current_user.firm_id)

    files = ensure_sample_files_exist()
    if pack == "meridian":
        bank_path, cb_path = files["meridian_bank"], files["meridian_cb"]
    else:
        bank_path, cb_path = files["kestrel_bank"], files["kestrel_cb"]

    import hashlib
    for stype, fpath in [("bank", bank_path), ("cashbook", cb_path)]:
        raw = Path(fpath).read_bytes()
        ext = Path(fpath).suffix.lower()
        df = _read_dataframe(Path(fpath), ext)
        cols = list(df.columns)
        det = detect_column_mappings(cols)
        doc = UploadedDocument(
            firm_id=run.firm_id,
            client_id=run.client_id,
            source_type=stype,
            original_filename=Path(fpath).name,
            file_ext=ext,
            file_size_bytes=len(raw),
            file_hash=hashlib.sha256(raw).hexdigest(),
            storage_path=str(fpath),
            row_count=int(len(df)),
            detected_columns_json=cols,
            suggested_mapping_json=det,
            preview_rows_json=df.head(6).to_dict(orient="records"),
            uploaded_by=current_user.full_name,
        )
        db.add(doc)
        db.flush()
        if stype == "bank":
            run.bank_doc_id = doc.id
            bank_doc = doc
        else:
            run.cashbook_doc_id = doc.id
            cb_doc = doc

    run.column_mappings_json = {
        "bank_mapping": bank_doc.suggested_mapping_json["mapping"],
        "cashbook_mapping": cb_doc.suggested_mapping_json["mapping"],
    }
    run.status = "Mapping Ready"
    db.commit()
    return {"bank_doc": _serialize_doc(bank_doc), "cashbook_doc": _serialize_doc(cb_doc)}


@router.delete("/{run_id}/files/{source_type}")
def remove_uploaded_file(
    run_id: int,
    source_type: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)
    if source_type == "bank":
        run.bank_doc_id = None
    elif source_type == "cashbook":
        run.cashbook_doc_id = None
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid source_type")
    run.status = "Draft"
    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="FILE_REMOVED",
        entity_type="reconciliation_run",
        entity_id=run.run_code,
        client_id=run.client_id,
        run_id=run.id,
        details=f"Removed {source_type} file prior to processing.",
    )
    db.commit()
    return {"status": "removed", "source_type": source_type}


@router.put("/{run_id}/mappings")
def save_column_mappings(
    run_id: int,
    payload: MappingUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)

    for label, m in [("Bank Statement", payload.bank_mapping), ("Cashbook", payload.cashbook_mapping)]:
        if not m.amount and not (m.debit or m.credit):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{label} mapping must include either Amount or Debit/Credit columns.",
            )

    run.column_mappings_json = {
        "bank_mapping": payload.bank_mapping.model_dump(),
        "cashbook_mapping": payload.cashbook_mapping.model_dump(),
    }
    if run.bank_doc_id and run.cashbook_doc_id:
        run.status = "Mapping Ready"

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="MAPPINGS_CONFIRMED",
        entity_type="reconciliation_run",
        entity_id=run.run_code,
        client_id=run.client_id,
        run_id=run.id,
        after_json=run.column_mappings_json,
        details="Accountant confirmed column mappings for Bank Statement and Cashbook.",
    )
    db.commit()
    return {"status": run.status, "column_mappings": run.column_mappings_json}


@router.post("/{run_id}/run")
def run_reconciliation(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)

    try:
        updated = execute_reconciliation_pipeline(
            db,
            run=run,
            actor_name=current_user.full_name,
            actor_email=current_user.email,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return get_reconciliation_detail(updated.id, db, current_user)


@router.get("/{run_id}")
def get_reconciliation_detail(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    run = get_firm_run(db, run_id, current_user.firm_id)

    client = db.query(Client).filter(Client.id == run.client_id, Client.firm_id == run.firm_id).first()
    txns = (
        db.query(TransactionRecord)
        .filter(TransactionRecord.run_id == run.id, TransactionRecord.firm_id == run.firm_id)
        .order_by(TransactionRecord.source_type, TransactionRecord.row_number)
        .all()
    )
    pairs = db.query(MatchPair).filter(MatchPair.run_id == run.id, MatchPair.firm_id == run.firm_id).all()
    exceptions = (
        db.query(DiscrepancyException)
        .filter(DiscrepancyException.run_id == run.id, DiscrepancyException.firm_id == run.firm_id)
        .order_by(DiscrepancyException.exception_code)
        .all()
    )
    logs = (
        db.query(AgentExecutionLog)
        .filter(AgentExecutionLog.run_id == run.id, AgentExecutionLog.firm_id == run.firm_id)
        .order_by(AgentExecutionLog.id)
        .all()
    )

    run_ccy = validate_currency_code(run.currency or (client.currency if client else "USD"), default="USD")
    return {
        "run": {
            "id": run.id,
            "run_code": run.run_code,
            "client_id": run.client_id,
            "client_name": client.business_name if client else "",
            "client_code": client.client_code if client else "",
            "financial_year": client.financial_year if client else "",
            "currency": run_ccy,
            "reconciliation_type": run.reconciliation_type,
            "period_label": run.period_label,
            "status": run.status,
            "processing_stage": run.processing_stage,
            "stages_log": run.stages_log_json,
            "column_mappings": run.column_mappings_json,
            "summary": normalize_summary_money(run.summary_json, run_ccy),
            "is_demo_data": run.is_demo_data,
            "created_by": run.created_by,
            "created_at": run.created_at.isoformat(),
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        },
        "bank_doc": _serialize_doc(run.bank_doc),
        "cashbook_doc": _serialize_doc(run.cashbook_doc),
        "transactions": [_serialize_txn(t, run_ccy) for t in txns],
        "match_pairs": [
            {
                "id": p.id,
                "bank_txn_id": p.bank_txn_id,
                "cashbook_txn_id": p.cashbook_txn_id,
                "match_type": p.match_type,
                "confidence": p.confidence,
                "amount_diff": format_money(p.amount_diff, run_ccy),
                "date_diff_days": p.date_diff_days,
                "notes": p.notes,
            }
            for p in pairs
        ],
        "exceptions": [_serialize_exception(db, e, run_ccy) for e in exceptions],
        "agent_logs": [
            {
                "id": l.id,
                "tool_name": l.tool_name,
                "stage": l.stage,
                "status": l.status,
                "input_summary": l.input_summary_json,
                "output_summary": l.output_summary_json,
                "duration_ms": l.duration_ms,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ],
    }
