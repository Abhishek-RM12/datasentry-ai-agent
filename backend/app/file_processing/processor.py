import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
from typing import Any
import zipfile

from fastapi import HTTPException, UploadFile, status
from openpyxl import load_workbook
import pandas as pd
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import UploadedDocument

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
ALLOWED_MIME_TYPES = {
    ".csv": {
        "",
        "text/csv",
        "application/csv",
        "application/vnd.ms-excel",
        "text/plain",
        "application/octet-stream",
    },
    ".xlsx": {
        "",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
        "application/zip",
    },
}

MAX_UNCOMPRESSED_XLSX_BYTES = 60 * 1024 * 1024  # Zip bomb ceiling (60 MB)

COLUMN_SYNONYMS: dict[str, list[str]] = {
    "transaction_date": [
        "transaction date", "txn date", "date", "value date", "posting date",
        "voucher date", "entry date", "trans date", "book date",
    ],
    "description": [
        "description", "narration", "particulars", "details", "memo",
        "payee", "counterparty", "transaction details", "remarks",
    ],
    "debit": [
        "debit", "withdrawal", "withdrawal amt", "dr", "paid out",
        "debit amount", "debit (inr)", "debit (usd)", "outflow", "payment",
    ],
    "credit": [
        "credit", "deposit", "deposit amt", "cr", "paid in",
        "credit amount", "credit (inr)", "credit (usd)", "inflow", "receipt",
    ],
    "amount": [
        "amount", "net amount", "txn amount", "value", "total", "signed amount",
    ],
    "reference": [
        "reference", "transaction reference", "ref", "ref no", "chq / ref no",
        "cheque no", "chq no", "vch no", "voucher no", "utr", "trace id", "doc no",
    ],
    "balance": [
        "balance", "closing balance", "running balance", "available balance", "bal",
    ],
    "currency": [
        "currency", "ccy", "curr", "iso currency", "currency code",
    ],
}


def _normalize_col_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name).strip().lower()).strip()


def detect_column_mappings(columns: list[str]) -> dict[str, dict[str, Any]]:
    """Heuristically map raw spreadsheet columns to canonical accounting fields."""
    normalized_cols = {_normalize_col_name(c): c for c in columns}
    mapping: dict[str, str | None] = {k: None for k in COLUMN_SYNONYMS}
    confidence: dict[str, str] = {}
    used_cols: set[str] = set()

    for target_field, synonyms in COLUMN_SYNONYMS.items():
        matched_raw = None
        for syn in synonyms:
            syn_norm = _normalize_col_name(syn)
            if syn_norm in normalized_cols and normalized_cols[syn_norm] not in used_cols:
                matched_raw = normalized_cols[syn_norm]
                confidence[target_field] = "auto_detected"
                break
        if not matched_raw:
            for norm_col, raw_col in normalized_cols.items():
                if raw_col in used_cols:
                    continue
                if any(_normalize_col_name(syn) in norm_col for syn in synonyms):
                    matched_raw = raw_col
                    confidence[target_field] = "suggested"
                    break
        if matched_raw:
            mapping[target_field] = matched_raw
            used_cols.add(matched_raw)

    return {"mapping": mapping, "confidence": confidence}


def _sanitize_display_filename(raw_name: str) -> str:
    """Validate uploaded filename against path traversal and control characters."""
    if not raw_name or "\x00" in raw_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

    if ".." in raw_name or "/" in raw_name or "\\" in raw_name or ":" in raw_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename must not contain directory separators or traversal sequences.",
        )

    base = Path(raw_name).name.strip()
    if not base or base in {".", ".."}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing filename.")
    cleaned = re.sub(r"[^a-zA-Z0-9._ \-]+", "_", base).strip()
    return cleaned[:160]


def _validate_binary_signature(raw_bytes: bytes, ext: str, content_type: str) -> None:
    """Verify actual file bytes match declared CSV/XLSX format and block macros or executables."""
    mime_clean = (content_type or "").split(";")[0].strip().lower()
    if mime_clean not in ALLOWED_MIME_TYPES.get(ext, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Content-Type '{mime_clean}' does not match expected {ext.upper()} upload format.",
        )

    if ext == ".xlsx":
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded .xlsx file failed binary ZIP/OOXML signature validation.",
            )
    elif ext == ".csv":
        if raw_bytes.startswith((b"PK\x03\x04", b"%PDF-", b"MZ", b"\x7fELF")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded .csv file contains binary signatures incompatible with CSV text.",
            )
        if b"\x00" in raw_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded .csv file contains invalid binary NUL bytes.",
            )
        try:
            raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                raw_bytes.decode("latin-1")
            except UnicodeDecodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Unable to decode CSV file text encoding.",
                ) from exc


def _validate_xlsx_package(file_path: Path) -> None:
    """Reject corrupted XLSX containers, zip bombs, and macro-enabled payloads."""
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            total_uncompressed = sum(i.file_size for i in infos)
            if total_uncompressed > MAX_UNCOMPRESSED_XLSX_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Spreadsheet exceeds safe uncompressed size limit.",
                )
            names = [i.filename for i in infos]
            lower_names = [n.lower() for n in names]
            if "[content_types].xml" not in lower_names or not any(n.startswith("xl/") for n in lower_names):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded .xlsx file is not a valid OpenXML workbook.",
                )
            for ln in lower_names:
                if ".." in ln or ln.startswith("/") or "vbaproject" in ln or ln.endswith(".bin"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Macro-enabled or unsafe embedded binary workbooks are rejected.",
                    )
    except HTTPException:
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed or corrupted .xlsx archive.",
        ) from exc


def _read_dataframe(file_path: Path, ext: str) -> pd.DataFrame:
    try:
        if ext == ".csv":
            df = pd.read_csv(
                file_path,
                dtype=str,
                keep_default_na=False,
                nrows=settings.MAX_UPLOAD_ROWS + 1,
            )
        elif ext == ".xlsx":
            _validate_xlsx_package(file_path)
            wb = load_workbook(filename=file_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                rows_iter = ws.iter_rows(values_only=True)
                try:
                    header_raw = next(rows_iter)
                except StopIteration:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded workbook contains no header row.",
                    )
                if not header_raw or len(header_raw) > settings.MAX_UPLOAD_COLS:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Spreadsheet exceeds column limit ({settings.MAX_UPLOAD_COLS}).",
                    )
                headers = [str(c).strip() if c is not None else "" for c in header_raw]
                data_rows: list[list[str]] = []
                for idx, row in enumerate(rows_iter, start=1):
                    if idx > settings.MAX_UPLOAD_ROWS:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Spreadsheet exceeds maximum row limit ({settings.MAX_UPLOAD_ROWS}).",
                        )
                    vals = [
                        ("" if cell is None else str(cell))
                        for cell in list(row[: len(headers)])
                    ]
                    if len(vals) < len(headers):
                        vals.extend([""] * (len(headers) - len(vals)))
                    data_rows.append(vals)
                df = pd.DataFrame(data_rows, columns=headers)
            finally:
                wb.close()
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file extension '{ext}'. Only .csv and .xlsx files are accepted.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        # Never leak absolute filesystem paths or traceback details to HTTP callers
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to parse uploaded financial file. Verify the file structure and encoding.",
        ) from exc

    if len(df.columns) > settings.MAX_UPLOAD_COLS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Spreadsheet exceeds column limit ({settings.MAX_UPLOAD_COLS}).",
        )
    if len(df) > settings.MAX_UPLOAD_ROWS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Spreadsheet exceeds maximum row limit ({settings.MAX_UPLOAD_ROWS}).",
        )

    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed:")]]
    df = df.replace(r"^\s*$", "", regex=True)
    df = df[df.apply(lambda r: any(str(v).strip() != "" for v in r), axis=1)]

    if df.empty or len(df.columns) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file contains no valid tabular financial records.",
        )
    return df


async def validate_and_parse_upload(upload: UploadFile) -> dict[str, Any]:
    """
    Validate extension, MIME type, binary signature, size, rows, columns, and tabular schema
    in a temporary staging file that is always deleted after parsing.
    """
    safe_original_name = _sanitize_display_filename(upload.filename or "")
    ext = Path(safe_original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type '{ext}'. Allowed formats: CSV (.csv) and Excel (.xlsx).",
        )

    raw_bytes = await upload.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    _validate_binary_signature(raw_bytes, ext, upload.content_type or "")

    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="datasentry_stage_", suffix=ext)
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw_bytes)
        df = _read_dataframe(tmp_path, ext)
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    columns = list(df.columns)
    detection = detect_column_mappings(columns)
    preview_rows = df.head(6).to_dict(orient="records")
    file_hash = hashlib.sha256(raw_bytes).hexdigest()

    return {
        "original_filename": safe_original_name,
        "file_ext": ext,
        "file_size_bytes": len(raw_bytes),
        "file_hash": file_hash,
        "raw_bytes": raw_bytes,
        "row_count": int(len(df)),
        "detected_columns": columns,
        "suggested_mapping": detection,
        "preview_rows": preview_rows,
    }


def store_document_bytes(
    *,
    firm_id: int,
    client_id: int,
    document_id: int,
    source_type: str,
    ext: str,
    raw_bytes: bytes,
) -> Path:
    """
    Persist uploaded financial bytes strictly inside firm-isolated directory hierarchy:
    storage/{firm_id}/{client_id}/{document_id}/{server_generated_filename}
    """
    root = settings.storage_path.resolve()
    doc_dir = (root / str(int(firm_id)) / str(int(client_id)) / str(int(document_id))).resolve()
    if not doc_dir.is_relative_to(root):
        raise ValueError("Unsafe storage path resolution rejected.")
    doc_dir.mkdir(parents=True, exist_ok=True)
    server_filename = f"{source_type}_{secrets.token_hex(12)}{ext}"
    target = (doc_dir / server_filename).resolve()
    if not target.is_relative_to(doc_dir):
        raise ValueError("Unsafe storage target filename rejected.")
    target.write_bytes(raw_bytes)
    return target


def _sample_data_root() -> Path:
    return (Path(__file__).resolve().parents[3] / "sample_data").resolve()


def resolve_document_path_for_access(
    doc: UploadedDocument,
    *,
    allow_sample_data: bool = True,
) -> Path:
    """
    Verify stored document path resides strictly under this firm/client/document storage directory
    (or read-only sample_data pack when seeded). Rejects traversal or cross-tenant pointers.
    """
    if not doc.storage_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document file not found.")
    resolved = Path(doc.storage_path).resolve()
    firm_doc_dir = (
        settings.storage_path.resolve() / str(doc.firm_id) / str(doc.client_id) / str(doc.id)
    ).resolve()
    in_firm_dir = resolved.is_relative_to(firm_doc_dir)
    in_sample_dir = allow_sample_data and resolved.is_relative_to(_sample_data_root())
    if not (in_firm_dir or in_sample_dir) or not resolved.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document file unavailable.")
    return resolved


def delete_stored_document_file(doc: UploadedDocument) -> bool:
    """Delete an isolated firm document file without ever touching shared sample_data files."""
    if not doc.storage_path:
        return False
    resolved = Path(doc.storage_path).resolve()
    firm_doc_dir = (
        settings.storage_path.resolve() / str(doc.firm_id) / str(doc.client_id) / str(doc.id)
    ).resolve()
    if not resolved.is_relative_to(firm_doc_dir):
        return False
    removed = False
    if resolved.is_file():
        resolved.unlink()
        removed = True
    try:
        if firm_doc_dir.is_dir() and not any(firm_doc_dir.iterdir()):
            firm_doc_dir.rmdir()
    except OSError:
        pass
    return removed


def migrate_legacy_storage_to_firm_hierarchy(db: Session) -> dict[str, Any]:
    """
    Safely migrate any pre-Phase-6 client-flat UploadedDocument files into
    storage/{firm_id}/{client_id}/{document_id}/ while verifying SHA-256 integrity
    and leaving shared sample_data/ untouched.
    """
    root = settings.storage_path.resolve()
    sample_root = _sample_data_root()
    migrated_count = 0
    already_isolated = 0
    skipped_sample = 0
    missing_source = 0

    docs = db.query(UploadedDocument).order_by(UploadedDocument.id.asc()).all()
    for doc in docs:
        if not doc.storage_path:
            missing_source += 1
            continue
        cur_path = Path(doc.storage_path).resolve()
        if cur_path.is_relative_to(sample_root):
            skipped_sample += 1
            continue
        expected_dir = (root / str(doc.firm_id) / str(doc.client_id) / str(doc.id)).resolve()
        if cur_path.is_relative_to(expected_dir):
            already_isolated += 1
            continue
        if not cur_path.is_file():
            missing_source += 1
            continue

        raw_bytes = cur_path.read_bytes()
        expected_hash = doc.file_hash
        actual_hash = hashlib.sha256(raw_bytes).hexdigest()
        if expected_hash and actual_hash != expected_hash:
            raise RuntimeError(
                f"Checksum mismatch while migrating document {doc.id}: expected {expected_hash}, got {actual_hash}"
            )

        dest_path = store_document_bytes(
            firm_id=doc.firm_id,
            client_id=doc.client_id,
            document_id=doc.id,
            source_type=doc.source_type,
            ext=doc.file_ext,
            raw_bytes=raw_bytes,
        )
        # Verify copied file integrity before updating pointer or removing legacy copy
        if hashlib.sha256(dest_path.read_bytes()).hexdigest() != actual_hash:
            shutil.rmtree(expected_dir, ignore_errors=True)
            raise RuntimeError(f"Post-copy checksum verification failed for document {doc.id}")

        doc.storage_path = str(dest_path)
        db.flush()
        try:
            if cur_path != dest_path and cur_path.exists():
                cur_path.unlink()
        except OSError:
            pass
        migrated_count += 1

    if migrated_count > 0:
        db.commit()

    return {
        "migrated": migrated_count,
        "already_isolated": already_isolated,
        "skipped_sample": skipped_sample,
        "missing_source": missing_source,
    }


def load_mapped_rows(file_path: str, ext: str) -> list[dict[str, Any]]:
    df = _read_dataframe(Path(file_path), ext)
    return df.to_dict(orient="records")
