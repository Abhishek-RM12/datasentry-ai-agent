from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
import time
from typing import Any
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.llm_service import investigate_with_llm_or_demo
from app.audit.service import record_audit_event
from app.core.config import settings
from app.file_processing.processor import load_mapped_rows, resolve_document_path_for_access
from app.models.entities import (
    AccountHead,
    AgentExecutionLog,
    ApprovalDecision,
    Client,
    DiscrepancyException,
    FirmSettings,
    JournalEntry,
    JournalLine,
    LedgerAdjustment,
    MatchPair,
    ReconciliationRun,
    TransactionRecord,
    UploadedDocument,
)
from app.reconciliation.accounting import (
    TREATMENT_CONFIRMED,
    TREATMENT_NO_GL,
    TREATMENT_PENDING_INPUT,
    build_discrepancy_accounting_proposal,
    validate_and_resolve_journal_lines,
)
from app.reconciliation.currency import (
    ROUNDING_POLICY,
    currency_quantum,
    format_money,
    normalize_summary_money,
    to_money_decimal,
    validate_currency_code,
)
from app.reconciliation.engine import normalize_records, run_deterministic_reconciliation
from app.reconciliation.state_machine import (
    EXCEPTION_STATUS_APPLIED,
    EXCEPTION_STATUS_APPROVED,
    EXCEPTION_STATUS_OPEN,
    EXCEPTION_STATUS_PENDING_VERIFICATION,
    EXCEPTION_STATUS_REJECTED,
    EXCEPTION_STATUS_RESOLVED,
    EXCEPTION_STATUS_VERIFIED,
    TERMINAL_COMPLETED_STATUSES,
    validate_exception_transition,
)
from app.schemas.schemas import AgentToolOutput

logger = logging.getLogger("datasentry.agent.orchestrator")

CLOSED_EXCEPTION_STATUSES = TERMINAL_COMPLETED_STATUSES


def _to_dec(val: Any, currency: str = "USD") -> Decimal:
    return to_money_decimal(val, currency, allow_blank=True)


def _run_currency(db: Session, run: ReconciliationRun) -> str:
    if getattr(run, "currency", None):
        return validate_currency_code(run.currency, default="USD")
    client_obj = db.query(Client).filter(Client.id == run.client_id, Client.firm_id == run.firm_id).first()
    return validate_currency_code(client_obj.currency if client_obj else "USD", default="USD")


def _default_accounting_date(exception: DiscrepancyException) -> str:
    if exception.bank_txn and exception.bank_txn.txn_date:
        return exception.bank_txn.txn_date
    if exception.cashbook_txn and exception.cashbook_txn.txn_date:
        return exception.cashbook_txn.txn_date
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _recalculate_run_open_state(db: Session, run: ReconciliationRun) -> tuple[list[DiscrepancyException], Decimal]:
    db.flush()
    ccy = _run_currency(db, run)
    quantum = currency_quantum(ccy)
    zero_money = Decimal("0").quantize(quantum, rounding=ROUNDING_POLICY)
    remaining_open = (
        db.query(DiscrepancyException)
        .filter(
            DiscrepancyException.run_id == run.id,
            DiscrepancyException.firm_id == run.firm_id,
            DiscrepancyException.status.notin_(list(TERMINAL_COMPLETED_STATUSES)),
        )
        .all()
    )
    remaining_variance = sum((_to_dec(e.difference_amount, ccy) for e in remaining_open), zero_money).quantize(
        quantum, rounding=ROUNDING_POLICY
    )
    unverified = [
        e for e in remaining_open if e.status in {EXCEPTION_STATUS_APPLIED, EXCEPTION_STATUS_PENDING_VERIFICATION}
    ]
    unapplied_or_open = [
        e
        for e in remaining_open
        if e.status in {EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_REJECTED}
    ]

    summary = normalize_summary_money(run.summary_json or {}, ccy)
    summary["currency"] = ccy
    summary["unresolved_exceptions"] = len(remaining_open)
    summary["unverified_corrections"] = len(unverified)
    summary["unresolved_variance"] = format_money(remaining_variance, ccy)
    run.summary_json = summary

    if len(remaining_open) == 0:
        run.status = "Completed"
        run.completed_at = datetime.now(timezone.utc)
    elif any(e.severity == "Critical" and e.status in {EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_REJECTED} for e in remaining_open):
        run.status = "Flagged"
        run.completed_at = None
    elif len(unapplied_or_open) > 0:
        run.status = "Pending Correction"
        run.completed_at = None
    else:
        run.status = "Pending Verification"
        run.completed_at = None

    return remaining_open, remaining_variance


def _log_tool(
    db: Session,
    *,
    run: ReconciliationRun,
    tool_name: str,
    stage: str,
    status: str,
    input_summary: dict[str, Any],
    output_summary: dict[str, Any],
    start_ts: float,
) -> AgentToolOutput:
    duration_ms = max(1, int((time.perf_counter() - start_ts) * 1000))
    log = AgentExecutionLog(
        firm_id=run.firm_id,
        run_id=run.id,
        client_id=run.client_id,
        tool_name=tool_name,
        stage=stage,
        status=status,
        input_summary_json=input_summary,
        output_summary_json=output_summary,
        duration_ms=duration_ms,
    )
    db.add(log)
    return AgentToolOutput(
        tool_name=tool_name,
        status=status,
        summary=output_summary,
        duration_ms=duration_ms,
    )


def _record_stage(run: ReconciliationRun, stage_name: str, detail: str) -> None:
    run.processing_stage = stage_name
    stages = list(run.stages_log_json or [])
    stages.append({
        "stage": stage_name,
        "detail": detail,
        "status": "completed",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    run.stages_log_json = stages


def execute_reconciliation_pipeline(
    db: Session,
    *,
    run: ReconciliationRun,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
) -> ReconciliationRun:
    """
    Execute the full 7-stage autonomous reconciliation workflow through controlled tools.
    """
    if not run.bank_doc_id or not run.cashbook_doc_id:
        raise ValueError("Both bank statement and cashbook documents must be uploaded before running.")

    bank_doc = (
        db.query(UploadedDocument)
        .filter(
            UploadedDocument.id == run.bank_doc_id,
            UploadedDocument.firm_id == run.firm_id,
            UploadedDocument.client_id == run.client_id,
        )
        .first()
    )
    cb_doc = (
        db.query(UploadedDocument)
        .filter(
            UploadedDocument.id == run.cashbook_doc_id,
            UploadedDocument.firm_id == run.firm_id,
            UploadedDocument.client_id == run.client_id,
        )
        .first()
    )
    if not bank_doc or not cb_doc:
        raise ValueError("Uploaded source documents could not be located.")

    # Clear prior run artifacts if re-run
    db.query(JournalLine).filter(
        JournalLine.firm_id == run.firm_id,
        JournalLine.journal_entry_id.in_(
            db.query(JournalEntry.id).filter(JournalEntry.run_id == run.id, JournalEntry.firm_id == run.firm_id)
        ),
    ).delete(synchronize_session=False)
    db.query(JournalEntry).filter(JournalEntry.run_id == run.id, JournalEntry.firm_id == run.firm_id).delete()
    db.query(LedgerAdjustment).filter(LedgerAdjustment.run_id == run.id, LedgerAdjustment.firm_id == run.firm_id).delete()
    db.query(ApprovalDecision).filter(ApprovalDecision.run_id == run.id, ApprovalDecision.firm_id == run.firm_id).delete()
    db.query(DiscrepancyException).filter(DiscrepancyException.run_id == run.id, DiscrepancyException.firm_id == run.firm_id).delete()
    db.query(MatchPair).filter(MatchPair.run_id == run.id, MatchPair.firm_id == run.firm_id).delete()
    db.query(TransactionRecord).filter(TransactionRecord.run_id == run.id, TransactionRecord.firm_id == run.firm_id).delete()
    db.query(AgentExecutionLog).filter(AgentExecutionLog.run_id == run.id, AgentExecutionLog.firm_id == run.firm_id).delete()
    db.flush()

    client_obj = db.query(Client).filter(Client.id == run.client_id, Client.firm_id == run.firm_id).first()
    client_ccy = validate_currency_code(client_obj.currency if client_obj else "USD", default="USD")
    run_currency = validate_currency_code(run.currency or client_ccy, default=client_ccy)
    if client_obj and run_currency != client_ccy:
        raise ValueError(
            f"Run currency '{run_currency}' does not match client currency '{client_ccy}'. Cross-currency runs require explicit FX conversion."
        )
    run.currency = run_currency

    run.status = "Processing"
    run.stages_log_json = []
    firm_cfg = db.query(FirmSettings).filter(FirmSettings.firm_id == run.firm_id).first()
    drift_window = firm_cfg.date_drift_window_days if firm_cfg else 5

    # Stage 1: Reading uploaded files -> inspect_uploaded_file (strict firm-directory containment check)
    t0 = time.perf_counter()
    allow_sample = settings.ENVIRONMENT != "production" and settings.AUTH_MODE == "demo"
    bank_path = resolve_document_path_for_access(bank_doc, allow_sample_data=allow_sample)
    cb_path = resolve_document_path_for_access(cb_doc, allow_sample_data=allow_sample)
    bank_rows = load_mapped_rows(str(bank_path), bank_doc.file_ext)
    cb_rows = load_mapped_rows(str(cb_path), cb_doc.file_ext)
    _log_tool(
        db,
        run=run,
        tool_name="inspect_uploaded_file",
        stage="Reading uploaded files",
        status="success",
        input_summary={"bank_file": bank_doc.original_filename, "cashbook_file": cb_doc.original_filename},
        output_summary={"bank_rows": len(bank_rows), "cashbook_rows": len(cb_rows)},
        start_ts=t0,
    )
    _record_stage(run, "Reading uploaded files", f"Loaded {len(bank_rows)} bank rows and {len(cb_rows)} cashbook rows.")

    # Stage 2: Validating financial records -> map_financial_columns
    t0 = time.perf_counter()
    mappings = run.column_mappings_json or {}
    bank_map = mappings.get("bank_mapping") or bank_doc.suggested_mapping_json.get("mapping", {})
    cb_map = mappings.get("cashbook_mapping") or cb_doc.suggested_mapping_json.get("mapping", {})
    _log_tool(
        db,
        run=run,
        tool_name="map_financial_columns",
        stage="Validating financial records",
        status="success",
        input_summary={"bank_cols": len(bank_doc.detected_columns_json), "cashbook_cols": len(cb_doc.detected_columns_json)},
        output_summary={"bank_mapping": bank_map, "cashbook_mapping": cb_map},
        start_ts=t0,
    )
    _record_stage(run, "Validating financial records", "Validated required date, narration, and monetary columns.")

    # Stage 3: Normalizing dates and amounts -> normalize_transactions
    t0 = time.perf_counter()
    norm_bank, err_bank = normalize_records(bank_rows, bank_map, "bank", currency=run_currency)
    norm_cb, err_cb = normalize_records(cb_rows, cb_map, "cashbook", currency=run_currency)
    all_errors = err_bank + err_cb
    _log_tool(
        db,
        run=run,
        tool_name="normalize_transactions",
        stage="Normalizing dates and amounts",
        status="warning" if all_errors else "success",
        input_summary={"raw_bank": len(bank_rows), "raw_cashbook": len(cb_rows)},
        output_summary={"normalized_bank": len(norm_bank), "normalized_cashbook": len(norm_cb), "errors": len(all_errors)},
        start_ts=t0,
    )
    _record_stage(run, "Normalizing dates and amounts", f"Normalized {len(norm_bank) + len(norm_cb)} records to ISO dates and Decimal amounts.")

    # Stage 4: Matching transactions -> match_transactions
    t0 = time.perf_counter()
    engine_res = run_deterministic_reconciliation(
        norm_bank,
        norm_cb,
        date_drift_window_days=drift_window,
        validation_errors=all_errors,
        currency=run_currency,
    )
    _log_tool(
        db,
        run=run,
        tool_name="match_transactions",
        stage="Matching transactions",
        status="success",
        input_summary={"bank_count": len(norm_bank), "cashbook_count": len(norm_cb), "date_drift_window": drift_window},
        output_summary={
            "exact_matches": engine_res.summary["exact_matches"],
            "date_drift_matches": engine_res.summary["date_drift_matches"],
            "amount_discrepancies": engine_res.summary["amount_discrepancies"],
        },
        start_ts=t0,
    )
    _record_stage(
        run,
        "Matching transactions",
        f"Matched {engine_res.summary['matched_transactions']} transactions ({engine_res.summary['exact_matches']} exact, {engine_res.summary['date_drift_matches']} date-drift).",
    )

    # Persist immutable TransactionRecords using Decimal values directly
    bank_db_rows: list[TransactionRecord] = []
    for t in engine_res.bank_txns:
        rec = TransactionRecord(
            firm_id=run.firm_id,
            run_id=run.id,
            client_id=run.client_id,
            source_type="bank",
            row_number=t.row_number,
            source_row_id=t.source_row_id,
            txn_date=t.txn_date,
            description=t.description,
            reference=t.reference,
            debit=t.debit,
            credit=t.credit,
            signed_amount=t.signed_amount,
            balance=t.balance,
            match_status="unmatched",
            raw_json=t.raw_json,
        )
        db.add(rec)
        bank_db_rows.append(rec)

    cb_db_rows: list[TransactionRecord] = []
    for t in engine_res.cashbook_txns:
        rec = TransactionRecord(
            firm_id=run.firm_id,
            run_id=run.id,
            client_id=run.client_id,
            source_type="cashbook",
            row_number=t.row_number,
            source_row_id=t.source_row_id,
            txn_date=t.txn_date,
            description=t.description,
            reference=t.reference,
            debit=t.debit,
            credit=t.credit,
            signed_amount=t.signed_amount,
            balance=t.balance,
            match_status="unmatched",
            raw_json=t.raw_json,
        )
        db.add(rec)
        cb_db_rows.append(rec)

    db.flush()

    # Update match statuses & persist MatchPairs
    for m in engine_res.matches:
        status_label = "matched" if m.match_type == "exact" else m.match_type
        bank_db_rows[m.bank_idx].match_status = status_label
        cb_db_rows[m.cashbook_idx].match_status = status_label
        db.add(
            MatchPair(
                firm_id=run.firm_id,
                run_id=run.id,
                client_id=run.client_id,
                bank_txn_id=bank_db_rows[m.bank_idx].id,
                cashbook_txn_id=cb_db_rows[m.cashbook_idx].id,
                match_type=m.match_type,
                confidence=m.confidence,
                amount_diff=m.amount_diff,
                date_diff_days=m.date_diff_days,
                notes=m.notes,
            )
        )

    for dup in engine_res.duplicate_items:
        if dup["source_type"] == "bank":
            bank_db_rows[dup["duplicate_idx"]].match_status = "duplicate"
        else:
            cb_db_rows[dup["duplicate_idx"]].match_status = "duplicate"

    for bi in engine_res.bank_charges:
        bank_db_rows[bi].match_status = "bank_charge"

    # Stage 5: Detecting discrepancies -> detect_duplicates & find_unmatched_records
    t0 = time.perf_counter()
    _log_tool(
        db,
        run=run,
        tool_name="detect_duplicates",
        stage="Detecting discrepancies",
        status="warning" if engine_res.duplicate_items else "success",
        input_summary={"scanned_records": len(norm_bank) + len(norm_cb)},
        output_summary={"duplicate_count": len(engine_res.duplicate_items)},
        start_ts=t0,
    )
    t1 = time.perf_counter()
    _log_tool(
        db,
        run=run,
        tool_name="find_unmatched_records",
        stage="Detecting discrepancies",
        status="warning" if engine_res.discrepancies else "success",
        input_summary={"matches": len(engine_res.matches)},
        output_summary={
            "unmatched_bank": len(engine_res.unmatched_bank),
            "unmatched_cashbook": len(engine_res.unmatched_cashbook),
            "bank_charges": len(engine_res.bank_charges),
            "total_discrepancies": len(engine_res.discrepancies),
        },
        start_ts=t1,
    )
    _record_stage(
        run,
        "Detecting discrepancies",
        f"Identified {len(engine_res.discrepancies)} discrepancies across duplicates, bank charges, mismatches, and missing entries.",
    )

    # Stage 6: Investigating exceptions -> investigate_discrepancy, suggest_correction, request_approval
    t0 = time.perf_counter()
    explanation_sources: set[str] = set()
    fallback_events: list[dict[str, Any]] = []
    trace_ids: list[str] = []
    for disc in engine_res.discrepancies:
        b_rec = bank_db_rows[disc["bank_idx"]] if disc.get("bank_idx") is not None else None
        c_rec = cb_db_rows[disc["cashbook_idx"]] if disc.get("cashbook_idx") is not None else None

        expected_dec = _to_dec(disc["expected_amount"], run_currency)
        actual_dec = _to_dec(disc["actual_amount"], run_currency)
        diff_dec = _to_dec(disc["difference_amount"], run_currency)

        ctx = {
            "category": disc["category"],
            "currency": run_currency,
            "expected_amount": expected_dec,
            "actual_amount": actual_dec,
            "difference_amount": diff_dec,
            "date_diff_days": disc.get("date_diff_days", 0),
            "bank_row_id": b_rec.source_row_id if b_rec else None,
            "bank_date": b_rec.txn_date if b_rec else None,
            "bank_description": b_rec.description if b_rec else None,
            "bank_reference": b_rec.reference if b_rec else None,
            "cashbook_row_id": c_rec.source_row_id if c_rec else None,
            "cashbook_date": c_rec.txn_date if c_rec else None,
            "cashbook_description": c_rec.description if c_rec else None,
            "cashbook_reference": c_rec.reference if c_rec else None,
            "duplicate_source": disc.get("duplicate_source"),
            "reason": disc.get("reason"),
        }
        cid = f"{run.run_code}-{disc['exception_code']}-{uuid.uuid4().hex[:6]}"
        trace_ids.append(cid)
        logger.info("[trace=%s] agent_invoking_investigation_service exception=%s", cid, disc["exception_code"])
        inv = investigate_with_llm_or_demo(ctx, correlation_id=cid)
        explanation_sources.add(inv["explanation_source"])
        if inv.get("fallback_error_category"):
            fallback_events.append({
                "exception_code": disc["exception_code"],
                "trace_id": cid,
                "error_category": inv["fallback_error_category"],
            })

        initial_status = EXCEPTION_STATUS_OPEN
        proposal = build_discrepancy_accounting_proposal(
            category=disc["category"],
            bank_txn=b_rec,
            cashbook_txn=c_rec,
            difference_amount=diff_dec,
            currency=run_currency,
        )

        exc = DiscrepancyException(
            firm_id=run.firm_id,
            run_id=run.id,
            client_id=run.client_id,
            exception_code=disc["exception_code"],
            category=disc["category"],
            severity=disc["severity"],
            status=initial_status,
            title=disc["title"],
            bank_txn_id=b_rec.id if b_rec else None,
            cashbook_txn_id=c_rec.id if c_rec else None,
            expected_amount=expected_dec,
            actual_amount=actual_dec,
            difference_amount=diff_dec,
            possible_explanation=inv["possible_explanation"],
            evidence_json=inv["evidence"],
            confidence_label=inv["confidence_label"],
            confidence_score=inv["confidence_score"],
            recommended_action=inv["recommended_action"],
            correction_payload_json={
                "action_type": disc["category"],
                "currency": run_currency,
                "suggested_adjustment_amount": format_money(diff_dec, run_currency),
                "requires_human_approval": True,
                "trace_id": cid,
            },
            accounting_treatment_status=TREATMENT_PENDING_INPUT,
            proposed_treatment_json=proposal,
            explanation_source=inv["explanation_source"],
        )
        db.add(exc)

    _log_tool(
        db,
        run=run,
        tool_name="investigate_discrepancy",
        stage="Investigating exceptions",
        status="warning" if fallback_events else "success",
        input_summary={"exception_count": len(engine_res.discrepancies), "trace_sample": trace_ids[:3]},
        output_summary={
            "investigated": len(engine_res.discrepancies),
            "sources": sorted(explanation_sources),
            "fallback_count": len(fallback_events),
            "fallback_categories": sorted({f["error_category"] for f in fallback_events}),
        },
        start_ts=t0,
    )
    t_sug = time.perf_counter()
    _log_tool(
        db,
        run=run,
        tool_name="suggest_correction",
        stage="Investigating exceptions",
        status="success",
        input_summary={"exception_count": len(engine_res.discrepancies)},
        output_summary={"suggestions_generated": len(engine_res.discrepancies)},
        start_ts=t_sug,
    )
    t_req = time.perf_counter()
    awaiting_count = sum(
        1 for d in engine_res.discrepancies if d["category"] in {"amount_mismatch", "bank_charge", "duplicate"}
    )
    _log_tool(
        db,
        run=run,
        tool_name="request_approval",
        stage="Investigating exceptions",
        status="warning" if engine_res.discrepancies else "success",
        input_summary={"exceptions_flagged": len(engine_res.discrepancies)},
        output_summary={"queued_for_human_approval": awaiting_count, "total_requiring_signoff": len(engine_res.discrepancies)},
        start_ts=t_req,
    )
    _record_stage(
        run,
        "Investigating exceptions",
        f"Prepared evidence-backed hypotheses for {len(engine_res.discrepancies)} exceptions ({', '.join(sorted(explanation_sources)) or 'none'}).",
    )

    # Stage 7: Preparing reconciliation results
    unresolved_count = len(engine_res.discrepancies)
    run.summary_json = engine_res.summary
    if unresolved_count == 0:
        run.status = "Completed"
        run.completed_at = datetime.now(timezone.utc)
    elif any(d["severity"] == "Critical" for d in engine_res.discrepancies):
        run.status = "Flagged"
    else:
        run.status = "Pending Correction"

    _record_stage(
        run,
        "Preparing reconciliation results",
        f"Reconciliation status: {run.status}. Match rate: {engine_res.summary['match_rate_pct']}%.",
    )

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action="RECONCILIATION_EXECUTED",
        entity_type="reconciliation_run",
        entity_id=run.run_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={"status": "Mapping Ready"},
        after_json={"status": run.status, "summary": engine_res.summary},
        details=f"Processed {len(norm_bank)} bank and {len(norm_cb)} cashbook records; {unresolved_count} exceptions queued.",
    )

    db.commit()
    db.refresh(run)
    return run


def confirm_exception_accounting_treatment(
    db: Session,
    *,
    exception: DiscrepancyException,
    run: ReconciliationRun,
    treatment_mode: str,
    description: str,
    accounting_date: str | None = None,
    assumptions_acknowledged: bool = False,
    lines: list[dict[str, Any]] | None = None,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
    commit: bool = True,
) -> DiscrepancyException:
    """
    Require an authorized accountant to explicitly confirm account heads and debit/credit
    treatment before an exception correction can be approved or applied as a JournalEntry.
    """
    if exception.firm_id != run.firm_id or exception.run_id != run.id:
        raise ValueError("Tenant ownership mismatch between exception and reconciliation run.")
    if exception.status != EXCEPTION_STATUS_OPEN:
        raise ValueError(
            f"Accounting treatment can only be confirmed while exception {exception.exception_code} is 'Open'."
        )

    before_treatment_status = exception.accounting_treatment_status
    proposal = dict(exception.proposed_treatment_json or {})
    desc_clean = description.strip()
    if len(desc_clean) < 3:
        raise ValueError("Accounting treatment description must be at least 3 characters.")

    run_ccy = _run_currency(db, run)
    now_iso = datetime.now(timezone.utc).isoformat()
    if treatment_mode == "no_gl_posting":
        zero_str = format_money("0", run_ccy)
        confirmed_spec = {
            "treatment_mode": "no_gl_posting",
            "currency": run_ccy,
            "accounting_date": accounting_date or _default_accounting_date(exception),
            "description": desc_clean,
            "lines": [],
            "total_debits": zero_str,
            "total_credits": zero_str,
            "confirmed_by_user_id": actor_user_id,
            "confirmed_by": actor_name,
            "confirmed_at": now_iso,
        }
        new_t_status = TREATMENT_NO_GL
    elif treatment_mode == "journal_entry":
        if not assumptions_acknowledged:
            raise ValueError(
                "Accountant must explicitly acknowledge assumptions (assumptions_acknowledged=True) before confirming a GL journal entry."
            )
        resolved_lines, total_dec = validate_and_resolve_journal_lines(
            db,
            firm_id=run.firm_id,
            exception=exception,
            raw_lines=lines or [],
            currency=run_ccy,
        )
        total_str = format_money(total_dec, run_ccy)
        confirmed_spec = {
            "treatment_mode": "journal_entry",
            "currency": run_ccy,
            "accounting_date": accounting_date or _default_accounting_date(exception),
            "description": desc_clean,
            "lines": resolved_lines,
            "total_debits": total_str,
            "total_credits": total_str,
            "confirmed_by_user_id": actor_user_id,
            "confirmed_by": actor_name,
            "confirmed_at": now_iso,
        }
        new_t_status = TREATMENT_CONFIRMED
    else:
        raise ValueError(f"Unsupported treatment_mode: {treatment_mode}")

    proposal["accounting_treatment_status"] = new_t_status
    proposal["requires_accountant_confirmation"] = False
    proposal["confirmed_spec"] = confirmed_spec
    exception.proposed_treatment_json = proposal
    exception.accounting_treatment_status = new_t_status

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action="ACCOUNTING_TREATMENT_CONFIRMED",
        entity_type="discrepancy_exception",
        entity_id=exception.exception_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={"accounting_treatment_status": before_treatment_status},
        after_json={
            "accounting_treatment_status": new_t_status,
            "treatment_mode": treatment_mode,
            "currency": run_ccy,
            "total_debits": confirmed_spec["total_debits"],
            "lines_count": len(confirmed_spec["lines"]),
        },
        details=f"{actor_name} confirmed accounting treatment ({new_t_status}) for {exception.exception_code}.",
    )
    if commit:
        db.commit()
        db.refresh(exception)
    else:
        db.flush()
    return exception


def apply_exception_decision(
    db: Session,
    *,
    exception: DiscrepancyException,
    run: ReconciliationRun,
    decision: str,
    comment: str,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
    accounting_treatment: dict[str, Any] | None = None,
) -> DiscrepancyException:
    """
    Record human review decision (approve suggestion, reject suggestion, or mark manually resolved).
    Approving requires confirmed accounting treatment (no invented GL postings).
    """
    t0 = time.perf_counter()
    if exception.firm_id != run.firm_id or exception.run_id != run.id:
        raise ValueError("Tenant ownership mismatch between exception and reconciliation run.")

    firm_cfg = db.query(FirmSettings).filter(FirmSettings.firm_id == run.firm_id).first()
    if (
        decision == "approved"
        and firm_cfg
        and firm_cfg.enforce_segregation_of_duties
        and firm_cfg.prevent_self_approval
    ):
        is_same_preparer = (
            (actor_user_id is not None and run.created_by_user_id is not None and actor_user_id == run.created_by_user_id)
            or (run.created_by_user_id is None and actor_name == run.created_by)
        )
        if is_same_preparer:
            raise PermissionError(
                "Segregation of Duties violation: the preparer who created this reconciliation run cannot approve its corrections."
            )

    run_ccy = _run_currency(db, run)
    before_status = exception.status
    diff_dec = _to_dec(exception.difference_amount, run_ccy)

    decision_map = {
        "approved": EXCEPTION_STATUS_APPROVED,
        "rejected": EXCEPTION_STATUS_REJECTED,
        "manual_resolved": EXCEPTION_STATUS_RESOLVED,
    }
    if decision not in decision_map:
        raise ValueError(f"Unsupported decision: {decision}")

    after_status = decision_map[decision]
    validate_exception_transition(
        before_status,
        after_status,
        context=f"Exception {exception.exception_code} decision '{decision}'",
    )

    if decision == "approved":
        if accounting_treatment is not None:
            confirm_exception_accounting_treatment(
                db,
                exception=exception,
                run=run,
                treatment_mode=accounting_treatment["treatment_mode"],
                description=accounting_treatment["description"],
                accounting_date=accounting_treatment.get("accounting_date"),
                assumptions_acknowledged=bool(accounting_treatment.get("assumptions_acknowledged", False)),
                lines=accounting_treatment.get("lines") or [],
                actor_name=actor_name,
                actor_email=actor_email,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                commit=False,
            )
        if exception.accounting_treatment_status == TREATMENT_PENDING_INPUT:
            raise ValueError(
                "Pending Accountant Input: authorized accountant must confirm account heads and balanced debit/credit treatment before approving."
            )

    # Atomic conditional state update on Open -> Approved|Rejected|Resolved
    updated_rows = (
        db.query(DiscrepancyException)
        .filter(
            DiscrepancyException.id == exception.id,
            DiscrepancyException.firm_id == run.firm_id,
            DiscrepancyException.status == EXCEPTION_STATUS_OPEN,
        )
        .update(
            {
                "status": after_status,
                **({"resolved_by": actor_name, "resolved_at": datetime.now(timezone.utc)} if after_status == EXCEPTION_STATUS_RESOLVED else {}),
            },
            synchronize_session=False,
        )
    )
    if updated_rows != 1:
        db.rollback()
        raise ValueError(f"Exception {exception.exception_code} is no longer in 'Open' state.")
    db.refresh(exception)

    dec_record = ApprovalDecision(
        firm_id=run.firm_id,
        exception_id=exception.id,
        run_id=run.id,
        client_id=run.client_id,
        decision=decision,
        comment=comment.strip(),
        decided_by_user_id=actor_user_id,
        decided_by=actor_name,
        decided_by_role=actor_role,
        before_status=before_status,
        after_status=after_status,
        adjustment_applied_json={
            "category": exception.category,
            "difference_amount": str(diff_dec),
            "correction_applied": False,
            "pending_application": decision == "approved",
            "recommended_action": exception.recommended_action if decision == "approved" else "None applied",
        },
    )
    db.add(dec_record)

    remaining_open, remaining_variance = _recalculate_run_open_state(db, run)

    _log_tool(
        db,
        run=run,
        tool_name="request_approval" if decision == "approved" else "apply_approved_correction",
        stage="Human Review Decision",
        status="success",
        input_summary={"exception_code": exception.exception_code, "decision": decision},
        output_summary={
            "before_status": before_status,
            "after_status": after_status,
            "correction_applied": False,
            "remaining_open": len(remaining_open),
            "remaining_variance": str(remaining_variance),
        },
        start_ts=t0,
    )

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action=f"EXCEPTION_{decision.upper()}",
        entity_type="discrepancy_exception",
        entity_id=exception.exception_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={"status": before_status, "difference_amount": str(diff_dec), "currency": run_ccy},
        after_json={
            "status": after_status,
            "currency": run_ccy,
            "correction_applied": False,
            "run_status": run.status,
            "comment": comment.strip(),
        },
        details=(
            f"{actor_name} marked {exception.exception_code} as {after_status}"
            + (" (awaiting correction application)." if decision == "approved" else ".")
            + (f" {comment.strip()}" if comment.strip() else "")
        ),
    )

    db.commit()
    db.refresh(exception)
    return exception


def revoke_exception_approval(
    db: Session,
    *,
    exception: DiscrepancyException,
    run: ReconciliationRun,
    comment: str,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
) -> DiscrepancyException:
    """Authorized revocation transitioning Approved -> Open with immutable audit logging."""
    if exception.firm_id != run.firm_id or exception.run_id != run.id:
        raise ValueError("Tenant ownership mismatch between exception and reconciliation run.")
    if not comment or not comment.strip():
        raise ValueError("Revocation requires a non-empty audit reason.")

    before_status = exception.status
    validate_exception_transition(
        before_status,
        EXCEPTION_STATUS_OPEN,
        context=f"Revoke approval on {exception.exception_code}",
    )

    updated_rows = (
        db.query(DiscrepancyException)
        .filter(
            DiscrepancyException.id == exception.id,
            DiscrepancyException.firm_id == run.firm_id,
            DiscrepancyException.status == EXCEPTION_STATUS_APPROVED,
        )
        .update({"status": EXCEPTION_STATUS_OPEN}, synchronize_session=False)
    )
    if updated_rows != 1:
        db.rollback()
        raise ValueError(f"Exception {exception.exception_code} is no longer in 'Approved' state.")
    db.refresh(exception)

    dec_record = ApprovalDecision(
        firm_id=run.firm_id,
        exception_id=exception.id,
        run_id=run.id,
        client_id=run.client_id,
        decision="revoked",
        comment=comment.strip(),
        decided_by_user_id=actor_user_id,
        decided_by=actor_name,
        decided_by_role=actor_role,
        before_status=before_status,
        after_status=EXCEPTION_STATUS_OPEN,
        adjustment_applied_json={"revoked": True},
    )
    db.add(dec_record)
    _recalculate_run_open_state(db, run)

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action="APPROVAL_REVOKED",
        entity_type="discrepancy_exception",
        entity_id=exception.exception_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={"status": before_status},
        after_json={"status": EXCEPTION_STATUS_OPEN, "run_status": run.status, "comment": comment.strip()},
        details=f"{actor_name} revoked approval on {exception.exception_code} (Approved -> Open): {comment.strip()}",
    )
    db.commit()
    db.refresh(exception)
    return exception


def apply_approved_correction(
    db: Session,
    *,
    exception: DiscrepancyException,
    run: ReconciliationRun,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
    notes: str = "",
) -> DiscrepancyException:
    """
    Atomically create a single LedgerAdjustment ONLY from 'Approved', transitioning through
    'Applied' into 'Pending Verification'. Uses row locking on PostgreSQL and atomic conditional
    UPDATE + unique exception_id DB constraint across both SQLite and PostgreSQL.
    Original TransactionRecord rows remain strictly untouched.
    """
    t0 = time.perf_counter()
    if exception.firm_id != run.firm_id or exception.run_id != run.id:
        raise ValueError("Tenant ownership mismatch between exception and reconciliation run.")

    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect_name != "sqlite":
        locked = (
            db.query(DiscrepancyException)
            .filter(DiscrepancyException.id == exception.id, DiscrepancyException.firm_id == run.firm_id)
            .with_for_update()
            .first()
        )
        if not locked:
            raise ValueError("Exception not found.")
        exception = locked

    validate_exception_transition(
        exception.status,
        EXCEPTION_STATUS_APPLIED,
        context=f"Apply correction on {exception.exception_code}",
    )
    if exception.adjustment is not None or exception.journal_entry is not None:
        raise ValueError(f"Adjustment or journal entry already exists for exception {exception.exception_code}.")
    if exception.accounting_treatment_status == TREATMENT_PENDING_INPUT:
        raise ValueError(
            "Pending Accountant Input: cannot apply correction without accountant-confirmed treatment."
        )

    confirmed_spec = (exception.proposed_treatment_json or {}).get("confirmed_spec") or {}
    t_mode = confirmed_spec.get("treatment_mode")
    run_ccy = _run_currency(db, run)
    if exception.accounting_treatment_status == TREATMENT_CONFIRMED:
        if t_mode != "journal_entry":
            raise ValueError("Confirmed accounting treatment specification is incomplete.")
        validated_lines, total_dec = validate_and_resolve_journal_lines(
            db,
            firm_id=run.firm_id,
            exception=exception,
            raw_lines=confirmed_spec.get("lines") or [],
            currency=run_ccy,
        )
        account_head_summary = "; ".join(
            f"{ln['account_code']} {ln['account_name']}" for ln in validated_lines
        )[:160]
        direction_summary = "balanced_journal"
        adj_amount = total_dec
    elif exception.accounting_treatment_status == TREATMENT_NO_GL:
        validated_lines = []
        total_dec = _to_dec("0", run_ccy)
        account_head_summary = "Timing / Reconciling Item (No GL Posting)"
        direction_summary = "timing_note"
        adj_amount = _to_dec("0", run_ccy)
    else:
        raise ValueError(f"Unsupported accounting treatment status: {exception.accounting_treatment_status}")

    before_status = exception.status
    before_variance = _to_dec((run.summary_json or {}).get("unresolved_variance", 0), run_ccy)
    orig_bank_amt = _to_dec(abs(exception.bank_txn.signed_amount), run_ccy) if exception.bank_txn else _to_dec("0", run_ccy)
    orig_cb_amt = _to_dec(abs(exception.cashbook_txn.signed_amount), run_ccy) if exception.cashbook_txn else _to_dec("0", run_ccy)

    approved_dec = (
        db.query(ApprovalDecision)
        .filter(
            ApprovalDecision.exception_id == exception.id,
            ApprovalDecision.firm_id == run.firm_id,
            ApprovalDecision.decision == "approved",
        )
        .order_by(ApprovalDecision.created_at.desc())
        .first()
    )
    approved_by = approved_dec.decided_by if approved_dec else actor_name
    approved_by_user_id = approved_dec.decided_by_user_id if approved_dec else None

    # Atomic conditional state claim prevents concurrent double application across SQLite & PostgreSQL
    now_ts = datetime.now(timezone.utc)
    updated_rows = (
        db.query(DiscrepancyException)
        .filter(
            DiscrepancyException.id == exception.id,
            DiscrepancyException.firm_id == run.firm_id,
            DiscrepancyException.status == EXCEPTION_STATUS_APPROVED,
        )
        .update(
            {
                "status": EXCEPTION_STATUS_PENDING_VERIFICATION,
                "resolved_by": actor_name,
                "resolved_at": now_ts,
            },
            synchronize_session=False,
        )
    )
    if updated_rows != 1:
        db.rollback()
        raise ValueError(
            f"Exception {exception.exception_code} was modified concurrently or is no longer in 'Approved' status."
        )

    seq = (db.query(LedgerAdjustment).filter(LedgerAdjustment.firm_id == run.firm_id).count() or 0) + 1
    adj_code = f"ADJ-{seq:04d}"
    while (
        db.query(LedgerAdjustment)
        .filter(LedgerAdjustment.firm_id == run.firm_id, LedgerAdjustment.adjustment_code == adj_code)
        .first()
    ):
        seq += 1
        adj_code = f"ADJ-{seq:04d}"

    adjustment = LedgerAdjustment(
        firm_id=run.firm_id,
        adjustment_code=adj_code,
        exception_id=exception.id,
        run_id=run.id,
        client_id=run.client_id,
        category=exception.category,
        account_head=account_head_summary,
        direction=direction_summary,
        adjustment_amount=adj_amount,
        original_bank_amount=orig_bank_amt,
        original_cashbook_amount=orig_cb_amt,
        approved_by_user_id=approved_by_user_id,
        approved_by=approved_by,
        applied_by_user_id=actor_user_id,
        applied_by=actor_name,
        applied_at=now_ts,
        notes=notes.strip() or confirmed_spec.get("description") or exception.recommended_action,
    )
    db.add(adjustment)
    try:
        db.flush()
    except IntegrityError as int_err:
        db.rollback()
        raise ValueError(f"Adjustment already exists for exception {exception.exception_code}.") from int_err

    je_code: str | None = None
    if validated_lines:
        je_seq = (db.query(JournalEntry).filter(JournalEntry.firm_id == run.firm_id).count() or 0) + 1
        je_code = f"JE-{je_seq:04d}"
        while (
            db.query(JournalEntry)
            .filter(JournalEntry.firm_id == run.firm_id, JournalEntry.entry_code == je_code)
            .first()
        ):
            je_seq += 1
            je_code = f"JE-{je_seq:04d}"

        client_obj = db.query(Client).filter(Client.id == run.client_id, Client.firm_id == run.firm_id).first()
        je = JournalEntry(
            firm_id=run.firm_id,
            client_id=run.client_id,
            run_id=run.id,
            exception_id=exception.id,
            adjustment_id=adjustment.id,
            entry_code=je_code,
            currency=run_ccy,
            accounting_date=str(confirmed_spec.get("accounting_date") or _default_accounting_date(exception)),
            description=str(confirmed_spec.get("description") or adjustment.notes),
            treatment_type=exception.category,
            status="Posted",
            total_debits=total_dec,
            total_credits=total_dec,
            bank_txn_id=exception.bank_txn_id,
            cashbook_txn_id=exception.cashbook_txn_id,
            source_expected_amount=_to_dec(exception.expected_amount, run_ccy),
            source_actual_amount=_to_dec(exception.actual_amount, run_ccy),
            source_difference_amount=_to_dec(exception.difference_amount, run_ccy),
            approval_decision_id=approved_dec.id if approved_dec else None,
            created_by_user_id=run.created_by_user_id,
            approved_by_user_id=approved_by_user_id,
            applied_by_user_id=actor_user_id,
            approved_by=approved_by,
            applied_by=actor_name,
            approved_at=approved_dec.created_at if approved_dec else now_ts,
            applied_at=now_ts,
            audit_ref=f"{run.run_code}/{exception.exception_code}/{adj_code}",
        )
        db.add(je)
        try:
            db.flush()
        except IntegrityError as int_err:
            db.rollback()
            raise ValueError(f"Journal entry already exists for exception {exception.exception_code}.") from int_err

        for ln in validated_lines:
            db.add(
                JournalLine(
                    firm_id=run.firm_id,
                    journal_entry_id=je.id,
                    line_number=ln["line_number"],
                    account_head_id=ln["account_head_id"],
                    account_code=ln["account_code"],
                    account_name=ln["account_name"],
                    debit_amount=Decimal(ln["debit_amount"]),
                    credit_amount=Decimal(ln["credit_amount"]),
                    description=ln["description"],
                )
            )
        db.flush()

    db.refresh(exception)
    remaining_open, remaining_variance = _recalculate_run_open_state(db, run)

    _log_tool(
        db,
        run=run,
        tool_name="apply_approved_correction",
        stage="Correction Application",
        status="success",
        input_summary={"exception_code": exception.exception_code, "approved_by": approved_by},
        output_summary={
            "adjustment_code": adj_code,
            "journal_entry_code": je_code,
            "account_head": account_head_summary,
            "direction": direction_summary,
            "adjustment_amount": str(adj_amount),
            "after_status": EXCEPTION_STATUS_PENDING_VERIFICATION,
            "remaining_open": len(remaining_open),
            "after_variance": str(remaining_variance),
        },
        start_ts=t0,
    )

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action="CORRECTION_APPLIED",
        entity_type="ledger_adjustment",
        entity_id=adj_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={
            "exception_code": exception.exception_code,
            "status": before_status,
            "currency": run_ccy,
            "unresolved_variance": str(before_variance),
            "original_bank_amount": str(orig_bank_amt),
            "original_cashbook_amount": str(orig_cb_amt),
        },
        after_json={
            "applied_milestone": EXCEPTION_STATUS_APPLIED,
            "status": EXCEPTION_STATUS_PENDING_VERIFICATION,
            "currency": run_ccy,
            "adjustment_code": adj_code,
            "journal_entry_code": je_code,
            "account_head": account_head_summary,
            "direction": direction_summary,
            "adjustment_amount": str(adj_amount),
            "unresolved_variance": str(remaining_variance),
            "run_status": run.status,
        },
        details=(
            f"Applied approved adjustment {adj_code}"
            + (f" / {je_code}" if je_code else " (No GL Posting)")
            + f" ({format_money(adj_amount, run_ccy)} {run_ccy} -> {account_head_summary}) for {exception.exception_code}; moved to Pending Verification while preserving original transaction rows."
        ),
    )

    db.commit()
    db.refresh(exception)
    return exception


def verify_applied_correction(
    db: Session,
    *,
    exception: DiscrepancyException,
    run: ReconciliationRun,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
    notes: str = "",
) -> DiscrepancyException:
    """Verify an Applied / Pending Verification correction once, enforcing Segregation of Duties."""
    if exception.firm_id != run.firm_id or exception.run_id != run.id:
        raise ValueError("Tenant ownership mismatch between exception and reconciliation run.")

    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect_name != "sqlite":
        locked = (
            db.query(DiscrepancyException)
            .filter(DiscrepancyException.id == exception.id, DiscrepancyException.firm_id == run.firm_id)
            .with_for_update()
            .first()
        )
        if locked:
            exception = locked

    validate_exception_transition(
        exception.status,
        EXCEPTION_STATUS_VERIFIED,
        context=f"Verify correction on {exception.exception_code}",
    )
    if exception.adjustment is None:
        raise ValueError(
            f"Exception {exception.exception_code} must have a posted adjustment before verification."
        )
    if exception.accounting_treatment_status == TREATMENT_CONFIRMED:
        if exception.journal_entry is None:
            raise ValueError(
                f"Exception {exception.exception_code} requires its balanced JournalEntry before verification."
            )
        je_dr = _to_dec(exception.journal_entry.total_debits)
        je_cr = _to_dec(exception.journal_entry.total_credits)
        if je_dr != je_cr or je_dr <= Decimal("0.00"):
            raise ValueError(
                f"Exception {exception.exception_code} journal entry failed debit/credit balance check."
            )
    elif (
        exception.accounting_treatment_status == TREATMENT_PENDING_INPUT
        and (exception.proposed_treatment_json or {}).get("requires_accountant_confirmation")
    ):
        raise ValueError(
            f"Exception {exception.exception_code} is still Pending Accountant Input and cannot be verified."
        )
    if exception.adjustment.verified_at is not None:
        raise ValueError(f"Adjustment {exception.adjustment.adjustment_code} has already been verified.")

    firm_cfg = db.query(FirmSettings).filter(FirmSettings.firm_id == run.firm_id).first()
    if not firm_cfg or (firm_cfg.enforce_segregation_of_duties and firm_cfg.prevent_same_user_apply_verify):
        applied_uid = exception.adjustment.applied_by_user_id
        same_user = (
            (actor_user_id is not None and applied_uid is not None and actor_user_id == applied_uid)
            or (applied_uid is None and actor_name == exception.adjustment.applied_by)
        )
        if same_user:
            raise PermissionError(
                "Segregation of Duties violation: the user who applied a correction cannot verify that same correction."
            )

    before_status = exception.status
    now_ts = datetime.now(timezone.utc)
    updated_rows = (
        db.query(DiscrepancyException)
        .filter(
            DiscrepancyException.id == exception.id,
            DiscrepancyException.firm_id == run.firm_id,
            DiscrepancyException.status.in_([EXCEPTION_STATUS_APPLIED, EXCEPTION_STATUS_PENDING_VERIFICATION]),
        )
        .update({"status": EXCEPTION_STATUS_VERIFIED}, synchronize_session=False)
    )
    if updated_rows != 1:
        db.rollback()
        raise ValueError(f"Exception {exception.exception_code} is no longer awaiting verification.")

    db.refresh(exception)
    exception.adjustment.verified_by_user_id = actor_user_id
    exception.adjustment.verified_by = actor_name
    exception.adjustment.verified_at = now_ts
    if exception.journal_entry is not None:
        exception.journal_entry.verified_by_user_id = actor_user_id
        exception.journal_entry.verified_by = actor_name
        exception.journal_entry.verified_at = now_ts
        exception.journal_entry.status = "Verified"
    db.flush()

    _recalculate_run_open_state(db, run)

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action="CORRECTION_VERIFIED",
        entity_type="ledger_adjustment",
        entity_id=exception.adjustment.adjustment_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={"status": before_status, "exception_code": exception.exception_code},
        after_json={
            "status": EXCEPTION_STATUS_VERIFIED,
            "run_status": run.status,
            "verified_by": actor_name,
            "notes": notes.strip(),
        },
        details=f"{actor_name} verified applied correction {exception.adjustment.adjustment_code} for {exception.exception_code}.",
    )

    db.commit()
    db.refresh(exception)
    return exception


def reinvestigate_single_exception(
    db: Session,
    *,
    exception: DiscrepancyException,
    run: ReconciliationRun,
    actor_name: str,
    actor_email: str,
    actor_user_id: int | None = None,
    actor_role: str = "",
) -> tuple[DiscrepancyException, dict[str, Any]]:
    """
    Re-run controlled discrepancy investigation for a single selected exception.
    Never modifies deterministic monetary amounts or bypasses human approval.
    """
    t0 = time.perf_counter()
    if exception.firm_id != run.firm_id or exception.run_id != run.id:
        raise ValueError("Tenant ownership mismatch between exception and reconciliation run.")
    trace_id = f"{run.run_code}-{exception.exception_code}-{uuid.uuid4().hex[:8]}"
    b_rec = exception.bank_txn
    c_rec = exception.cashbook_txn

    date_diff = 0
    if b_rec and c_rec:
        try:
            d1 = datetime.strptime(b_rec.txn_date, "%Y-%m-%d")
            d2 = datetime.strptime(c_rec.txn_date, "%Y-%m-%d")
            date_diff = abs((d1 - d2).days)
        except ValueError:
            date_diff = 0

    run_ccy = _run_currency(db, run)
    expected_dec = _to_dec(exception.expected_amount, run_ccy)
    actual_dec = _to_dec(exception.actual_amount, run_ccy)
    diff_dec = _to_dec(exception.difference_amount, run_ccy)

    ctx = {
        "category": exception.category,
        "currency": run_ccy,
        "expected_amount": expected_dec,
        "actual_amount": actual_dec,
        "difference_amount": diff_dec,
        "date_diff_days": date_diff,
        "bank_row_id": b_rec.source_row_id if b_rec else None,
        "bank_date": b_rec.txn_date if b_rec else None,
        "bank_description": b_rec.description if b_rec else None,
        "bank_reference": b_rec.reference if b_rec else None,
        "cashbook_row_id": c_rec.source_row_id if c_rec else None,
        "cashbook_date": c_rec.txn_date if c_rec else None,
        "cashbook_description": c_rec.description if c_rec else None,
        "cashbook_reference": c_rec.reference if c_rec else None,
    }

    logger.info(
        "[trace=%s] discrepancy_selected exception=%s actor=%s",
        trace_id,
        exception.exception_code,
        actor_email,
    )
    logger.info("[trace=%s] agent_invoking_investigation_service", trace_id)
    inv = investigate_with_llm_or_demo(ctx, correlation_id=trace_id)

    before_source = exception.explanation_source
    exception.possible_explanation = inv["possible_explanation"]
    exception.evidence_json = inv["evidence"]
    exception.confidence_label = inv["confidence_label"]
    exception.confidence_score = inv["confidence_score"]
    exception.recommended_action = inv["recommended_action"]
    exception.explanation_source = inv["explanation_source"]

    payload = dict(exception.correction_payload_json or {})
    payload["trace_id"] = trace_id
    payload["requires_human_approval"] = True
    exception.correction_payload_json = payload

    tool_status = "warning" if inv.get("fallback_error_category") else "success"
    output_summary = {
        "exception_code": exception.exception_code,
        "trace_id": trace_id,
        "explanation_source": inv["explanation_source"],
        "confidence_score": inv["confidence_score"],
        "latency_ms": inv.get("latency_ms"),
        "fallback_error_category": inv.get("fallback_error_category"),
    }
    _log_tool(
        db,
        run=run,
        tool_name="investigate_discrepancy",
        stage="Single Exception Investigation",
        status=tool_status,
        input_summary={"exception_code": exception.exception_code, "trace_id": trace_id},
        output_summary=output_summary,
        start_ts=t0,
    )

    record_audit_event(
        db,
        firm_id=run.firm_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action="EXCEPTION_INVESTIGATED",
        entity_type="discrepancy_exception",
        entity_id=exception.exception_code,
        client_id=run.client_id,
        run_id=run.id,
        before_json={"explanation_source": before_source},
        after_json={
            "explanation_source": inv["explanation_source"],
            "confidence_score": inv["confidence_score"],
            "trace_id": trace_id,
        },
        details=f"Agent investigation executed for {exception.exception_code} (source: {inv['explanation_source']}).",
    )

    db.commit()
    db.refresh(exception)
    trace_info = {
        "trace_id": trace_id,
        "explanation_source": inv["explanation_source"],
        "latency_ms": inv.get("latency_ms"),
        "fallback_error_category": inv.get("fallback_error_category"),
        "fallback_error_message": inv.get("fallback_error_message"),
    }
    return exception, trace_info
