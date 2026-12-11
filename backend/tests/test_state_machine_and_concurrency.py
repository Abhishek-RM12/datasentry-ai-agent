from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.entities import DiscrepancyException, LedgerAdjustment, TransactionRecord
from app.reconciliation.state_machine import (
    EXCEPTION_STATUS_APPLIED,
    EXCEPTION_STATUS_APPROVED,
    EXCEPTION_STATUS_OPEN,
    EXCEPTION_STATUS_PENDING_VERIFICATION,
    EXCEPTION_STATUS_REJECTED,
    EXCEPTION_STATUS_RESOLVED,
    EXCEPTION_STATUS_VERIFIED,
    validate_exception_transition,
)
from app.services.seed_data import seed_initial_workspace


@pytest.fixture()
def sm_ctx(tmp_path: Path):
    db_file = tmp_path / "test_state_machine.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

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


def _create_two_exception_run(tc: TestClient, prep_h: dict[str, str]) -> tuple[dict, dict, list[int]]:
    c = tc.post(
        "/api/clients",
        headers=prep_h,
        json={"name": "SM Client", "business_name": "SM Client Ltd", "contact_email": "ap@smclient.example"},
    ).json()
    run = tc.post(
        "/api/reconciliations",
        headers=prep_h,
        json={"client_id": c["id"], "period_label": "Dec 2026"},
    ).json()
    bank_csv = (
        "Date,Description,Reference,Debit,Credit\n"
        "2026-12-01,CUSTOMER WIRE,WR-1,,1000.00\n"
        "2026-12-02,WIRE SERVICE FEE,FEE-1,40.00,\n"
        "2026-12-03,MONTHLY ACCOUNT FEE,FEE-2,25.00,\n"
    ).encode("utf-8")
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit"])
    ws.append(["2026-12-01", "Customer Wire", "WR-1", "", "1000.00"])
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
    return c, run, [e["id"] for e in detail["exceptions"]]


def test_pure_state_machine_transition_matrix():
    valid_edges = [
        (EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_APPROVED),
        (EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_REJECTED),
        (EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_RESOLVED),
        (EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_APPLIED),
        (EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_PENDING_VERIFICATION),
        (EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_OPEN),
        (EXCEPTION_STATUS_APPLIED, EXCEPTION_STATUS_PENDING_VERIFICATION),
        (EXCEPTION_STATUS_APPLIED, EXCEPTION_STATUS_VERIFIED),
        (EXCEPTION_STATUS_PENDING_VERIFICATION, EXCEPTION_STATUS_VERIFIED),
    ]
    for src, dst in valid_edges:
        validate_exception_transition(src, dst)

    invalid_edges = [
        (EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_APPLIED),
        (EXCEPTION_STATUS_OPEN, EXCEPTION_STATUS_VERIFIED),
        (EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_RESOLVED),
        (EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_REJECTED),
        (EXCEPTION_STATUS_APPROVED, EXCEPTION_STATUS_VERIFIED),
        (EXCEPTION_STATUS_APPLIED, EXCEPTION_STATUS_OPEN),
        (EXCEPTION_STATUS_PENDING_VERIFICATION, EXCEPTION_STATUS_OPEN),
        (EXCEPTION_STATUS_PENDING_VERIFICATION, EXCEPTION_STATUS_RESOLVED),
        (EXCEPTION_STATUS_VERIFIED, EXCEPTION_STATUS_OPEN),
        (EXCEPTION_STATUS_VERIFIED, EXCEPTION_STATUS_RESOLVED),
        (EXCEPTION_STATUS_REJECTED, EXCEPTION_STATUS_OPEN),
        (EXCEPTION_STATUS_REJECTED, EXCEPTION_STATUS_RESOLVED),
        (EXCEPTION_STATUS_RESOLVED, EXCEPTION_STATUS_APPROVED),
    ]
    for src, dst in invalid_edges:
        with pytest.raises(ValueError):
            validate_exception_transition(src, dst)


def test_lifecycle_transitions_revocation_run_completion_and_409_guards(sm_ctx):
    tc, SessionLocal = sm_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")
    approver_h = _login(tc, "priya.nair@apexca.demo")
    applier_h = _login(tc, "rohan.kapoor@apexca.demo")
    verifier_h = _login(tc, "vikram.rao@apexca.demo")

    _c, run, exc_ids = _create_two_exception_run(tc, prep_h)
    e1, e2 = exc_ids[0], exc_ids[1]

    # Snapshot original TransactionRecord rows
    db = SessionLocal()
    orig_txns = [
        (t.id, float(t.debit), float(t.credit), float(t.signed_amount))
        for t in db.query(TransactionRecord).filter(TransactionRecord.run_id == run["id"]).order_by(TransactionRecord.id).all()
    ]
    db.close()

    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}
    t_e1 = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $40 wire fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "40.00", "credit_amount": "0.00"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "40.00"},
        ],
    }
    t_e2 = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $25 account fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "25.00", "credit_amount": "0.00"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "25.00"},
        ],
    }

    # Open cannot apply, verify, or revoke -> 409
    assert tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/verify", headers=verifier_h).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/revoke", headers=approver_h, json={"comment": "not approved yet"}).status_code == 409

    # Approve e1 -> Open -> Approved
    d1 = tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "approved", "comment": "Initial approve", "accounting_treatment": t_e1})
    assert d1.status_code == 200
    assert d1.json()["exception"]["status"] == "Approved"
    assert d1.json()["run_status"] == "Pending Correction"

    # Once Approved, manual_resolved & rejected MUST return 409; non-approver cannot revoke -> 403
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "manual_resolved", "comment": "bypass"}).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "rejected", "comment": "rej"}).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/revoke", headers=prep_h, json={"comment": "unauth revoke"}).status_code == 403

    # Authorized revocation Approved -> Open + audit log
    rev = tc.post(f"/api/exceptions/{e1}/revoke", headers=approver_h, json={"comment": "Needs secondary bank advice"})
    assert rev.status_code == 200
    assert rev.json()["exception"]["status"] == "Open"
    assert tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h).status_code == 409

    # Re-approve e1 & e2, then apply both -> run enters Pending Verification (NEVER Completed!)
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "approved", "comment": "Confirmed"}).status_code == 200
    assert tc.post(f"/api/exceptions/{e2}/decision", headers=approver_h, json={"decision": "approved", "comment": "Confirmed", "accounting_treatment": t_e2}).status_code == 200

    app1 = tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h)
    assert app1.status_code == 200
    assert app1.json()["exception"]["status"] == "Pending Verification"
    assert app1.json()["run_status"] == "Pending Correction"  # e2 still Approved/unapplied

    # Double apply -> 409; manual_resolved after Applied/Pending Verification -> 409
    assert tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "manual_resolved", "comment": "bypass"}).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/revoke", headers=approver_h, json={"comment": "too late"}).status_code == 409

    app2 = tc.post(f"/api/exceptions/{e2}/apply-correction", headers=applier_h)
    assert app2.status_code == 200
    assert app2.json()["exception"]["status"] == "Pending Verification"
    assert app2.json()["run_status"] == "Pending Verification"

    # Verify e1 -> run stays Pending Verification until e2 is also verified
    v1 = tc.post(f"/api/exceptions/{e1}/verify", headers=verifier_h)
    assert v1.status_code == 200
    assert v1.json()["exception"]["status"] == "Verified"
    assert v1.json()["run_status"] == "Pending Verification"

    # Double verification -> 409; manual_resolved / re-apply on Verified -> 409
    assert tc.post(f"/api/exceptions/{e1}/verify", headers=verifier_h).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "manual_resolved", "comment": "mut"}).status_code == 409
    assert tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h).status_code == 409

    # Verify e2 -> run finally reaches Completed
    v2 = tc.post(f"/api/exceptions/{e2}/verify", headers=verifier_h)
    assert v2.status_code == 200
    assert v2.json()["exception"]["status"] == "Verified"
    assert v2.json()["run_status"] == "Completed"

    # Original TransactionRecords never modified
    db = SessionLocal()
    after_txns = [
        (t.id, float(t.debit), float(t.credit), float(t.signed_amount))
        for t in db.query(TransactionRecord).filter(TransactionRecord.run_id == run["id"]).order_by(TransactionRecord.id).all()
    ]
    assert after_txns == orig_txns
    db.close()

    # Check revocation audit event present
    audits = tc.get(f"/api/audit-trail?run_id={run['id']}", headers=verifier_h).json()
    assert any(a["action"] == "APPROVAL_REVOKED" for a in audits)


def test_concurrent_apply_correction_creates_single_adjustment(sm_ctx):
    tc, SessionLocal = sm_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")
    approver_h = _login(tc, "priya.nair@apexca.demo")
    applier_h = _login(tc, "rohan.kapoor@apexca.demo")

    _c, _run, exc_ids = _create_two_exception_run(tc, prep_h)
    e1 = exc_ids[0]
    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}
    t_e1 = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $40 wire fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "40.00", "credit_amount": "0.00"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "40.00"},
        ],
    }
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "approved", "comment": "ok", "accounting_treatment": t_e1}).status_code == 200

    def _attempt_apply(_i: int) -> int:
        r = tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h, json={"decision": "approved", "comment": f"t{_i}"})
        return r.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_attempt_apply, range(4)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 3

    db = SessionLocal()
    assert db.query(LedgerAdjustment).filter(LedgerAdjustment.exception_id == e1).count() == 1
    db.close()


def test_concurrent_verify_and_applied_prerequisites_guard(sm_ctx):
    tc, SessionLocal = sm_ctx
    prep_h = _login(tc, "arjun.mehta@apexca.demo")
    approver_h = _login(tc, "priya.nair@apexca.demo")
    applier_h = _login(tc, "rohan.kapoor@apexca.demo")
    verifier_h = _login(tc, "vikram.rao@apexca.demo")

    _c, _run, exc_ids = _create_two_exception_run(tc, prep_h)
    e1, e2 = exc_ids[0], exc_ids[1]
    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}
    t_e1 = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $40 fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "40.00", "credit_amount": "0.00"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "40.00"},
        ],
    }
    assert tc.post(f"/api/exceptions/{e1}/decision", headers=approver_h, json={"decision": "approved", "comment": "ok", "accounting_treatment": t_e1}).status_code == 200
    assert tc.post(f"/api/exceptions/{e1}/apply-correction", headers=applier_h).status_code == 200

    # Concurrent 4-thread /verify -> strictly 1 HTTP 200, 3 HTTP 409
    def _attempt_verify(_i: int) -> int:
        return tc.post(f"/api/exceptions/{e1}/verify", headers=verifier_h, json={"decision": "approved", "comment": f"v{_i}"}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        v_statuses = list(pool.map(_attempt_verify, range(4)))
    assert v_statuses.count(200) == 1
    assert v_statuses.count(409) == 3

    # Direct tampering to 'Applied' without adjustment cannot bypass verification prerequisites -> 409
    db = SessionLocal()
    db.query(DiscrepancyException).filter(DiscrepancyException.id == e2).update({"status": EXCEPTION_STATUS_APPLIED})
    db.commit()
    db.close()
    assert tc.post(f"/api/exceptions/{e2}/verify", headers=verifier_h).status_code == 409
