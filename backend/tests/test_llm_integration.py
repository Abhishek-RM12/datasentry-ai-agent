import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents import llm_service
from app.agents.llm_service import investigate_with_llm_or_demo, llm_diagnostics
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.entities import AuditEvent, DiscrepancyException, ReconciliationRun, TransactionRecord
from app.services.seed_data import seed_initial_workspace


SAMPLE_CONTEXT = {
    "category": "amount_mismatch",
    "expected_amount": 12595.0,
    "actual_amount": 12450.0,
    "difference_amount": 145.0,
    "date_diff_days": 0,
    "bank_row_id": "BNK-0009",
    "bank_date": "2026-11-09",
    "bank_description": "WIRE IN - APEX FREIGHT FORWARDERS",
    "bank_reference": "WR-88412",
    "cashbook_row_id": "CB-0008",
    "cashbook_date": "2026-11-09",
    "cashbook_description": "Apex Freight Forwarders Wire Settlement",
    "cashbook_reference": "WR-88412",
}


class _FakeResp:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _reset_llm_state(monkeypatch):
    llm_diagnostics.reset()
    monkeypatch.setattr(settings, "LLM_PROVIDER", "none")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_MODEL", "")
    yield
    llm_diagnostics.reset()


@pytest.fixture()
def api_client(tmp_path: Path):
    db_file = tmp_path / "test_llm.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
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


def _auth_headers(tc: TestClient) -> dict[str, str]:
    resp = tc.post("/api/auth/login", json={"email": "arjun.mehta@apexca.demo", "password": "DemoCA2026!"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _enable_gemini(monkeypatch, model: str = "gemini-3.5-flash-lite", key: str = "AIzaFakeSecretKey999"):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "LLM_API_KEY", key)
    monkeypatch.setattr(settings, "LLM_MODEL", model)


# 1. Gemini successful response + header auth (not URL key leak)
def test_gemini_successful_response(monkeypatch):
    _enable_gemini(monkeypatch)
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        return _FakeResp(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"possible_explanation": "Intermediary SWIFT wire fee deducted $145 before credit.", "confidence_label": "High", "confidence_score": 92, "recommended_action": "Record $145 bank charge adjustment.", "additional_evidence": ["Matches WR-88412 on 2026-11-09"]}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT, correlation_id="trace-ok-1")

    assert "key=" not in captured["url"]
    assert "gemini-3.5-flash-lite:generateContent" in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "AIzaFakeSecretKey999"
    assert res["explanation_source"] == "llm_gemini:gemini-3.5-flash-lite"
    assert res["confidence_label"] == "High"
    assert res["confidence_score"] == 92
    snap = llm_diagnostics.snapshot()
    assert snap["status"] == "connected"
    assert snap["provider_contacted"] is True
    assert snap["valid_response_received"] is True


# 2. Invalid API key -> observable auth_error + secret never exposed
def test_gemini_invalid_api_key(monkeypatch):
    secret = "AIzaSuperSecretNeverExpose123"
    _enable_gemini(monkeypatch, key=secret)

    def fake_post(url, headers=None, json=None, timeout=None):
        return _FakeResp(403, text=f"API key not valid for {secret}")

    monkeypatch.setattr(httpx, "post", fake_post)
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT)

    assert res["explanation_source"] == "deterministic_fallback"
    assert res["fallback_error_category"] == "auth_error"
    assert secret not in (res["fallback_error_message"] or "")
    snap = llm_diagnostics.snapshot()
    assert snap["status"] == "failed"
    assert snap["last_error_category"] == "auth_error"
    assert secret not in (snap["safe_error_message"] or "")


# 3. Unsupported model -> unsupported_model + deterministic_fallback
def test_gemini_unsupported_model(monkeypatch):
    _enable_gemini(monkeypatch, model="gemini-nonexistent-99")

    def fake_post(url, headers=None, json=None, timeout=None):
        return _FakeResp(404, text="models/gemini-nonexistent-99 is not found")

    monkeypatch.setattr(httpx, "post", fake_post)
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT)

    assert res["explanation_source"] == "deterministic_fallback"
    assert res["fallback_error_category"] == "unsupported_model"
    assert llm_diagnostics.snapshot()["last_error_category"] == "unsupported_model"


# 4. Rate-limit response -> rate_limit + deterministic_fallback
def test_gemini_rate_limit(monkeypatch):
    _enable_gemini(monkeypatch)

    def fake_post(url, headers=None, json=None, timeout=None):
        return _FakeResp(429, text="RESOURCE_EXHAUSTED: Quota exceeded")

    monkeypatch.setattr(httpx, "post", fake_post)
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT)

    assert res["explanation_source"] == "deterministic_fallback"
    assert res["fallback_error_category"] == "rate_limit"


# 5. Malformed JSON + invalid schema values -> rejected & fallback
@pytest.mark.parametrize(
    "bad_text,expected_cat",
    [
        ("{not valid json", "invalid_json"),
        ('{"possible_explanation": "Valid text", "confidence_label": "Ultra", "confidence_score": 80, "recommended_action": "Adjust fee"}', "validation_error"),
        ('{"possible_explanation": "Valid text", "confidence_label": "High", "confidence_score": 150, "recommended_action": "Adjust fee"}', "validation_error"),
        ('{"possible_explanation": "Valid text", "confidence_label": "High", "confidence_score": true, "recommended_action": "Adjust fee"}', "validation_error"),
        ('{"possible_explanation": "Only one field"}', "validation_error"),
    ],
)
def test_gemini_malformed_json_and_validation(monkeypatch, bad_text, expected_cat):
    _enable_gemini(monkeypatch)

    def fake_post(url, headers=None, json=None, timeout=None):
        return _FakeResp(200, {"candidates": [{"content": {"parts": [{"text": bad_text}]}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT)

    assert res["explanation_source"] == "deterministic_fallback"
    assert res["fallback_error_category"] == expected_cat
    assert llm_diagnostics.snapshot()["valid_response_received"] is False


# 6. Network timeout -> timeout + deterministic_fallback
def test_gemini_network_timeout(monkeypatch):
    _enable_gemini(monkeypatch)

    def fake_post(url, headers=None, json=None, timeout=None):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "post", fake_post)
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT)

    assert res["explanation_source"] == "deterministic_fallback"
    assert res["fallback_error_category"] == "timeout"
    assert llm_diagnostics.snapshot()["provider_contacted"] is False


# 7 & 8. Deterministic demo mode & explicit source labeling
def test_deterministic_demo_labeling():
    res = investigate_with_llm_or_demo(SAMPLE_CONTEXT)
    assert res["explanation_source"] == "deterministic_demo"
    snap = llm_diagnostics.snapshot()
    assert snap["status"] == "not_configured"
    assert snap["api_key_configured"] is False


# 9, 10, 11, 12. Auth protection, zero side effects on connectivity test, orchestration invokes Gemini, amounts untouched
def test_diagnostic_endpoint_and_orchestration_integration(api_client, monkeypatch):
    tc, SessionLocal = api_client

    # 11. Authentication protection on diagnostic endpoints
    assert tc.get("/api/diagnostics/llm-status").status_code == 401
    assert tc.post("/api/diagnostics/llm-test").status_code == 401

    headers = _auth_headers(tc)
    _enable_gemini(monkeypatch, model="gemini-3.5-flash-lite", key="AIzaTestIntegrationKey")

    # Record baseline counts before connectivity test
    db = SessionLocal()
    base_txns = db.query(TransactionRecord).count()
    base_runs = db.query(ReconciliationRun).count()
    base_audits = db.query(AuditEvent).count()
    db.close()

    call_log = []

    def fake_post(url, headers=None, json=None, timeout=None):
        call_log.append(url)
        prompt_text = json["contents"][0]["parts"][0]["text"]
        if "GEMINI API WORKING" in prompt_text:
            return _FakeResp(200, {"candidates": [{"content": {"parts": [{"text": "GEMINI API WORKING"}]}}]})
        return _FakeResp(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"possible_explanation": "Bank charged $25 wire fee and credited net amount.", "confidence_label": "High", "confidence_score": 91, "recommended_action": "Post $25 bank charge entry after partner sign-off.", "additional_evidence": ["Verified by mocked Gemini"]}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    # 10. Connectivity test returns preview without modifying financial data or audit events
    probe = tc.post("/api/diagnostics/llm-test", headers=headers)
    assert probe.status_code == 200
    pdata = probe.json()
    assert pdata["success"] is True
    assert pdata["provider"] == "gemini"
    assert pdata["model"] == "gemini-3.5-flash-lite"
    assert "GEMINI API WORKING" in pdata["response_preview"]
    assert "AIzaTestIntegrationKey" not in json.dumps(pdata)

    db = SessionLocal()
    assert db.query(TransactionRecord).count() == base_txns
    assert db.query(ReconciliationRun).count() == base_runs
    assert db.query(AuditEvent).count() == base_audits
    db.close()

    # 12. Full reconciliation orchestration calls Gemini & preserves deterministic amounts & human gate
    client_res = tc.post(
        "/api/clients",
        headers=headers,
        json={
            "name": "Gemini Trace Corp",
            "business_name": "Gemini Trace Corp",
            "contact_email": "ops@geminitrace.demo",
            "financial_year": "FY 2025-26",
            "currency": "USD",
        },
    ).json()
    run = tc.post(
        "/api/reconciliations",
        headers=headers,
        json={"client_id": client_res["id"], "reconciliation_type": "bank_vs_cashbook", "period_label": "Dec 2026"},
    ).json()

    bank_csv = (
        "Txn Date,Narration,Ref,Debit,Credit\n"
        "2026-12-05,WIRE IN ACME CORP,WR-900,,975.00\n"
    ).encode("utf-8")
    tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=headers,
        data={"source_type": "bank"},
        files={"file": ("b.csv", bank_csv, "text/csv")},
    )
    wb = Workbook()
    ws = wb.active
    ws.append(["Voucher Date", "Particulars", "Vch No", "Debit", "Credit"])
    ws.append(["2026-12-05", "Acme Corp Wire Receipt", "WR-900", "", "1000.00"])
    buf = io.BytesIO()
    wb.save(buf)
    tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=headers,
        data={"source_type": "cashbook"},
        files={"file": ("c.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    run_resp = tc.post(f"/api/reconciliations/{run['id']}/run", headers=headers)
    assert run_resp.status_code == 200
    detail = run_resp.json()
    assert len(detail["exceptions"]) == 1
    exc = detail["exceptions"][0]
    assert exc["explanation_source"] == "llm_gemini:gemini-3.5-flash-lite"
    # 9. Deterministic monetary amounts untouched
    assert exc["expected_amount"] == "1000.00"
    assert exc["actual_amount"] == "975.00"
    assert exc["difference_amount"] == "25.00"
    # Human approval never bypassed
    assert exc["status"] == "Open"
    assert detail["run"]["status"] != "Completed"

    # Single-exception re-investigate path also invokes Gemini
    reinv = tc.post(f"/api/exceptions/{exc['id']}/investigate", headers=headers)
    assert reinv.status_code == 200
    assert reinv.json()["trace"]["explanation_source"] == "llm_gemini:gemini-3.5-flash-lite"
    assert len(call_log) >= 3
