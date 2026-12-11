import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.main import app
from app.models.entities import (
    AuditEvent,
    Client,
    DiscrepancyException,
    Firm,
    LedgerAdjustment,
    ReconciliationRun,
    TransactionRecord,
    UploadedDocument,
    User,
)
from app.services.seed_data import seed_initial_workspace


@pytest.fixture()
def multi_tenant_ctx(tmp_path: Path):
    db_file = tmp_path / "test_multi_tenant.db"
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


def _register_user(tc: TestClient, email: str, full_name: str, firm_name: str) -> dict:
    resp = tc.post(
        "/api/auth/register",
        json={
            "email": email,
            "full_name": full_name,
            "firm_name": firm_name,
            "role": "Senior Associate",
            "password": "StrongPass2026!",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _login_demo(tc: TestClient) -> dict:
    resp = tc.post("/api/auth/login", json={"email": "arjun.mehta@apexca.demo", "password": "DemoCA2026!"})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _make_sample_files() -> tuple[bytes, bytes]:
    bank_csv = (
        "Date,Description,Reference,Debit,Credit,Balance\n"
        "2026-11-01,WIRE IN ALPHA CUSTOMER,REF-100,,5000.00,15000.00\n"
        "2026-11-03,BANK SERVICE CHARGE,CHG-01,45.00,,14955.00\n"
    ).encode("utf-8")
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit"])
    ws.append(["2026-11-01", "Alpha Customer Receipt", "REF-100", "", "5000.00"])
    buf = io.BytesIO()
    wb.save(buf)
    return bank_csv, buf.getvalue()


def test_new_firm_cannot_see_demo_or_hijack_by_firm_name(multi_tenant_ctx):
    tc, _SessionLocal = multi_tenant_ctx

    demo_auth = _login_demo(tc)
    demo_headers = {"Authorization": f"Bearer {demo_auth['access_token']}"}
    assert tc.get("/api/clients", headers=demo_headers).json() != []

    # Even if a registrant types the exact Demo Firm name, registration MUST provision a separate isolated firm.
    reg = _register_user(
        tc,
        email="attacker@outsider.example",
        full_name="Outsider CPA",
        firm_name="Apex & Co. Chartered Accountants",
    )
    assert reg["user"]["firm_id"] != demo_auth["user"]["firm_id"]
    out_headers = {"Authorization": f"Bearer {reg['access_token']}"}

    assert tc.get("/api/clients", headers=out_headers).json() == []
    assert tc.get("/api/reconciliations", headers=out_headers).json() == []
    assert tc.get("/api/transactions", headers=out_headers).json() == []
    assert tc.get("/api/exceptions", headers=out_headers).json() == []

    overview = tc.get("/api/dashboard/overview", headers=out_headers).json()
    assert overview["kpis"]["total_clients"] == 0
    assert overview["kpis"]["total_runs"] == 0
    assert overview["kpis"]["transactions_processed"] == 0
    assert overview["kpis"]["unresolved_discrepancies"] == 0

    audit_events = tc.get("/api/audit-trail", headers=out_headers).json()
    assert len(audit_events) == 1
    assert audit_events[0]["action"] == "USER_REGISTERED"
    assert audit_events[0]["actor_email"] == "attacker@outsider.example"


def _provision_role(tc: TestClient, admin_headers: dict[str, str], email: str, name: str, role: str) -> dict[str, str]:
    reg = tc.post(
        "/api/users",
        headers=admin_headers,
        json={"email": email, "full_name": name, "role": role, "password": "StrongPass2026!"},
    )
    assert reg.status_code == 201, reg.text
    login = tc.post("/api/auth/login", json={"email": email, "password": "StrongPass2026!"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_two_firm_complete_api_and_idor_isolation(multi_tenant_ctx):
    tc, _SessionLocal = multi_tenant_ctx

    firm_a = _register_user(tc, "alice@firma.example", "Alice, CA", "Firm A LLP")
    firm_b = _register_user(tc, "bob@firmb.example", "Bob, CPA", "Firm B Associates")
    headers_a = {"Authorization": f"Bearer {firm_a['access_token']}"}
    headers_b = {"Authorization": f"Bearer {firm_b['access_token']}"}
    prep_a = _provision_role(tc, headers_a, "prep_a@firma.example", "Prep A", "Associate / Preparer")
    prep_b = _provision_role(tc, headers_b, "prep_b@firmb.example", "Prep B", "Associate / Preparer")
    approver_b = _provision_role(tc, headers_b, "app_b@firmb.example", "Approver B", "Approver")
    applier_b = _provision_role(tc, headers_b, "apply_b@firmb.example", "Applier B", "Correction Applier")
    verifier_b = _provision_role(tc, headers_b, "ver_b@firmb.example", "Verifier B", "Verifier")

    # Firm A creates client, run, uploads files, reconciles, approves exception
    c_a_resp = tc.post(
        "/api/clients?firm_id=1",
        headers=headers_a,
        json={
            "name": "Alpha Manufacturing",
            "business_name": "Alpha Manufacturing Ltd",
            "contact_email": "ap@alpha.example",
            "financial_year": "FY 2025-26",
            "currency": "USD",
            "firm_id": 1,  # client-supplied firm_id must be ignored
        },
    )
    assert c_a_resp.status_code == 201
    client_a = c_a_resp.json()
    assert client_a["client_code"] == "CL-101"  # Per-firm code sequence allowed without colliding with Demo CL-101

    c_b_resp = tc.post(
        "/api/clients",
        headers=headers_b,
        json={
            "name": "Beta Logistics",
            "business_name": "Beta Logistics Corp",
            "contact_email": "ap@beta.example",
            "financial_year": "FY 2025-26",
            "currency": "USD",
        },
    )
    assert c_b_resp.status_code == 201
    client_b = c_b_resp.json()
    assert client_b["client_code"] == "CL-101"

    run_a = tc.post(
        "/api/reconciliations",
        headers=prep_a,
        json={"client_id": client_a["id"], "period_label": "Nov 2026"},
    ).json()

    bank_bytes, cb_bytes = _make_sample_files()
    up_bank = tc.post(
        f"/api/reconciliations/{run_a['id']}/upload",
        headers=prep_a,
        data={"source_type": "bank"},
        files={"file": ("bank.csv", bank_bytes, "text/csv")},
    )
    assert up_bank.status_code == 200
    up_cb = tc.post(
        f"/api/reconciliations/{run_a['id']}/upload",
        headers=prep_a,
        data={"source_type": "cashbook"},
        files={"file": ("cb.xlsx", cb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_cb.status_code == 200

    exec_resp = tc.post(f"/api/reconciliations/{run_a['id']}/run", headers=prep_a)
    assert exec_resp.status_code == 200
    detail_a = exec_resp.json()
    assert len(detail_a["exceptions"]) == 1
    exc_a_id = detail_a["exceptions"][0]["id"]

    # Firm B collections exclude Firm A & Demo records
    assert [c["id"] for c in tc.get("/api/clients", headers=headers_b).json()] == [client_b["id"]]
    assert tc.get("/api/reconciliations", headers=headers_b).json() == []
    assert tc.get("/api/transactions", headers=headers_b).json() == []
    assert tc.get("/api/exceptions", headers=headers_b).json() == []

    # Filter-param injection must return empty without leaking Firm A existence
    assert tc.get(f"/api/reconciliations?client_id={client_a['id']}", headers=headers_b).json() == []
    assert tc.get(f"/api/transactions?client_id={client_a['id']}&run_id={run_a['id']}", headers=headers_b).json() == []
    assert tc.get(f"/api/exceptions?client_id={client_a['id']}&run_id={run_a['id']}", headers=headers_b).json() == []
    assert tc.get(f"/api/audit-trail?client_id={client_a['id']}&run_id={run_a['id']}", headers=headers_b).json() == []

    # Direct resource IDOR attempts from Firm B to Firm A MUST return 404
    assert tc.get(f"/api/clients/{client_a['id']}", headers=headers_b).status_code == 404
    assert (
        tc.put(f"/api/clients/{client_a['id']}", headers=headers_b, json={"name": "Hijacked Name"}).status_code
        == 404
    )
    assert (
        tc.post(
            "/api/reconciliations",
            headers=prep_b,
            json={"client_id": client_a["id"], "period_label": "Dec 2026"},
        ).status_code
        == 404
    )
    assert tc.get(f"/api/reconciliations/{run_a['id']}", headers=headers_b).status_code == 404
    assert (
        tc.post(
            f"/api/reconciliations/{run_a['id']}/upload",
            headers=prep_b,
            data={"source_type": "bank"},
            files={"file": ("evil.csv", bank_bytes, "text/csv")},
        ).status_code
        == 404
    )
    assert tc.post(f"/api/reconciliations/{run_a['id']}/load-sample", headers=prep_b).status_code == 404
    assert tc.delete(f"/api/reconciliations/{run_a['id']}/files/bank", headers=prep_b).status_code == 404
    assert (
        tc.put(
            f"/api/reconciliations/{run_a['id']}/mappings",
            headers=prep_b,
            json={
                "bank_mapping": {"transaction_date": "Date", "description": "Description", "debit": "Debit", "credit": "Credit"},
                "cashbook_mapping": {"transaction_date": "Date", "description": "Description", "debit": "Debit", "credit": "Credit"},
            },
        ).status_code
        == 404
    )
    assert tc.post(f"/api/reconciliations/{run_a['id']}/run", headers=prep_b).status_code == 404
    assert tc.get(f"/api/reports/{run_a['id']}/summary", headers=headers_b).status_code == 404
    assert tc.get(f"/api/reports/{run_a['id']}/export?format=csv", headers=headers_b).status_code == 404
    assert (
        tc.post(
            f"/api/exceptions/{exc_a_id}/decision",
            headers=approver_b,
            json={"decision": "approved", "comment": "cross-tenant"},
        ).status_code
        == 404
    )
    assert tc.post(f"/api/exceptions/{exc_a_id}/apply-correction", headers=applier_b).status_code == 404
    assert tc.post(f"/api/exceptions/{exc_a_id}/verify", headers=verifier_b).status_code == 404
    assert tc.post(f"/api/exceptions/{exc_a_id}/investigate", headers=prep_b).status_code == 404

    # Firm A's client was never mutated by Firm B's PUT attempt
    assert tc.get(f"/api/clients/{client_a['id']}", headers=headers_a).json()["client"]["name"] == "Alpha Manufacturing"

    # Settings isolation: Firm B updating settings does not alter Firm A's settings
    assert (
        tc.put(
            "/api/settings",
            headers=headers_b,
            json={"date_drift_window_days": 1, "materiality_threshold": 999.0},
        ).status_code
        == 200
    )
    cfg_a = tc.get("/api/settings", headers=headers_a).json()
    cfg_b = tc.get("/api/settings", headers=headers_b).json()
    assert cfg_a["firm_id"] == firm_a["user"]["firm_id"]
    assert cfg_b["firm_id"] == firm_b["user"]["firm_id"]
    assert cfg_a["date_drift_window_days"] == 5
    assert cfg_b["date_drift_window_days"] == 1


def test_jwt_firm_mismatch_and_missing_claim_rejected(multi_tenant_ctx):
    tc, SessionLocal = multi_tenant_ctx
    firm_a = _register_user(tc, "u1@f1.example", "User One", "Firm One")
    firm_b = _register_user(tc, "u2@f2.example", "User Two", "Firm Two")

    # Token claims firm_a.id for a user whose DB record belongs to firm_b.id
    tampered_token = create_access_token(
        user_id=firm_b["user"]["id"],
        email=firm_b["user"]["email"],
        role=firm_b["user"]["role"],
        firm_id=firm_a["user"]["firm_id"],
    )
    resp = tc.get("/api/clients", headers={"Authorization": f"Bearer {tampered_token}"})
    assert resp.status_code == 401

    # Token without firm_id claim is rejected even if signature is valid
    import jwt
    from app.core.config import settings

    legacy_payload = {"sub": str(firm_b["user"]["id"]), "email": firm_b["user"]["email"]}
    no_firm_token = jwt.encode(legacy_payload, settings.SECRET_KEY, algorithm="HS256")
    resp2 = tc.get("/api/clients", headers={"Authorization": f"Bearer {no_firm_token}"})
    assert resp2.status_code == 401


def test_database_composite_foreign_keys_block_cross_tenant_parent_child_links(multi_tenant_ctx):
    tc, SessionLocal = multi_tenant_ctx
    firm_a = _register_user(tc, "db_a@f1.example", "DB A", "DB Firm A")
    firm_b = _register_user(tc, "db_b@f2.example", "DB B", "DB Firm B")
    headers_a = {"Authorization": f"Bearer {firm_a['access_token']}"}
    headers_b = {"Authorization": f"Bearer {firm_b['access_token']}"}
    prep_a = _provision_role(tc, headers_a, "db_prep_a@f1.example", "DB Prep A", "Associate / Preparer")

    client_a = tc.post(
        "/api/clients",
        headers=headers_a,
        json={"name": "A1", "business_name": "A1 Ltd", "contact_email": "a1@test.example"},
    ).json()
    client_a2 = tc.post(
        "/api/clients",
        headers=headers_a,
        json={"name": "A2", "business_name": "A2 Ltd", "contact_email": "a2@test.example"},
    ).json()
    client_b = tc.post(
        "/api/clients",
        headers=headers_b,
        json={"name": "B1", "business_name": "B1 Ltd", "contact_email": "b1@test.example"},
    ).json()

    run_a = tc.post(
        "/api/reconciliations",
        headers=prep_a,
        json={"client_id": client_a["id"], "period_label": "Nov 2026"},
    ).json()
    bank_bytes, _ = _make_sample_files()
    doc_a = tc.post(
        f"/api/reconciliations/{run_a['id']}/upload",
        headers=prep_a,
        data={"source_type": "bank"},
        files={"file": ("bank.csv", bank_bytes, "text/csv")},
    ).json()

    # 1. Child ReconciliationRun in Firm B cannot reference Client in Firm A
    db = SessionLocal()
    try:
        bad_run = ReconciliationRun(
            firm_id=firm_b["user"]["firm_id"],
            run_code="REC-BAD-1",
            client_id=client_a["id"],
            period_label="Bad",
            created_by="Tester",
        )
        db.add(bad_run)
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()
        db.close()

    # 2. ReconciliationRun for Client B cannot attach UploadedDocument belonging to Firm A / Client A
    db = SessionLocal()
    try:
        bad_doc_run = ReconciliationRun(
            firm_id=firm_b["user"]["firm_id"],
            run_code="REC-BAD-2",
            client_id=client_b["id"],
            bank_doc_id=doc_a["id"],
            period_label="Bad Doc",
            created_by="Tester",
        )
        db.add(bad_doc_run)
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()
        db.close()

    # 3. Even within Firm A, ReconciliationRun for Client A2 cannot attach UploadedDocument of Client A1
    db = SessionLocal()
    try:
        cross_client_run = ReconciliationRun(
            firm_id=firm_a["user"]["firm_id"],
            run_code="REC-BAD-3",
            client_id=client_a2["id"],
            bank_doc_id=doc_a["id"],
            period_label="Cross Client",
            created_by="Tester",
        )
        db.add(cross_client_run)
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()
        db.close()

    # 4. TransactionRecord & AuditEvent cannot point across firms
    db = SessionLocal()
    try:
        bad_txn = TransactionRecord(
            firm_id=firm_b["user"]["firm_id"],
            run_id=run_a["id"],
            client_id=client_a["id"],
            source_type="bank",
            row_number=1,
            source_row_id="BNK-0001",
            txn_date="2026-11-01",
            description="Cross-tenant txn",
            signed_amount=10.00,
        )
        db.add(bad_txn)
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()
        db.close()

    db = SessionLocal()
    try:
        bad_audit = AuditEvent(
            firm_id=firm_b["user"]["firm_id"],
            client_id=client_a["id"],
            actor_name="Attacker",
            actor_email="evil@firmb.test",
            action="TAMPER",
            entity_type="client",
            entity_id="CL-101",
        )
        db.add(bad_audit)
        with pytest.raises(IntegrityError):
            db.flush()
    finally:
        db.rollback()
        db.close()
