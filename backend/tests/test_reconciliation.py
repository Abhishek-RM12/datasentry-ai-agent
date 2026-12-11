from decimal import Decimal
import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.reconciliation.engine import (
    normalize_date,
    normalize_records,
    parse_decimal,
    run_deterministic_reconciliation,
)
from app.services.seed_data import seed_initial_workspace


# --- Unit Tests: Normalization & Deterministic Engine ---

def test_parse_decimal_and_dates():
    assert parse_decimal("$1,250.50") == Decimal("1250.50")
    assert parse_decimal("(425.00)") == Decimal("-425.00")
    assert parse_decimal("890.00 DR") == Decimal("-890.00")
    assert parse_decimal("") == Decimal("0.00")

    assert normalize_date("09/11/2026") == "2026-11-09"
    assert normalize_date("2026-11-09") == "2026-11-09"
    assert normalize_date("15-11-2026") == "2026-11-15"


def test_deterministic_engine_all_discrepancy_types():
    bank_rows = [
        {"Txn Date": "2026-11-02", "Narration": "ACH CREDIT HARBOR RETAIL", "Ref": "ACH-101", "Debit": "", "Credit": "5000.00"},
        {"Txn Date": "2026-11-08", "Narration": "WIRE IN APEX FREIGHT", "Ref": "WR-200", "Debit": "", "Credit": "12450.00"},
        {"Txn Date": "2026-11-10", "Narration": "SWIFT WIRE SERVICE FEE", "Ref": "CHG-1", "Debit": "65.00", "Credit": ""},
        {"Txn Date": "2026-11-14", "Narration": "VANGUARD SUPPLY SETTLEMENT", "Ref": "WR-300", "Debit": "", "Credit": "3200.00"},
        {"Txn Date": "2026-11-18", "Narration": "PORT TERMINAL ACCESS FEE", "Ref": "PAT-9", "Debit": "412.50", "Credit": ""},
        {"Txn Date": "2026-11-21", "Narration": "MISC ADJ", "Ref": "", "Debit": "150.00", "Credit": ""},
    ]
    cb_rows = [
        {"Date": "02/11/2026", "Particulars": "Harbor Retail Receipt", "Vch": "ACH-101", "Debit": "", "Credit": "5000.00"},
        {"Date": "08/11/2026", "Particulars": "Apex Freight Wire", "Vch": "WR-200", "Debit": "", "Credit": "12595.00"},
        {"Date": "11/11/2026", "Particulars": "Vanguard Supply Settlement", "Vch": "WR-300", "Debit": "", "Credit": "3200.00"},
        {"Date": "12/11/2026", "Particulars": "Customs Cheque #401", "Vch": "CHQ-401", "Debit": "890.00", "Credit": ""},
        {"Date": "12/11/2026", "Particulars": "Customs Cheque #401", "Vch": "CHQ-401", "Debit": "890.00", "Credit": ""},  # Duplicate
        {"Date": "25/11/2026", "Particulars": "Unpresented Cheque #499", "Vch": "CHQ-499", "Debit": "1200.00", "Credit": ""},
    ]

    b_map = {"transaction_date": "Txn Date", "description": "Narration", "reference": "Ref", "debit": "Debit", "credit": "Credit"}
    c_map = {"transaction_date": "Date", "description": "Particulars", "reference": "Vch", "debit": "Debit", "credit": "Credit"}

    norm_b, err_b = normalize_records(bank_rows, b_map, "bank")
    norm_c, err_c = normalize_records(cb_rows, c_map, "cashbook")
    assert not err_b and not err_c

    res = run_deterministic_reconciliation(norm_b, norm_c, date_drift_window_days=5)
    categories = {d["category"] for d in res.discrepancies}

    assert res.summary["exact_matches"] == 1
    assert res.summary["date_drift_matches"] == 1
    assert res.summary["amount_discrepancies"] == 1
    assert res.summary["duplicate_records"] == 1
    assert res.summary["potential_bank_charges"] == 1
    assert "amount_mismatch" in categories
    assert "duplicate" in categories
    assert "bank_charge" in categories
    assert "date_drift" in categories
    assert "missing_cashbook" in categories
    assert "missing_bank" in categories
    assert "ambiguous_description" in categories

    # Verify exact decimal string financial totals
    assert res.summary["bank_total_credits"] == "20650.00"
    assert res.summary["bank_total_debits"] == "627.50"
    assert res.summary["cashbook_total_credits"] == "20795.00"
    assert res.summary["cashbook_total_debits"] == "2980.00"


# --- Integration Tests: API, Isolation, Upload, Approvals, Reports ---

@pytest.fixture()
def client_api(tmp_path: Path):
    db_file = tmp_path / "test_datasentry.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    db = TestingSession()
    seed_initial_workspace(db)
    db.close()

    def override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def _login_headers(tc: TestClient, email: str) -> dict[str, str]:
    resp = tc.post("/api/auth/login", json={"email": email, "password": "DemoCA2026!"})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _auth_headers(tc: TestClient) -> dict[str, str]:
    return _login_headers(tc, "arjun.mehta@apexca.demo")


def test_auth_and_end_to_end_reconciliation_lifecycle(client_api: TestClient):
    # Unauthenticated access must fail
    assert client_api.get("/api/clients").status_code == 401

    headers = _auth_headers(client_api)

    # Create two isolated clients
    c1 = client_api.post(
        "/api/clients",
        headers=headers,
        json={
            "name": "Northwind Traders",
            "business_name": "Northwind Traders Ltd",
            "contact_name": "Sam Patel",
            "contact_email": "sam@northwind.demo",
            "financial_year": "FY 2025-26",
            "currency": "USD",
        },
    ).json()
    c2 = client_api.post(
        "/api/clients",
        headers=headers,
        json={
            "name": "BluePeak Holdings",
            "business_name": "BluePeak Holdings LLC",
            "contact_name": "Lina Chen",
            "contact_email": "lina@bluepeak.demo",
            "financial_year": "FY 2025-26",
            "currency": "USD",
        },
    ).json()

    # Create a reconciliation run for Northwind
    run = client_api.post(
        "/api/reconciliations",
        headers=headers,
        json={"client_id": c1["id"], "reconciliation_type": "bank_vs_cashbook", "period_label": "Dec 2026"},
    ).json()

    # Reject invalid extension
    bad = client_api.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=headers,
        data={"source_type": "bank"},
        files={"file": ("bad.txt", b"hello", "text/plain")},
    )
    assert bad.status_code == 400

    # Upload valid Bank CSV
    bank_csv = (
        "Txn Date,Narration,Ref,Debit,Credit\n"
        "2026-12-01,CLIENT RECEIPT INV-1,REF-1,,2500.00\n"
        "2026-12-03,MONTHLY BANK FEE,FEE-1,35.00,\n"
    ).encode("utf-8")
    r_b = client_api.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=headers,
        data={"source_type": "bank"},
        files={"file": ("bank_dec.csv", bank_csv, "text/csv")},
    )
    assert r_b.status_code == 200
    assert r_b.json()["row_count"] == 2

    # Upload valid Cashbook XLSX
    wb = Workbook()
    ws = wb.active
    ws.append(["Voucher Date", "Particulars", "Vch No", "Debit", "Credit"])
    ws.append(["2026-12-01", "Client Receipt Inv-1", "REF-1", "", "2500.00"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    r_c = client_api.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=headers,
        data={"source_type": "cashbook"},
        files={"file": ("cb_dec.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_c.status_code == 200

    # Run reconciliation
    res = client_api.post(f"/api/reconciliations/{run['id']}/run", headers=headers)
    assert res.status_code == 200
    detail = res.json()
    assert detail["run"]["status"] == "Pending Correction"  # Cannot be Completed with bank fee exception open
    assert detail["run"]["summary"]["matched_transactions"] == 1
    assert detail["run"]["summary"]["potential_bank_charges"] == 1
    assert len(detail["agent_logs"]) >= 6

    # Client isolation check: BluePeak must see 0 transactions
    c2_txns = client_api.get(f"/api/transactions?client_id={c2['id']}", headers=headers).json()
    assert c2_txns == []

    approver_headers = _login_headers(client_api, "priya.nair@apexca.demo")
    applier_headers = _login_headers(client_api, "rohan.kapoor@apexca.demo")

    # Fetch firm CoA heads to confirm treatment explicitly (no auto-invented postings)
    accts = {a["code"]: a["id"] for a in client_api.get("/api/accounts", headers=approver_headers).json()}
    treatment_payload = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $35.00 bank service fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "35.00", "credit_amount": "0.00", "description": "Bank fee expense"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "35.00", "description": "Operating bank outflow"},
        ],
    }

    # Approve the single bank charge exception -> Preparer is forbidden (403); Approver succeeds with confirmed treatment
    exc_id = detail["exceptions"][0]["id"]
    assert (
        client_api.post(
            f"/api/exceptions/{exc_id}/decision",
            headers=headers,
            json={"decision": "approved", "comment": "Self approval forbidden", "accounting_treatment": treatment_payload},
        ).status_code
        == 403
    )

    dec_resp = client_api.post(
        f"/api/exceptions/{exc_id}/decision",
        headers=approver_headers,
        json={"decision": "approved", "comment": "Verified bank statement fee", "accounting_treatment": treatment_payload},
    )
    assert dec_resp.status_code == 200
    assert dec_resp.json()["exception"]["status"] == "Approved"
    assert dec_resp.json()["run_status"] != "Completed"
    assert dec_resp.json()["run_summary"]["unresolved_exceptions"] == 1

    # Apply approved correction -> creates LedgerAdjustment and moves to Pending Verification (never Completed until Verified)
    app_resp = client_api.post(
        f"/api/exceptions/{exc_id}/apply-correction",
        headers=applier_headers,
        json={"decision": "approved", "comment": "Post bank fee adjustment"},
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["exception"]["status"] == "Pending Verification"
    assert app_resp.json()["exception"]["adjustment"]["adjustment_amount"] == "35.00"
    assert app_resp.json()["run_status"] == "Pending Verification"
    assert app_resp.json()["run_summary"]["unresolved_exceptions"] == 1

    # Verify applied correction -> Verifier moves run to Completed
    verifier_headers = _login_headers(client_api, "vikram.rao@apexca.demo")
    ver_resp = client_api.post(
        f"/api/exceptions/{exc_id}/verify",
        headers=verifier_headers,
        json={"decision": "approved", "comment": "Verified bank charge posting"},
    )
    assert ver_resp.status_code == 200
    assert ver_resp.json()["exception"]["status"] == "Verified"
    assert ver_resp.json()["run_status"] == "Completed"
    assert ver_resp.json()["run_summary"]["unresolved_exceptions"] == 0

    # Verify Audit Trail recorded approval and application
    audits = client_api.get(f"/api/audit-trail?run_id={run['id']}", headers=headers).json()
    actions = [a["action"] for a in audits]
    assert "EXCEPTION_APPROVED" in actions
    assert "CORRECTION_APPLIED" in actions
    assert "RECONCILIATION_EXECUTED" in actions

    # Export CSV, XLSX, PDF reports
    for fmt in ("csv", "xlsx", "pdf"):
        exp = client_api.get(f"/api/reports/{run['id']}/export?format={fmt}", headers=headers)
        assert exp.status_code == 200
        assert len(exp.content) > 100


def test_seeded_meridian_and_rejection_flow(client_api: TestClient):
    headers = _auth_headers(client_api)
    overview = client_api.get("/api/dashboard/overview", headers=headers).json()
    assert overview["kpis"]["total_clients"] >= 3
    assert overview["kpis"]["transactions_processed"] > 50
    assert overview["has_demo_data"] is True

    # Find Meridian run exceptions and test reject -> manual_resolved
    runs = client_api.get("/api/reconciliations", headers=headers).json()
    meridian_run = next(r for r in runs if "Meridian" in r["client_name"])
    detail = client_api.get(f"/api/reconciliations/{meridian_run['id']}", headers=headers).json()
    assert len(detail["exceptions"]) >= 5

    approver_headers = _login_headers(client_api, "priya.nair@apexca.demo")
    target_exc = detail["exceptions"][0]
    second_exc = detail["exceptions"][1]
    rej = client_api.post(
        f"/api/exceptions/{target_exc['id']}/decision",
        headers=approver_headers,
        json={"decision": "rejected", "comment": "Need vendor credit note first"},
    )
    assert rej.status_code == 200
    assert rej.json()["exception"]["status"] == "Rejected"
    # Run must NOT be marked Completed while Rejected/open items remain
    assert rej.json()["run_status"] != "Completed"

    # Rejected exception must NOT silently reopen or transition to manual_resolved -> 409
    assert (
        client_api.post(
            f"/api/exceptions/{target_exc['id']}/decision",
            headers=approver_headers,
            json={"decision": "manual_resolved", "comment": "Bypass attempt"},
        ).status_code
        == 409
    )

    res = client_api.post(
        f"/api/exceptions/{second_exc['id']}/decision",
        headers=approver_headers,
        json={"decision": "manual_resolved", "comment": "Credit note received and posted"},
    )
    assert res.status_code == 200
    assert res.json()["exception"]["status"] == "Resolved"

