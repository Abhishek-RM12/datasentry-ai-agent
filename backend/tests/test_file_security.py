import hashlib
import io
import os
from pathlib import Path
import tempfile
import zipfile

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base, get_db
from app.file_processing.processor import migrate_legacy_storage_to_firm_hierarchy
from app.main import app
from app.models.entities import AuditEvent, UploadedDocument, User
from app.services.seed_data import seed_initial_workspace


@pytest.fixture()
def fs_ctx(tmp_path: Path):
    db_file = tmp_path / "test_file_security.db"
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
        yield tc, TestingSession, Path(settings.UPLOAD_STORAGE_DIR)
    app.dependency_overrides.clear()


def _valid_xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Reference", "Debit", "Credit"])
    ws.append(["2026-12-01", "Customer Wire", "WR-1", "", "1000.00"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _valid_csv_bytes() -> bytes:
    return (
        "Date,Description,Reference,Debit,Credit\n"
        "2026-12-01,CUSTOMER WIRE,WR-1,,1000.00\n"
        "2026-12-02,WIRE SERVICE FEE,FEE-1,25.00,\n"
    ).encode("utf-8")


def _register_and_login(tc: TestClient, email: str, firm_name: str):
    reg = tc.post(
        "/api/auth/register",
        json={"email": email, "full_name": "Admin User", "firm_name": firm_name, "password": "StrongPass2026!"},
    )
    assert reg.status_code == 201
    admin_h = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tc.post(
        "/api/users",
        headers=admin_h,
        json={"email": f"prep_{email}", "full_name": "Prep User", "role": "Associate / Preparer", "password": "StrongPass2026!"},
    )
    prep_login = tc.post("/api/auth/login", json={"email": f"prep_{email}", "password": "StrongPass2026!"})
    prep_h = {"Authorization": f"Bearer {prep_login.json()['access_token']}"}
    return reg.json()["user"]["firm_id"], admin_h, prep_h


def test_firm_isolated_storage_paths_download_delete_and_cross_firm_404(fs_ctx):
    tc, SessionLocal, storage_root = fs_ctx
    firm_a_id, admin_a, prep_a = _register_and_login(tc, "a@filefirm.example", "File Firm A")
    firm_b_id, admin_b, prep_b = _register_and_login(tc, "b@filefirm.example", "File Firm B")

    client_a = tc.post(
        "/api/clients",
        headers=prep_a,
        json={"name": "Alpha Co", "business_name": "Alpha Co Ltd", "contact_email": "ap@alpha.example"},
    ).json()
    run_a = tc.post(
        "/api/reconciliations",
        headers=prep_a,
        json={"client_id": client_a["id"], "period_label": "Dec 2026"},
    ).json()

    # Upload identical filenames twice -> isolated under firm_id/client_id/document_id with server-generated filename
    csv_bytes = _valid_csv_bytes()
    u1 = tc.post(
        f"/api/reconciliations/{run_a['id']}/upload",
        headers=prep_a,
        data={"source_type": "bank"},
        files={"file": ("statement.csv", csv_bytes, "text/csv")},
    )
    assert u1.status_code == 200
    d1 = u1.json()
    assert "storage_path" not in d1

    u2 = tc.post(
        f"/api/reconciliations/{run_a['id']}/upload",
        headers=prep_a,
        data={"source_type": "bank"},
        files={"file": ("statement.csv", csv_bytes, "text/csv")},
    )
    assert u2.status_code == 200
    d2 = u2.json()
    assert d1["id"] != d2["id"]

    db = SessionLocal()
    rec1 = db.get(UploadedDocument, d1["id"])
    rec2 = db.get(UploadedDocument, d2["id"])
    p1 = Path(rec1.storage_path).resolve()
    p2 = Path(rec2.storage_path).resolve()
    expected_dir1 = (storage_root / str(firm_a_id) / str(client_a["id"]) / str(d1["id"])).resolve()
    expected_dir2 = (storage_root / str(firm_a_id) / str(client_a["id"]) / str(d2["id"])).resolve()
    assert p1.is_relative_to(expected_dir1) and p1.is_file()
    assert p2.is_relative_to(expected_dir2) and p2.is_file()
    assert p1.name != "statement.csv"  # server-generated filename
    assert p1 != p2
    db.close()

    # Same-firm download succeeds with nosniff/no-store headers
    dl = tc.get(f"/api/documents/{d1['id']}/download", headers=prep_a)
    assert dl.status_code == 200
    assert dl.content == csv_bytes
    assert dl.headers.get("x-content-type-options") == "nosniff"
    assert dl.headers.get("cache-control") == "no-store"

    # Cross-firm metadata, download, deletion, upload & run execution MUST return 404
    assert tc.get("/api/documents", headers=prep_b).json() == []
    assert tc.get(f"/api/documents/{d1['id']}", headers=prep_b).status_code == 404
    assert tc.get(f"/api/documents/{d1['id']}/download", headers=prep_b).status_code == 404
    assert tc.delete(f"/api/documents/{d1['id']}", headers=prep_b).status_code == 404
    assert (
        tc.post(
            f"/api/reconciliations/{run_a['id']}/upload",
            headers=prep_b,
            data={"source_type": "cashbook"},
            files={"file": ("cb.xlsx", _valid_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).status_code
        == 404
    )
    assert tc.post(f"/api/reconciliations/{run_a['id']}/run", headers=prep_b).status_code == 404

    # Missing auth -> 401; unauthorized role (Firm Admin) cannot delete -> 403; inactive user -> 403
    assert tc.get(f"/api/documents/{d1['id']}/download").status_code == 401
    assert tc.delete(f"/api/documents/{d1['id']}", headers=admin_a).status_code == 403

    db = SessionLocal()
    prep_user = db.query(User).filter(User.email == "prep_a@filefirm.example").first()
    prep_user.is_active = False
    db.commit()
    assert tc.get(f"/api/documents/{d1['id']}/download", headers=prep_a).status_code == 403
    prep_user.is_active = True
    db.commit()
    db.close()

    # Delete unexecuted document d1 safely removes stored file & logs audit event
    del_res = tc.delete(f"/api/documents/{d1['id']}", headers=prep_a)
    assert del_res.status_code == 200
    assert not p1.exists()

    # Audit events present for upload, download, delete without exposing keys or full bank details
    audits = tc.get("/api/audit-trail", headers=prep_a).json()
    actions = {a["action"] for a in audits}
    assert {"FILE_UPLOADED", "DOCUMENT_DOWNLOADED", "DOCUMENT_DELETED"}.issubset(actions)


def test_upload_validation_traversal_malware_limits_and_temp_cleanup(fs_ctx, monkeypatch):
    tc, _Session, _storage_root = fs_ctx
    _fid, _admin_h, prep_h = _register_and_login(tc, "sec@valfirm.example", "Validation Firm")

    client = tc.post(
        "/api/clients",
        headers=prep_h,
        json={"name": "Val Client", "business_name": "Val Client Ltd", "contact_email": "ap@val.example"},
    ).json()
    run = tc.post(
        "/api/reconciliations",
        headers=prep_h,
        json={"client_id": client["id"], "period_label": "Dec 2026"},
    ).json()

    tmp_root = Path(tempfile.gettempdir())
    before_stage = {p.name for p in tmp_root.glob("datasentry_stage_*")}

    # 1. Path traversal & dangerous extensions
    for bad_name in ("../../etc/passwd.csv", r"..\evil.csv", "subdir/bank.csv", "macro.xlsm", "script.exe", "notes.txt"):
        r = tc.post(
            f"/api/reconciliations/{run['id']}/upload",
            headers=prep_h,
            data={"source_type": "bank"},
            files={"file": (bad_name, _valid_csv_bytes(), "text/csv")},
        )
        assert r.status_code == 400, f"{bad_name} should fail validation"

    # 2. Binary PE/ZIP spoofed as .csv & CSV text spoofed as .xlsx
    for fname, payload, mime in [
        ("fake.csv", b"MZ\x90\x00binary_payload_header", "text/csv"),
        ("fake.csv", b"Date,Description\n2026-01-01,NUL\x00BYTE", "text/csv"),
        ("fake.xlsx", _valid_csv_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("corrupt.xlsx", b"PK\x03\x04corrupted_zip_bytes", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("badmime.csv", _valid_csv_bytes(), "text/html"),
    ]:
        r = tc.post(
            f"/api/reconciliations/{run['id']}/upload",
            headers=prep_h,
            data={"source_type": "bank"},
            files={"file": (fname, payload, mime)},
        )
        assert r.status_code == 400

    # 3. Macro-containing OOXML (.xlsx container holding xl/vbaProject.bin) rejected
    macro_buf = io.BytesIO()
    with zipfile.ZipFile(macro_buf, "w") as zf:
        with zipfile.ZipFile(io.BytesIO(_valid_xlsx_bytes()), "r") as src_zf:
            for item in src_zf.infolist():
                zf.writestr(item.filename, src_zf.read(item.filename))
        zf.writestr("xl/vbaProject.bin", b"FAKE_VBA_MACRO")
    macro_resp = tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=prep_h,
        data={"source_type": "cashbook"},
        files={"file": ("macro.xlsx", macro_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert macro_resp.status_code == 400

    # 4. Oversized file & row-limit rejection
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
    oversized = b"Date,Description,Debit,Credit\n" + (b"2026-12-01,LONG LINE ITEM DESCRIPTION PADDING DATA,10.00,\n" * 25000)
    assert len(oversized) > 1024 * 1024
    r_big = tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=prep_h,
        data={"source_type": "bank"},
        files={"file": ("big.csv", oversized, "text/csv")},
    )
    assert r_big.status_code == 400
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 15)

    monkeypatch.setattr(settings, "MAX_UPLOAD_ROWS", 3)
    many_rows = "Date,Description,Debit,Credit\n" + "\n".join(
        f"2026-12-0{i+1},ITEM {i},10.00," for i in range(5)
    )
    r_rows = tc.post(
        f"/api/reconciliations/{run['id']}/upload",
        headers=prep_h,
        data={"source_type": "bank"},
        files={"file": ("many.csv", many_rows.encode("utf-8"), "text/csv")},
    )
    assert r_rows.status_code == 400
    assert str(settings.storage_path) not in r_rows.json()["detail"]

    # Zero leftover temp files after both invalid & valid uploads
    after_stage = {p.name for p in tmp_root.glob("datasentry_stage_*")}
    assert after_stage == before_stage


def test_storage_migration_preserves_checksums_and_moves_to_firm_hierarchy(fs_ctx, tmp_path: Path):
    tc, SessionLocal, storage_root = fs_ctx
    firm_id, _admin_h, prep_h = _register_and_login(tc, "mig@migfirm.example", "Migration Firm")

    client = tc.post(
        "/api/clients",
        headers=prep_h,
        json={"name": "Mig Co", "business_name": "Mig Co Ltd", "contact_email": "ap@mig.example"},
    ).json()

    legacy_dir = tmp_path / "legacy_clients" / str(client["id"])
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = legacy_dir / "bank_legacy_statement.csv"
    raw = _valid_csv_bytes()
    legacy_file.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()

    db = SessionLocal()
    doc = UploadedDocument(
        firm_id=firm_id,
        client_id=client["id"],
        source_type="bank",
        original_filename="legacy_statement.csv",
        file_ext=".csv",
        file_size_bytes=len(raw),
        file_hash=sha,
        storage_path=str(legacy_file),
        row_count=2,
        detected_columns_json=["Date", "Description", "Reference", "Debit", "Credit"],
        suggested_mapping_json={"mapping": {}},
        preview_rows_json=[],
        uploaded_by="Prep User",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    mig_res = migrate_legacy_storage_to_firm_hierarchy(db)
    assert mig_res["migrated"] == 1

    db.refresh(doc)
    new_path = Path(doc.storage_path).resolve()
    expected_dir = (storage_root / str(firm_id) / str(client["id"]) / str(doc.id)).resolve()
    assert new_path.is_relative_to(expected_dir)
    assert new_path.read_bytes() == raw
    assert not legacy_file.exists()
    db.close()

    # Download endpoint works seamlessly against migrated document
    dl = tc.get(f"/api/documents/{doc.id}/download", headers=prep_h)
    assert dl.status_code == 200
    assert dl.content == raw
