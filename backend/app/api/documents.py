from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.reconciliations import _serialize_doc
from app.audit.service import record_audit_event
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PERM_PREPARE_RECONCILIATION, PERM_VIEW_WORKSPACE
from app.core.security import get_firm_document, require_permission
from app.file_processing.processor import delete_stored_document_file, resolve_document_path_for_access
from app.models.entities import ReconciliationRun, UploadedDocument, User

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("")
def list_firm_documents(
    client_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    q = db.query(UploadedDocument).filter(UploadedDocument.firm_id == current_user.firm_id)
    if client_id is not None:
        q = q.filter(UploadedDocument.client_id == client_id)
    docs = q.order_by(UploadedDocument.id.desc()).all()
    return [_serialize_doc(d) for d in docs]


@router.get("/{document_id}")
def get_document_metadata(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    doc = get_firm_document(db, document_id, current_user.firm_id)
    return _serialize_doc(doc)


@router.get("/{document_id}/download")
def download_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    doc = get_firm_document(db, document_id, current_user.firm_id)
    allow_sample = settings.ENVIRONMENT != "production" and settings.AUTH_MODE == "demo"
    resolved_path = resolve_document_path_for_access(doc, allow_sample_data=allow_sample)
    raw = resolved_path.read_bytes()

    media_type = (
        "text/csv"
        if doc.file_ext == ".csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="DOCUMENT_DOWNLOADED",
        entity_type="uploaded_document",
        entity_id=str(doc.id),
        client_id=doc.client_id,
        after_json={"filename": doc.original_filename, "source_type": doc.source_type},
        details=f"Downloaded document '{doc.original_filename}' ({doc.source_type}).",
    )
    db.commit()

    safe_dl_name = doc.original_filename.replace('"', "")
    return Response(
        content=raw,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_dl_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.delete("/{document_id}")
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PREPARE_RECONCILIATION)),
):
    doc = get_firm_document(db, document_id, current_user.firm_id)

    linked_runs = (
        db.query(ReconciliationRun)
        .filter(
            ReconciliationRun.firm_id == current_user.firm_id,
            (ReconciliationRun.bank_doc_id == doc.id) | (ReconciliationRun.cashbook_doc_id == doc.id),
        )
        .all()
    )
    if any(r.status != "Draft" for r in linked_runs):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a financial document referenced by an executed reconciliation run.",
        )

    for run in linked_runs:
        if run.bank_doc_id == doc.id:
            run.bank_doc_id = None
        if run.cashbook_doc_id == doc.id:
            run.cashbook_doc_id = None

    filename = doc.original_filename
    source_type = doc.source_type
    client_id = doc.client_id
    doc_id = doc.id

    delete_stored_document_file(doc)
    db.delete(doc)
    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="DOCUMENT_DELETED",
        entity_type="uploaded_document",
        entity_id=str(doc_id),
        client_id=client_id,
        before_json={"filename": filename, "source_type": source_type},
        details=f"Deleted unexecuted document '{filename}' ({source_type}).",
    )
    db.commit()
    return {"status": "deleted", "document_id": doc_id}
