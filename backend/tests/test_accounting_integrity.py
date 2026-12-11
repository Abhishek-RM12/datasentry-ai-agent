from decimal import Decimal
import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.entities import AccountHead, JournalEntry, JournalLine, TransactionRecord
from app.services.seed_data import seed_initial_workspace


@pytest.fixture()
def acct_ctx(tmp_path: Path):
    db_file = tmp_path / "test_accounting.db"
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


def _create_run_with_bank_charge_and_unpresented(tc: TestClient, prep_h: dict[str, str]) -> tuple[dict, dict, dict]:
    c = tc.post(
        "/api/clients",
        headers=prep_h,
        json={"name": "Acct Integrity Co", "business_name": "Acct Integrity Co Ltd", "contact_email": "ap@acctint.example"},
    ).json()
    run = tc.post(
        "/api/reconciliations",
        headers=prep_h,
        json={"client_id": c["id"], "period_label": "Dec 2026"},
    ).json()
    bank_csv = (
        "Date,Description,Reference,Debit,Credit\n"
        "2026-12-01,CUSTOMER WIRE,WR-1,,1000.00\n"
        "2026-12-02,SWIFT BANK SERVICE CHARGE,FEE-1,33.37,\n"
    ).encode("utf-8")
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit"])
    ws.append(["2026-12-01", "Customer Wire", "WR-1", "", "1000.00"])
    ws.append(["2026-12-10", "Unpresented Cheque #901", "CHQ-901", "250.00", ""])
    buf = io.BytesIO()
    wb.save(buf)

    tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=prep_h,
        data={"source_type": "bank"},
        files={"file": ("b.csv", bank_csv, "text/csv")},
    )
    tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=prep_h,
        data={"source_type": "cashbook"},
        files={"file": ("c.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    detail = tc.post(f"/api/reconciliations/{run['id']}/run", headers=prep_h).json()
    by_cat = {e["category"]: e for e in detail["exceptions"]}
    return c, run, by_cat


def test_pending_accountant_input_blocks_approval_and_rejects_invalid_entries(acct_ctx):
    tc, SessionLocal = acct_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")
    approver_h = _login(tc, "priya.nair@apexca.demo")
    admin_h = _login(tc, "admin@apexca.demo")

    # Register Firm B to test cross-firm AccountHead isolation
    reg_b = tc.post(
        "/api/auth/register",
        json={"email": "admin@firmbacct.example", "full_name": "B Admin", "firm_name": "Firm B Acct", "password": "StrongPass2026!"},
    ).json()
    firm_b_h = {"Authorization": f"Bearer {reg_b['access_token']}"}
    firm_b_accounts = tc.get("/api/accounts", headers=firm_b_h).json()
    assert len(firm_b_accounts) >= 4
    foreign_acct_id = firm_b_accounts[0]["id"]

    _c, _run, by_cat = _create_run_with_bank_charge_and_unpresented(tc, prep_h)
    fee_exc = by_cat["bank_charge"]
    fee_id = fee_exc["id"]
    assert fee_exc["accounting_treatment_status"] == "Pending Accountant Input"
    assert fee_exc["proposed_treatment"]["verified_direction"] == "bank_outflow"

    # Approving WITHOUT confirming treatment MUST fail -> 409 Pending Accountant Input
    no_confirm = tc.post(
        f"/api/exceptions/{fee_id}/decision",
        headers=approver_h,
        json={"decision": "approved", "comment": "Blind approval without CoA"},
    )
    assert no_confirm.status_code == 409
    assert "Pending Accountant Input" in no_confirm.json()["detail"]

    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}

    # Missing assumptions acknowledgment -> 409
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Fee confirm",
                "assumptions_acknowledged": False,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "33.37", "credit_amount": "0.00"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "33.37"},
                ],
            },
        ).status_code
        == 409
    )

    # Single-line / unbalanced debits != credits -> 409
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Unbalanced",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "33.37", "credit_amount": "0.00"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "20.00"},
                ],
            },
        ).status_code
        == 409
    )

    # Wrong total vs deterministic verified amount ($33.37 vs $10.00) -> 409
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Wrong amt",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "10.00", "credit_amount": "0.00"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "10.00"},
                ],
            },
        ).status_code
        == 409
    )

    # Line with BOTH debit and credit or negative amount -> 409
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Both sides",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "33.37", "credit_amount": "33.37"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "33.37"},
                ],
            },
        ).status_code
        == 409
    )
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Negative",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "-33.37", "credit_amount": "0.00"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "-33.37"},
                ],
            },
        ).status_code
        == 409
    )

    # Incorrect debit/credit direction for verified bank fee outflow (DEBIT 1010 Bank, CREDIT 6410 Expense) -> 409
    bad_dir = tc.post(
        f"/api/exceptions/{fee_id}/confirm-treatment",
        headers=approver_h,
        json={
            "treatment_mode": "journal_entry",
            "description": "Reversed direction",
            "assumptions_acknowledged": True,
            "lines": [
                {"account_head_id": accts["1010"], "debit_amount": "33.37", "credit_amount": "0.00"},
                {"account_head_id": accts["6410"], "debit_amount": "0.00", "credit_amount": "33.37"},
            ],
        },
    )
    assert bad_dir.status_code == 409
    assert "Incorrect debit/credit direction" in bad_dir.json()["detail"]

    # Cross-firm or nonexistent account head reference -> 409
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Cross firm CoA",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "33.37", "credit_amount": "0.00"},
                    {"account_head_id": foreign_acct_id, "debit_amount": "0.00", "credit_amount": "33.37"},
                ],
            },
        ).status_code
        == 409
    )
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Missing CoA",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": accts["6410"], "debit_amount": "33.37", "credit_amount": "0.00"},
                    {"account_head_id": 999999, "debit_amount": "0.00", "credit_amount": "33.37"},
                ],
            },
        ).status_code
        == 409
    )

    # Inactive account head cannot be posted
    new_acct = tc.post(
        "/api/accounts",
        headers=admin_h,
        json={"code": "6499", "name": "Legacy Fee", "account_type": "Expense", "normal_balance": "debit"},
    ).json()
    db = SessionLocal()
    db.query(AccountHead).filter(AccountHead.id == new_acct["id"]).update({"is_active": False})
    db.commit()
    db.close()
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=approver_h,
            json={
                "treatment_mode": "journal_entry",
                "description": "Inactive CoA",
                "assumptions_acknowledged": True,
                "lines": [
                    {"account_head_id": new_acct["id"], "debit_amount": "33.37", "credit_amount": "0.00"},
                    {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "33.37"},
                ],
            },
        ).status_code
        == 409
    )

    # Cross-firm user cannot confirm treatment on Demo Firm exception -> 404
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=firm_b_h,
            json={"treatment_mode": "no_gl_posting", "description": "Cross firm confirm", "assumptions_acknowledged": True},
        ).status_code
        == 403  # Firm B Admin has no confirm_treatment; check with Firm B Approver -> 404
    )
    tc.post(
        "/api/users",
        headers=firm_b_h,
        json={"email": "app@firmbacct.example", "full_name": "B Approver", "role": "Approver", "password": "StrongPass2026!"},
    )
    firm_b_app_h = _login(tc, "app@firmbacct.example", "StrongPass2026!")
    assert (
        tc.post(
            f"/api/exceptions/{fee_id}/confirm-treatment",
            headers=firm_b_app_h,
            json={"treatment_mode": "no_gl_posting", "description": "Cross firm confirm", "assumptions_acknowledged": True},
        ).status_code
        == 404
    )


def test_balanced_journal_creation_provenance_no_gl_posting_and_attribution(acct_ctx):
    tc, SessionLocal = acct_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")
    approver_h = _login(tc, "priya.nair@apexca.demo")
    applier_h = _login(tc, "rohan.kapoor@apexca.demo")
    verifier_h = _login(tc, "vikram.rao@apexca.demo")

    _c, run, by_cat = _create_run_with_bank_charge_and_unpresented(tc, prep_h)
    fee_exc = by_cat["bank_charge"]
    timing_exc = by_cat["missing_bank"]

    db = SessionLocal()
    orig_txns = [
        (t.id, Decimal(str(t.debit)), Decimal(str(t.credit)), Decimal(str(t.signed_amount)))
        for t in db.query(TransactionRecord).filter(TransactionRecord.run_id == run["id"]).order_by(TransactionRecord.id).all()
    ]
    db.close()

    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}

    # 1) Bank fee -> confirmed balanced JournalEntry + attribution + Decimal exactness
    conf = tc.post(
        f"/api/exceptions/{fee_exc['id']}/confirm-treatment",
        headers=approver_h,
        json={
            "treatment_mode": "journal_entry",
            "accounting_date": "2026-12-02",
            "description": "Recognize December SWIFT wire service charge",
            "assumptions_acknowledged": True,
            "lines": [
                {"account_head_id": accts["6410"], "debit_amount": "33.37", "credit_amount": "0.00", "description": "Bank charge expense"},
                {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "33.37", "description": "Bank balance deduction"},
            ],
        },
    )
    assert conf.status_code == 200
    assert conf.json()["exception"]["accounting_treatment_status"] == "Confirmed"

    assert tc.post(f"/api/exceptions/{fee_exc['id']}/decision", headers=approver_h, json={"decision": "approved", "comment": "Approved"}).status_code == 200
    applied = tc.post(f"/api/exceptions/{fee_exc['id']}/apply-correction", headers=applier_h, json={"decision": "approved", "comment": "Posted"})
    assert applied.status_code == 200
    je_data = applied.json()["exception"]["journal_entry"]
    assert je_data["total_debits"] == "33.37"
    assert je_data["total_credits"] == "33.37"
    assert len(je_data["lines"]) == 2
    assert je_data["approved_by_user_id"] is not None
    assert je_data["applied_by_user_id"] is not None
    assert je_data["verified_by_user_id"] is None

    # Verify sets verified_by_user_id and journal status='Verified'
    verified = tc.post(f"/api/exceptions/{fee_exc['id']}/verify", headers=verifier_h, json={"decision": "approved", "comment": "Checked"})
    assert verified.status_code == 200
    v_je = verified.json()["exception"]["journal_entry"]
    assert v_je["status"] == "Verified"
    assert v_je["verified_by_user_id"] is not None
    assert v_je["verified_by"] == "Vikram Rao, Partner"

    # 2) Unpresented cheque (missing_bank) -> confirmed No GL Posting -> zero JournalEntry created
    conf_t = tc.post(
        f"/api/exceptions/{timing_exc['id']}/confirm-treatment",
        headers=approver_h,
        json={
            "treatment_mode": "no_gl_posting",
            "description": "Outstanding cheque in transit; clears in Jan 2027",
            "assumptions_acknowledged": True,
            "lines": [],
        },
    )
    assert conf_t.status_code == 200
    assert conf_t.json()["exception"]["accounting_treatment_status"] == "No GL Posting"
    assert tc.post(f"/api/exceptions/{timing_exc['id']}/decision", headers=approver_h, json={"decision": "approved", "comment": "Timing ok"}).status_code == 200
    app_t = tc.post(f"/api/exceptions/{timing_exc['id']}/apply-correction", headers=applier_h)
    assert app_t.status_code == 200
    assert app_t.json()["exception"]["journal_entry"] is None
    assert app_t.json()["exception"]["adjustment"]["adjustment_amount"] == "0.00"
    assert app_t.json()["exception"]["adjustment"]["direction"] == "timing_note"
    assert tc.post(f"/api/exceptions/{timing_exc['id']}/verify", headers=verifier_h).status_code == 200

    # Check DB provenance, uniqueness, CheckConstraints, cross-firm isolation & original txn immutability
    reg_b = tc.post(
        "/api/auth/register",
        json={"email": "b_viewer@firmb.example", "full_name": "B Viewer", "firm_name": "Firm B View", "password": "StrongPass2026!"},
    ).json()
    assert tc.get("/api/journal-entries", headers={"Authorization": f"Bearer {reg_b['access_token']}"}).json() == []
    assert len(tc.get(f"/api/journal-entries?run_id={run['id']}", headers=verifier_h).json()) == 1

    db = SessionLocal()
    je_db = db.query(JournalEntry).filter(JournalEntry.exception_id == fee_exc["id"]).one()
    assert Decimal(str(je_db.total_debits)) == Decimal("33.37")
    assert Decimal(str(je_db.total_credits)) == Decimal("33.37")
    assert Decimal(str(je_db.source_difference_amount)) == Decimal("33.37")
    assert je_db.bank_txn_id is not None

    # DB-level CheckConstraint blocks inserting an unbalanced JournalEntry directly
    from app.models.entities import LedgerAdjustment

    timing_adj = db.query(LedgerAdjustment).filter(LedgerAdjustment.exception_id == timing_exc["id"]).one()
    bad_je = JournalEntry(
        firm_id=je_db.firm_id,
        client_id=je_db.client_id,
        run_id=je_db.run_id,
        exception_id=timing_exc["id"],
        adjustment_id=timing_adj.id,
        entry_code="JE-BAD-1",
        currency="USD",
        accounting_date="2026-12-01",
        description="Unbalanced test",
        treatment_type="test",
        status="Posted",
        total_debits=Decimal("10.00"),
        total_credits=Decimal("5.00"),
        approved_by="A",
        applied_by="B",
    )
    db.add(bad_je)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()

    # DB UNIQUE(exception_id) constraint blocks duplicate JournalEntry creation directly
    dup_je = JournalEntry(
        firm_id=je_db.firm_id,
        client_id=je_db.client_id,
        run_id=je_db.run_id,
        exception_id=fee_exc["id"],
        adjustment_id=je_db.adjustment_id,
        entry_code="JE-DUP-1",
        currency="USD",
        accounting_date="2026-12-02",
        description="Duplicate journal test",
        treatment_type="bank_charge",
        status="Posted",
        total_debits=Decimal("33.37"),
        total_credits=Decimal("33.37"),
        approved_by="A",
        applied_by="B",
    )
    db.add(dup_je)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()

    after_txns = [
        (t.id, Decimal(str(t.debit)), Decimal(str(t.credit)), Decimal(str(t.signed_amount)))
        for t in db.query(TransactionRecord).filter(TransactionRecord.run_id == run["id"]).order_by(TransactionRecord.id).all()
    ]
    assert after_txns == orig_txns
    db.close()
