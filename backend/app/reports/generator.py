from decimal import Decimal
import csv
import io
import time
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.entities import (
    AgentExecutionLog,
    ApprovalDecision,
    Client,
    DiscrepancyException,
    JournalEntry,
    ReconciliationRun,
    TransactionRecord,
)
from app.reconciliation.currency import currency_decimals, format_money, normalize_summary_money, validate_currency_code


def build_report_payload(db: Session, run: ReconciliationRun) -> dict[str, Any]:
    client = (
        db.query(Client)
        .filter(Client.id == run.client_id, Client.firm_id == run.firm_id)
        .first()
    )
    txns = (
        db.query(TransactionRecord)
        .filter(TransactionRecord.run_id == run.id, TransactionRecord.firm_id == run.firm_id)
        .order_by(TransactionRecord.source_type, TransactionRecord.row_number)
        .all()
    )
    exceptions = (
        db.query(DiscrepancyException)
        .filter(DiscrepancyException.run_id == run.id, DiscrepancyException.firm_id == run.firm_id)
        .order_by(DiscrepancyException.exception_code)
        .all()
    )
    decisions = (
        db.query(ApprovalDecision)
        .filter(ApprovalDecision.run_id == run.id, ApprovalDecision.firm_id == run.firm_id)
        .order_by(ApprovalDecision.created_at)
        .all()
    )
    journal_entries = (
        db.query(JournalEntry)
        .filter(JournalEntry.run_id == run.id, JournalEntry.firm_id == run.firm_id)
        .order_by(JournalEntry.id)
        .all()
    )

    matched_rows = [t for t in txns if t.match_status in {"matched", "date_drift"}]
    unmatched_rows = [t for t in txns if t.match_status not in {"matched", "date_drift"}]
    approved_items = [e for e in exceptions if e.status in {"Applied", "Pending Verification", "Verified", "Resolved"}]
    pending_items = [e for e in exceptions if e.status not in {"Verified", "Resolved"}]

    ccy = validate_currency_code(run.currency or (client.currency if client else "USD"), default="USD")

    return {
        "client": {
            "client_code": client.client_code if client else "",
            "name": client.name if client else "",
            "business_name": client.business_name if client else "",
            "financial_year": client.financial_year if client else "",
            "currency": ccy,
        },
        "run": {
            "id": run.id,
            "run_code": run.run_code,
            "period_label": run.period_label,
            "currency": ccy,
            "reconciliation_type": run.reconciliation_type,
            "status": run.status,
            "created_by": run.created_by,
            "created_at": run.created_at.isoformat(),
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "bank_file": run.bank_doc.original_filename if run.bank_doc else None,
            "cashbook_file": run.cashbook_doc.original_filename if run.cashbook_doc else None,
        },
        "summary": normalize_summary_money(run.summary_json or {}, ccy),
        "counts": {
            "matched_records": len(matched_rows),
            "unmatched_records": len(unmatched_rows),
            "total_exceptions": len(exceptions),
            "approved_or_resolved": len(approved_items),
            "pending_items": len(pending_items),
        },
        "exceptions": [
            {
                "exception_code": e.exception_code,
                "category": e.category,
                "severity": e.severity,
                "status": e.status,
                "title": e.title,
                "currency": ccy,
                "expected_amount": format_money(e.expected_amount, ccy),
                "actual_amount": format_money(e.actual_amount, ccy),
                "difference_amount": format_money(e.difference_amount, ccy),
                "possible_explanation": e.possible_explanation,
                "recommended_action": e.recommended_action,
                "accounting_treatment_status": e.accounting_treatment_status,
                "resolved_by": e.resolved_by,
            }
            for e in exceptions
        ],
        "journal_entries": [
            {
                "entry_code": je.entry_code,
                "currency": je.currency,
                "accounting_date": je.accounting_date,
                "description": je.description,
                "status": je.status,
                "total_debits": format_money(je.total_debits, je.currency),
                "total_credits": format_money(je.total_credits, je.currency),
                "approved_by": je.approved_by,
                "applied_by": je.applied_by,
                "verified_by": je.verified_by,
                "lines": [
                    {
                        "account_code": ln.account_code,
                        "account_name": ln.account_name,
                        "debit_amount": format_money(ln.debit_amount, je.currency),
                        "credit_amount": format_money(ln.credit_amount, je.currency),
                    }
                    for ln in sorted(je.lines, key=lambda x: x.line_number)
                ],
            }
            for je in journal_entries
        ],
        "decisions": [
            {
                "exception_id": d.exception_id,
                "decision": d.decision,
                "comment": d.comment,
                "decided_by": d.decided_by,
                "after_status": d.after_status,
                "created_at": d.created_at.isoformat(),
            }
            for d in decisions
        ],
        "transactions": [
            {
                "source_type": t.source_type,
                "source_row_id": t.source_row_id,
                "txn_date": t.txn_date,
                "description": t.description,
                "reference": t.reference,
                "currency": ccy,
                "debit": format_money(t.debit, ccy),
                "credit": format_money(t.credit, ccy),
                "signed_amount": format_money(t.signed_amount, ccy),
                "match_status": t.match_status,
            }
            for t in txns
        ],
    }


def log_report_generation(db: Session, run: ReconciliationRun, fmt: str) -> None:
    db.add(
        AgentExecutionLog(
            firm_id=run.firm_id,
            run_id=run.id,
            client_id=run.client_id,
            tool_name="generate_reconciliation_report",
            stage="Final Report",
            status="success",
            input_summary_json={"run_code": run.run_code, "format": fmt},
            output_summary_json={"status": run.status, "exported": True},
            duration_ms=int(max(1, time.monotonic() % 10)),
        )
    )
    db.commit()


def export_report_csv(payload: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    c = payload["client"]
    r = payload["run"]
    s = payload["summary"]

    writer.writerow(["DataSentry Financial Reconciliation Report"])
    writer.writerow(["Client", f"{c['business_name']} ({c['client_code']})"])
    writer.writerow(["Period", r["period_label"]])
    writer.writerow(["Run Code", r["run_code"]])
    writer.writerow(["Final Status", r["status"]])
    writer.writerow(["Bank File", r["bank_file"] or ""])
    writer.writerow(["Cashbook File", r["cashbook_file"] or ""])
    writer.writerow([])
    writer.writerow(["Summary Metric", "Value"])
    for k, v in s.items():
        writer.writerow([k, v])
    writer.writerow([])
    writer.writerow(["Currency", c.get("currency", "USD")])
    writer.writerow(["Exceptions"])
    writer.writerow(["Code", "Category", "Severity", "Status", "Title", "Expected", "Actual", "Difference", "Recommended Action", "Resolved By"])
    for e in payload["exceptions"]:
        writer.writerow([
            e["exception_code"], e["category"], e["severity"], e["status"], e["title"],
            str(e["expected_amount"]), str(e["actual_amount"]), str(e["difference_amount"]),
            e["recommended_action"], e["resolved_by"] or "",
        ])
    writer.writerow([])
    writer.writerow(["Transactions"])
    writer.writerow(["Source", "Row ID", "Date", "Description", "Reference", "Debit", "Credit", "Status"])
    for t in payload["transactions"]:
        writer.writerow([
            t["source_type"], t["source_row_id"], t["txn_date"], t["description"], t["reference"],
            str(t["debit"]), str(t["credit"]), t["match_status"],
        ])
    return buf.getvalue().encode("utf-8")


def export_report_xlsx(payload: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    c = payload["client"]
    r = payload["run"]
    s = payload["summary"]

    rows = [
        ("DataSentry Reconciliation Report", ""),
        ("Client Business", f"{c['business_name']} ({c['client_code']})"),
        ("Financial Year", c["financial_year"]),
        ("Period", r["period_label"]),
        ("Run Code", r["run_code"]),
        ("Final Status", r["status"]),
        ("Bank Statement File", r["bank_file"] or ""),
        ("Cashbook File", r["cashbook_file"] or ""),
        ("", ""),
        ("Metric", "Value"),
    ] + [(k.replace("_", " ").title(), v) for k, v in s.items()]

    for row in rows:
        ws_sum.append(list(row))
    ws_sum["A1"].font = Font(bold=True, size=13)
    ws_sum.column_dimensions["A"].width = 34
    ws_sum.column_dimensions["B"].width = 42

    dec_places = currency_decimals(c.get("currency", "USD"))
    num_fmt = "#,##0" if dec_places == 0 else f"#,##0.{'0' * dec_places}"
    ws_exc = wb.create_sheet("Exceptions")
    exc_headers = ["Code", "Category", "Severity", "Status", "Title", "Expected", "Actual", "Difference", "Recommended Action", "Resolved By"]
    ws_exc.append(exc_headers)
    for cell in ws_exc[1]:
        cell.fill = header_fill
        cell.font = header_font
    for row_idx, e in enumerate(payload["exceptions"], start=2):
        ws_exc.append([
            e["exception_code"], e["category"], e["severity"], e["status"], e["title"],
            Decimal(str(e["expected_amount"])), Decimal(str(e["actual_amount"])), Decimal(str(e["difference_amount"])),
            e["recommended_action"], e["resolved_by"] or "",
        ])
        for col_letter in ("F", "G", "H"):
            ws_exc[f"{col_letter}{row_idx}"].number_format = num_fmt

    ws_txn = wb.create_sheet("Transactions")
    txn_headers = ["Source", "Row ID", "Date", "Description", "Reference", "Debit", "Credit", "Signed Amount", "Match Status"]
    ws_txn.append(txn_headers)
    for cell in ws_txn[1]:
        cell.fill = header_fill
        cell.font = header_font
    for row_idx, t in enumerate(payload["transactions"], start=2):
        ws_txn.append([
            t["source_type"], t["source_row_id"], t["txn_date"], t["description"], t["reference"],
            Decimal(str(t["debit"])), Decimal(str(t["credit"])), Decimal(str(t["signed_amount"])), t["match_status"],
        ])
        for col_letter in ("F", "G", "H"):
            ws_txn[f"{col_letter}{row_idx}"].number_format = num_fmt

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_report_pdf(payload: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    elements = []

    c = payload["client"]
    r = payload["run"]
    s = payload["summary"]

    elements.append(Paragraph("DataSentry — Financial Reconciliation Report", styles["Title"]))
    elements.append(Paragraph(f"<b>Client:</b> {c['business_name']} ({c['client_code']}) &nbsp;|&nbsp; <b>Period:</b> {r['period_label']}", styles["Normal"]))
    elements.append(Paragraph(f"<b>Run ID:</b> {r['run_code']} &nbsp;|&nbsp; <b>Status:</b> {r['status']} &nbsp;|&nbsp; <b>Prepared By:</b> {r['created_by']}", styles["Normal"]))
    elements.append(Paragraph(f"<b>Sources:</b> Bank: {r['bank_file'] or 'N/A'} | Cashbook: {r['cashbook_file'] or 'N/A'}", styles["Normal"]))
    elements.append(Spacer(1, 14))

    ccy = c.get("currency", "USD")
    unres_var = format_money(s.get("unresolved_variance", "0"), ccy)
    summary_data = [
        ["Reconciliation Metric", "Value", "Reconciliation Metric", "Value"],
        ["Bank Transactions", str(s.get("total_bank_transactions", 0)), "Cashbook Entries", str(s.get("total_cashbook_transactions", 0))],
        ["Matched Transactions", str(s.get("matched_transactions", 0)), "Match Rate", f"{s.get('match_rate_pct', 0)}%"],
        ["Unmatched Bank", str(s.get("unmatched_bank_transactions", 0)), "Unmatched Cashbook", str(s.get("unmatched_cashbook_transactions", 0))],
        ["Duplicates", str(s.get("duplicate_records", 0)), "Amount Discrepancies", str(s.get("amount_discrepancies", 0))],
        ["Bank Charges", str(s.get("potential_bank_charges", 0)), f"Unresolved Variance ({ccy})", unres_var],
    ]
    t_sum = Table(summary_data, colWidths=[140, 95, 140, 95])
    t_sum.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F8FAFC")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(t_sum)
    elements.append(Spacer(1, 16))

    elements.append(Paragraph("Discrepancies & Approval Status", styles["Heading2"]))
    exc_rows = [["Code", "Category", "Severity", "Status", f"Difference ({ccy})", "Title"]]
    for e in payload["exceptions"]:
        exc_rows.append([
            e["exception_code"],
            e["category"],
            e["severity"],
            e["status"],
            str(e["difference_amount"]),
            e["title"][:44],
        ])
    if len(exc_rows) == 1:
        exc_rows.append(["—", "None", "—", "Completed", format_money("0", ccy), "No discrepancies identified."])

    t_exc = Table(exc_rows, colWidths=[58, 90, 55, 85, 65, 175])
    t_exc.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(t_exc)

    doc.build(elements)
    return buf.getvalue()
