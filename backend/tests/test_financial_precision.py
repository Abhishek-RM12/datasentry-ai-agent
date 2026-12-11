from decimal import Decimal
import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.reconciliation.currency import format_money, to_money_decimal, validate_currency_code
from app.reconciliation.engine import normalize_records, parse_decimal, run_deterministic_reconciliation
from app.services.seed_data import seed_initial_workspace


@pytest.fixture()
def prec_ctx(tmp_path: Path):
    db_file = tmp_path / "test_precision.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    db = TestingSession()
    seed_initial_workspace(db)
    db.close()

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc, TestingSession
    app.dependency_overrides.clear()


def _login(tc: TestClient, email: str, password: str = "DemoCA2026!") -> dict[str, str]:
    r = tc.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_decimal_rounding_precision_extremes_and_invalid_inputs():
    # Explicit ROUND_HALF_UP policy across 0-, 2-, and 3-decimal ISO 4217 currencies
    assert to_money_decimal("10.005", "USD") == Decimal("10.01")
    assert format_money("1250.5", "USD") == "1250.50"
    assert format_money("1500.6", "JPY") == "1501"
    assert format_money("125.125", "KWD") == "125.125"
    assert format_money("0.001", "KWD") == "0.001"
    assert format_money("987654321098.76", "USD") == "987654321098.76"

    # Reject invalid / non-finite / malformed values and invalid ISO currencies
    for bad in ("NaN", "nan", "Infinity", "-Infinity", "inf", "12.34.56", "abc", True, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            parse_decimal(bad, "USD")

    with pytest.raises(ValueError):
        validate_currency_code("INVALID")

    # Repeated accumulation across 100 rows of $0.10 avoids binary float 9.99999999999998 / 10.000000000000002 drift
    rows = [
        {"Txn Date": "2026-12-01", "Narration": f"MICRO TXN {i}", "Ref": f"M-{i}", "Debit": "0.10", "Credit": ""}
        for i in range(100)
    ]
    cb = [{"Date": "2026-12-01", "Particulars": "Opening", "Vch": "OB", "Debit": "", "Credit": "0.00"}]
    nb, _ = normalize_records(
        rows,
        {"transaction_date": "Txn Date", "description": "Narration", "reference": "Ref", "debit": "Debit", "credit": "Credit"},
        "bank",
        currency="USD",
    )
    nc, _ = normalize_records(
        cb,
        {"transaction_date": "Date", "description": "Particulars", "reference": "Vch", "debit": "Debit", "credit": "Credit"},
        "cashbook",
        currency="USD",
    )
    res = run_deterministic_reconciliation(nb, nc, currency="USD")
    assert res.summary["bank_total_debits"] == "10.00"
    assert isinstance(res.summary["bank_total_debits"], str)


def test_api_decimal_string_serialization_and_kwd_jpy_precision(prec_ctx):
    tc, _Session = prec_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")
    approver_h = _login(tc, "priya.nair@apexca.demo")
    applier_h = _login(tc, "rohan.kapoor@apexca.demo")
    verifier_h = _login(tc, "vikram.rao@apexca.demo")
    admin_h = _login(tc, "admin@apexca.demo")

    # KWD client (3 decimal places!) with large receipt and 3-decimal wire fee
    kwd_client = tc.post(
        "/api/clients",
        headers=prep_h,
        json={"name": "Gulf Logistics KWD", "business_name": "Gulf Logistics WLL", "contact_email": "ap@gulf.example", "currency": "KWD"},
    )
    assert kwd_client.status_code == 201
    cid = kwd_client.json()["id"]

    # Reject mismatched run currency against client currency
    mismatch_run = tc.post(
        "/api/reconciliations",
        headers=prep_h,
        json={"client_id": cid, "period_label": "Dec 2026", "currency": "USD"},
    )
    assert mismatch_run.status_code == 400

    run = tc.post(
        "/api/reconciliations",
        headers=prep_h,
        json={"client_id": cid, "period_label": "Dec 2026", "currency": "KWD"},
    ).json()

    bank_csv = (
        "Date,Description,Reference,Debit,Credit\n"
        "2026-12-01,LARGE TREASURY SETTLEMENT,TR-1,,9876543210.125\n"
        "2026-12-02,SWIFT BANK SERVICE CHARGE,FEE-1,12.345,\n"
    ).encode("utf-8")
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit"])
    ws.append(["2026-12-01", "Treasury Settlement", "TR-1", "", "9876543210.125"])
    buf = io.BytesIO()
    wb.save(buf)

    tc.post(f"/api/reconciliations/{run['id']}/upload", headers=prep_h, data={"source_type": "bank"}, files={"file": ("b.csv", bank_csv, "text/csv")})
    tc.post(f"/api/reconciliations/{run['id']}/upload", headers=prep_h, data={"source_type": "cashbook"}, files={"file": ("c.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    detail_resp = tc.post(f"/api/reconciliations/{run['id']}/run", headers=prep_h)
    assert detail_resp.status_code == 200
    detail = detail_resp.json()

    # Verify nested summary, transactions, match_pairs, and exceptions all serialize monetary fields as exact decimal strings
    summary = detail["run"]["summary"]
    assert summary["currency"] == "KWD"
    assert summary["bank_total_credits"] == "9876543210.125"
    assert summary["bank_total_debits"] == "12.345"
    assert summary["unresolved_variance"] == "12.345"
    assert isinstance(summary["bank_total_credits"], str)

    for t in detail["transactions"]:
        assert isinstance(t["debit"], str)
        assert isinstance(t["credit"], str)
        assert isinstance(t["signed_amount"], str)
    assert detail["match_pairs"][0]["amount_diff"] == "0.000"
    assert isinstance(detail["match_pairs"][0]["amount_diff"], str)

    exc = detail["exceptions"][0]
    assert exc["difference_amount"] == "12.345"
    assert isinstance(exc["difference_amount"], str)

    # Confirm treatment, approve, apply, verify using exact 3-decimal strings in KWD
    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}
    tc.post(
        f"/api/exceptions/{exc['id']}/decision",
        headers=approver_h,
        json={
            "decision": "approved",
            "comment": "Approve 3-decimal KWD charge",
            "accounting_treatment": {
                "treatment_mode": "journal_entry",
                "description": "Recognize KWD 12.345 SWIFT fee",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "12.345", "credit_amount": "0.000"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.000", "credit_amount": "12.345"},
                ],
            },
        },
    )
    applied = tc.post(f"/api/exceptions/{exc['id']}/apply-correction", headers=applier_h).json()
    assert applied["exception"]["adjustment"]["adjustment_amount"] == "12.345"
    assert applied["exception"]["journal_entry"]["total_debits"] == "12.345"
    assert applied["exception"]["journal_entry"]["lines"][0]["debit_amount"] == "12.345"

    tc.post(f"/api/exceptions/{exc['id']}/verify", headers=verifier_h)

    # Verify all remaining API endpoints return exact decimal strings
    for item in tc.get(f"/api/transactions?run_id={run['id']}", headers=prep_h).json():
        assert isinstance(item["debit"], str)
    for item in tc.get(f"/api/exceptions?run_id={run['id']}", headers=prep_h).json():
        assert isinstance(item["difference_amount"], str)
    jes = tc.get(f"/api/journal-entries?run_id={run['id']}", headers=prep_h).json()
    assert jes[0]["total_debits"] == "12.345"
    assert isinstance(jes[0]["total_debits"], str)

    overview = tc.get("/api/dashboard/overview", headers=prep_h).json()
    for re_item in overview["recent_exceptions"]:
        assert isinstance(re_item["difference_amount"], str)

    settings_res = tc.get("/api/settings", headers=admin_h).json()
    assert isinstance(settings_res["materiality_threshold"], str)
    assert isinstance(settings_res["require_partner_approval_above"], str)

    report = tc.get(f"/api/reports/{run['id']}/summary", headers=prep_h).json()
    assert report["journal_entries"][0]["total_debits"] == "12.345"
    csv_bytes = tc.get(f"/api/reports/{run['id']}/export?format=csv", headers=prep_h).content.decode("utf-8")
    assert "9876543210.125" in csv_bytes
    assert "12.345" in csv_bytes


def test_currency_mismatch_and_invalid_monetary_upload_rejected(prec_ctx):
    tc, _Session = prec_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")

    usd_client = tc.post(
        "/api/clients",
        headers=prep_h,
        json={"name": "USD Co", "business_name": "USD Co Inc", "contact_email": "ap@usdco.example", "currency": "USD"},
    ).json()
    run = tc.post(
        "/api/reconciliations",
        headers=prep_h,
        json={"client_id": usd_client["id"], "period_label": "Dec 2026"},
    ).json()

    # Uploaded bank file contains EUR rows on a USD client -> rejected with 400 (no silent FX conversion)
    eur_bank = (
        "Date,Description,Reference,Debit,Credit,Currency\n"
        "2026-12-01,WIRE RECEIPT,WR-1,,1000.00,EUR\n"
    ).encode("utf-8")
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit", "Currency"])
    ws.append(["2026-12-01", "Wire Receipt", "WR-1", "", "1000.00", "USD"])
    buf = io.BytesIO()
    wb.save(buf)

    tc.post(f"/api/reconciliations/{run['id']}/upload", headers=prep_h, data={"source_type": "bank"}, files={"file": ("b.csv", eur_bank, "text/csv")})
    tc.post(f"/api/reconciliations/{run['id']}/upload", headers=prep_h, data={"source_type": "cashbook"}, files={"file": ("c.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    bad_run = tc.post(f"/api/reconciliations/{run['id']}/run", headers=prep_h)
    assert bad_run.status_code == 400
    assert "Currency mismatch" in bad_run.json()["detail"]

    # Reject NaN / malformed monetary string inside uploaded file
    bad_amt_bank = (
        "Date,Description,Reference,Debit,Credit\n"
        "2026-12-01,WIRE RECEIPT,WR-1,,NaN\n"
    ).encode("utf-8")
    tc.post(f"/api/reconciliations/{run['id']}/upload", headers=prep_h, data={"source_type": "bank"}, files={"file": ("bad.csv", bad_amt_bank, "text/csv")})
    bad_nan_run = tc.post(f"/api/reconciliations/{run['id']}/run", headers=prep_h)
    assert bad_nan_run.status_code == 400
