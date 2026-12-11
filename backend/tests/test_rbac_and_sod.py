import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.rbac import (
    ROLE_ADMIN,
    ROLE_APPLIER,
    ROLE_APPROVER,
    ROLE_PREPARER,
    ROLE_VERIFIER,
    normalize_role,
)
from app.main import app
from app.models.entities import FirmSettings, User
from app.services.seed_data import seed_initial_workspace


@pytest.fixture()
def rbac_ctx(tmp_path: Path):
    db_file = tmp_path / "test_rbac.db"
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


def _login(tc: TestClient, email: str, password: str = "StrongPass2026!") -> dict[str, str]:
    resp = tc.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _register_firm_admin(tc: TestClient, email: str, firm_name: str, requested_role: str = ROLE_VERIFIER) -> dict:
    resp = tc.post(
        "/api/auth/register",
        json={
            "email": email,
            "full_name": "Admin User",
            "firm_name": firm_name,
            "role": requested_role,
            "password": "StrongPass2026!",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_firm_user(tc: TestClient, admin_headers: dict[str, str], email: str, name: str, role: str) -> dict:
    resp = tc.post(
        "/api/users",
        headers=admin_headers,
        json={"email": email, "full_name": name, "role": role, "password": "StrongPass2026!"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _sample_bank_cb() -> tuple[bytes, bytes]:
    bank_csv = (
        "Date,Description,Reference,Debit,Credit\n"
        "2026-11-01,WIRE IN ALPHA,REF-1,,2000.00\n"
        "2026-11-02,WIRE SERVICE FEE,FEE-1,50.00,\n"
    ).encode("utf-8")
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit"])
    ws.append(["2026-11-01", "Alpha Receipt", "REF-1", "", "2000.00"])
    buf = io.BytesIO()
    wb.save(buf)
    return bank_csv, buf.getvalue()


def _setup_run_with_exception(tc: TestClient, headers: dict[str, str]) -> tuple[dict, dict, int]:
    client = tc.post(
        "/api/clients",
        headers=headers,
        json={"name": "RBAC Client", "business_name": "RBAC Client Corp", "contact_email": "ap@rbac.example"},
    ).json()
    run = tc.post(
        "/api/reconciliations",
        headers=headers,
        json={"client_id": client["id"], "period_label": "Nov 2026"},
    ).json()
    b_bytes, cb_bytes = _sample_bank_cb()
    assert (
        tc.post(
            f"/api/reconciliations/{run['id']}/upload",
            headers=headers,
            data={"source_type": "bank"},
            files={"file": ("b.csv", b_bytes, "text/csv")},
        ).status_code
        == 200
    )
    assert (
        tc.post(
            f"/api/reconciliations/{run['id']}/upload",
            headers=headers,
            data={"source_type": "cashbook"},
            files={"file": ("c.xlsx", cb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).status_code
        == 200
    )
    detail = tc.post(f"/api/reconciliations/{run['id']}/run", headers=headers).json()
    return client, run, detail["exceptions"][0]["id"]


def test_registration_forces_firm_admin_and_normalizes_legacy_roles(rbac_ctx):
    tc, _Session = rbac_ctx
    reg = _register_firm_admin(tc, "owner@firmalpha.example", "Firm Alpha", requested_role="Approver")
    # Self-registration MUST assign Firm Administrator and ignore client-requested role
    assert reg["user"]["role"] == ROLE_ADMIN
    assert normalize_role("Senior Audit Associate") == ROLE_PREPARER
    assert normalize_role("Staff Accountant") == ROLE_PREPARER


def test_role_permission_matrix_and_401_403(rbac_ctx):
    tc, _Session = rbac_ctx
    # Unauthenticated -> 401
    assert tc.get("/api/users").status_code == 401
    assert tc.get("/api/clients").status_code == 401

    reg = _register_firm_admin(tc, "admin@rbacfirm.example", "RBAC Practice LLP")
    admin_h = {"Authorization": f"Bearer {reg['access_token']}"}

    _create_firm_user(tc, admin_h, "prep@rbacfirm.example", "Prep User", ROLE_PREPARER)
    _create_firm_user(tc, admin_h, "app@rbacfirm.example", "App User", ROLE_APPROVER)
    _create_firm_user(tc, admin_h, "applier@rbacfirm.example", "Applier User", ROLE_APPLIER)
    _create_firm_user(tc, admin_h, "ver@rbacfirm.example", "Ver User", ROLE_VERIFIER)

    prep_h = _login(tc, "prep@rbacfirm.example")
    approver_h = _login(tc, "app@rbacfirm.example")
    applier_h = _login(tc, "applier@rbacfirm.example")
    verifier_h = _login(tc, "ver@rbacfirm.example")

    # Non-admins cannot manage users or firm settings -> 403
    for non_admin in (prep_h, approver_h, applier_h, verifier_h):
        assert tc.get("/api/users", headers=non_admin).status_code == 403
        assert tc.put("/api/settings", headers=non_admin, json={"date_drift_window_days": 2}).status_code == 403

    # Preparer creates client, run, uploads, executes pipeline
    client, run, exc_id = _setup_run_with_exception(tc, prep_h)

    # Preparer CANNOT approve, apply, or verify -> 403
    assert tc.post(f"/api/exceptions/{exc_id}/decision", headers=prep_h, json={"decision": "approved", "comment": "x"}).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/apply-correction", headers=prep_h).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/verify", headers=prep_h).status_code == 403

    # Firm Administrator does NOT automatically get financial approve/apply/verify or run-creation permissions -> 403
    assert tc.post("/api/reconciliations", headers=admin_h, json={"client_id": client["id"], "period_label": "Dec 2026"}).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/decision", headers=admin_h, json={"decision": "approved", "comment": "x"}).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/apply-correction", headers=admin_h).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/verify", headers=admin_h).status_code == 403

    # Applier & Verifier cannot prepare runs or approve exceptions -> 403
    assert tc.post("/api/reconciliations", headers=applier_h, json={"client_id": client["id"], "period_label": "Dec 2026"}).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/decision", headers=applier_h, json={"decision": "approved", "comment": "x"}).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/decision", headers=verifier_h, json={"decision": "approved", "comment": "x"}).status_code == 403

    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=approver_h).json()}
    fee_treatment = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $50 bank service fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "50.00", "credit_amount": "0.00"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "50.00"},
        ],
    }

    # Approver approves -> Applier and Verifier cannot run wrong stage; Verifier/Approver cannot apply -> 403
    assert tc.post(f"/api/exceptions/{exc_id}/decision", headers=approver_h, json={"decision": "approved", "comment": "ok", "accounting_treatment": fee_treatment}).status_code == 200
    assert tc.post(f"/api/exceptions/{exc_id}/apply-correction", headers=approver_h).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/apply-correction", headers=verifier_h).status_code == 403

    # Applier applies -> Approver/Applier cannot verify -> 403
    assert tc.post(f"/api/exceptions/{exc_id}/apply-correction", headers=applier_h).status_code == 200
    assert tc.post(f"/api/exceptions/{exc_id}/verify", headers=applier_h).status_code == 403
    assert tc.post(f"/api/exceptions/{exc_id}/verify", headers=approver_h).status_code == 403

    # Verifier verifies -> 200
    ver_res = tc.post(f"/api/exceptions/{exc_id}/verify", headers=verifier_h, json={"decision": "approved", "comment": "verified"})
    assert ver_res.status_code == 200

    # Audit events include actor_user_id and actor_role
    audits = tc.get(f"/api/audit-trail?run_id={run['id']}", headers=admin_h).json()
    by_action = {a["action"]: a for a in audits}
    assert by_action["EXCEPTION_APPROVED"]["actor_role"] == ROLE_APPROVER
    assert by_action["EXCEPTION_APPROVED"]["actor_user_id"] is not None
    assert by_action["CORRECTION_APPLIED"]["actor_role"] == ROLE_APPLIER
    assert by_action["CORRECTION_VERIFIED"]["actor_role"] == ROLE_VERIFIER


def test_segregation_of_duties_self_approval_and_same_user_apply_verify(rbac_ctx):
    tc, SessionLocal = rbac_ctx
    reg = _register_firm_admin(tc, "admin@sodfirm.example", "SoD Firm LLP")
    admin_h = {"Authorization": f"Bearer {reg['access_token']}"}
    user = _create_firm_user(tc, admin_h, "dual@sodfirm.example", "Dual User", ROLE_PREPARER)
    dual_h = _login(tc, "dual@sodfirm.example")

    _client, _run, exc_id = _setup_run_with_exception(tc, dual_h)

    accts = {a["code"]: a["id"] for a in tc.get("/api/accounts", headers=dual_h).json()}
    fee_treatment = {
        "treatment_mode": "journal_entry",
        "description": "Confirm $50 bank fee",
        "assumptions_acknowledged": True,
        "lines": [
            {"account_head_id": accts["6410"], "debit_amount": "50.00", "credit_amount": "0.00"},
            {"account_head_id": accts["1010"], "debit_amount": "0.00", "credit_amount": "50.00"},
        ],
    }

    # Admin updates Dual User's role to Approver (with SoD enabled): still cannot approve own run -> 403
    assert tc.put(f"/api/users/{user['id']}/role", headers=admin_h, json={"role": ROLE_APPROVER}).status_code == 200
    self_approve = tc.post(
        f"/api/exceptions/{exc_id}/decision",
        headers=dual_h,
        json={"decision": "approved", "comment": "trying self approval", "accounting_treatment": fee_treatment},
    )
    assert self_approve.status_code == 403
    assert "Segregation of Duties" in self_approve.json()["detail"]

    # Independent Approver approves
    _create_firm_user(tc, admin_h, "indep_app@sodfirm.example", "Indep Approver", ROLE_APPROVER)
    indep_h = _login(tc, "indep_app@sodfirm.example")
    assert tc.post(f"/api/exceptions/{exc_id}/decision", headers=indep_h, json={"decision": "approved", "comment": "indep ok", "accounting_treatment": fee_treatment}).status_code == 200

    # Dual User switched to Correction Applier applies correction
    assert tc.put(f"/api/users/{user['id']}/role", headers=admin_h, json={"role": ROLE_APPLIER}).status_code == 200
    assert tc.post(f"/api/exceptions/{exc_id}/apply-correction", headers=dual_h).status_code == 200

    # Even if Admin promotes Dual User to Verifier, same-user apply/verify SoD MUST block verification -> 403!
    assert tc.put(f"/api/users/{user['id']}/role", headers=admin_h, json={"role": ROLE_VERIFIER}).status_code == 200
    same_verify = tc.post(f"/api/exceptions/{exc_id}/verify", headers=dual_h)
    assert same_verify.status_code == 403
    assert "cannot verify" in same_verify.json()["detail"].lower()

    # Configurable SoD check: when Firm Admin sets prevent_self_approval=False, preparer self-approval is permitted for a new run
    _create_firm_user(tc, admin_h, "prep2@sodfirm.example", "Prep 2", ROLE_PREPARER)
    p2_h = _login(tc, "prep2@sodfirm.example")
    _c2, _r2, exc2_id = _setup_run_with_exception(tc, p2_h)
    p2_id = tc.get("/api/auth/me", headers=p2_h).json()["id"]

    assert tc.put("/api/settings", headers=admin_h, json={"prevent_self_approval": False}).status_code == 200
    assert tc.put(f"/api/users/{p2_id}/role", headers=admin_h, json={"role": ROLE_APPROVER}).status_code == 200
    assert tc.post(f"/api/exceptions/{exc2_id}/decision", headers=p2_h, json={"decision": "approved", "comment": "allowed when off", "accounting_treatment": fee_treatment}).status_code == 200


def test_inactive_user_and_cross_firm_admin_isolation(rbac_ctx):
    tc, _Session = rbac_ctx
    reg_a = _register_firm_admin(tc, "admin@firma2.example", "Firm A2")
    reg_b = _register_firm_admin(tc, "admin@firmb2.example", "Firm B2")
    admin_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    admin_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

    u_a = _create_firm_user(tc, admin_a, "staff@firma2.example", "Staff A2", ROLE_PREPARER)
    staff_a_h = _login(tc, "staff@firma2.example")

    # Cross-firm Firm Admin cannot inspect, change role, or deactivate Firm A's user -> 404
    assert [u["id"] for u in tc.get("/api/users", headers=admin_b).json()] == [reg_b["user"]["id"]]
    assert tc.put(f"/api/users/{u_a['id']}/role", headers=admin_b, json={"role": ROLE_APPROVER}).status_code == 404
    assert tc.put(f"/api/users/{u_a['id']}/status", headers=admin_b, json={"is_active": False}).status_code == 404

    # Deactivate Staff A2 -> existing token & re-login are rejected (403)
    deact = tc.put(f"/api/users/{u_a['id']}/status", headers=admin_a, json={"is_active": False})
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    assert tc.get("/api/clients", headers=staff_a_h).status_code == 403
    assert tc.post("/api/clients", headers=staff_a_h, json={"name": "X", "business_name": "X Corp", "contact_email": "x@firma2.example"}).status_code == 403
    assert tc.post("/api/auth/login", json={"email": "staff@firma2.example", "password": "StrongPass2026!"}).status_code == 403

    # Admin cannot deactivate themselves -> 409
    assert tc.put(f"/api/users/{reg_a['user']['id']}/status", headers=admin_a, json={"is_active": False}).status_code == 409


def test_registration_ignores_firm_id_and_prod_blocks_demo_credentials(rbac_ctx, monkeypatch):
    tc, SessionLocal = rbac_ctx

    # Manipulated registration payload attempting to join Demo Firm id=1 as Approver must still provision isolated firm + Admin
    tampered = tc.post(
        "/api/auth/register",
        json={
            "email": "founder@newfirm.example",
            "full_name": "Founder User",
            "firm_name": "New Practice LLC",
            "role": "Approver",
            "firm_id": 1,
            "is_demo": True,
            "password": "StrongPass2026!",
        },
    )
    assert tampered.status_code == 201, tampered.text
    data = tampered.json()
    assert data["user"]["firm_id"] != 1
    assert data["user"]["role"] == ROLE_ADMIN
    assert data["user"]["is_demo"] is False

    # Obtain a valid demo token before toggling production mode
    demo_login = tc.post("/api/auth/login", json={"email": "arjun.mehta@apexca.demo", "password": "DemoCA2026!"})
    assert demo_login.status_code == 200
    demo_h = {"Authorization": f"Bearer {demo_login.json()['access_token']}"}
    demo_run = tc.get("/api/reconciliations", headers=demo_h).json()[0]

    # Switch runtime to production mode -> demo credentials, existing demo tokens, seeding & /load-sample MUST be blocked (403)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "AUTH_MODE", "production")

    prod_demo_login = tc.post("/api/auth/login", json={"email": "arjun.mehta@apexca.demo", "password": "DemoCA2026!"})
    assert prod_demo_login.status_code == 403
    assert tc.get("/api/clients", headers=demo_h).status_code == 403
    assert tc.post(f"/api/reconciliations/{demo_run['id']}/load-sample", headers={"Authorization": f"Bearer {data['access_token']}"}).status_code == 403

    # Registered non-demo user STILL works in production mode with clean tenant isolation
    real_clients = tc.get("/api/clients", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert real_clients.status_code == 200
    assert real_clients.json() == []

    # seed_initial_workspace refuses to seed in production mode
    db = SessionLocal()
    before_users = db.query(User).count()
    seed_initial_workspace(db)
    assert db.query(User).count() == before_users
    db.close()
