from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.database import get_db
from app.core.rbac import PERM_MANAGE_CLIENTS, PERM_VIEW_WORKSPACE
from app.core.security import get_firm_client, require_permission
from app.models.entities import Client, DiscrepancyException, ReconciliationRun, UploadedDocument, User
from app.schemas.schemas import ClientCreate, ClientOut, ClientUpdate

router = APIRouter(prefix="/clients", tags=["clients"])


def _to_client_out(db: Session, client: Client) -> ClientOut:
    run_count = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.client_id == client.id, ReconciliationRun.firm_id == client.firm_id)
        .count()
    )
    open_exc = (
        db.query(DiscrepancyException)
        .filter(
            DiscrepancyException.client_id == client.id,
            DiscrepancyException.firm_id == client.firm_id,
            DiscrepancyException.status.notin_(["Verified", "Resolved"]),
        )
        .count()
    )
    return ClientOut(
        id=client.id,
        client_code=client.client_code,
        name=client.name,
        business_name=client.business_name,
        contact_name=client.contact_name,
        contact_email=client.contact_email,
        contact_phone=client.contact_phone,
        financial_year=client.financial_year,
        currency=client.currency,
        status=client.status,
        is_demo_data=client.is_demo_data,
        created_at=client.created_at,
        run_count=run_count,
        open_exceptions=open_exc,
    )


@router.get("", response_model=list[ClientOut])
def list_clients(
    q: str = Query(default=""),
    financial_year: str = Query(default=""),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    query = db.query(Client).filter(Client.firm_id == current_user.firm_id)
    if financial_year:
        query = query.filter(Client.financial_year == financial_year)
    clients = query.order_by(Client.created_at.desc()).all()
    if q.strip():
        needle = q.strip().lower()
        clients = [
            c for c in clients
            if needle in c.name.lower() or needle in c.business_name.lower() or needle in c.client_code.lower()
        ]
    return [_to_client_out(db, c) for c in clients]


@router.post("", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
def create_client(
    payload: ClientCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_CLIENTS)),
):
    next_num = (db.query(Client).filter(Client.firm_id == current_user.firm_id).count() or 0) + 101
    code = f"CL-{next_num}"
    while db.query(Client).filter(Client.firm_id == current_user.firm_id, Client.client_code == code).first():
        next_num += 1
        code = f"CL-{next_num}"

    client = Client(
        firm_id=current_user.firm_id,
        client_code=code,
        name=payload.name.strip(),
        business_name=payload.business_name.strip(),
        contact_name=payload.contact_name.strip(),
        contact_email=payload.contact_email.lower(),
        contact_phone=payload.contact_phone.strip(),
        financial_year=payload.financial_year.strip(),
        currency=payload.currency.strip().upper(),
        is_demo_data=False,
    )
    db.add(client)
    db.flush()

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="CLIENT_CREATED",
        entity_type="client",
        entity_id=client.client_code,
        client_id=client.id,
        after_json={"name": client.name, "financial_year": client.financial_year},
        details=f"Created client profile {client.business_name} ({client.client_code}).",
    )
    db.commit()
    db.refresh(client)
    return _to_client_out(db, client)


@router.get("/{client_id}")
def get_client_detail(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_VIEW_WORKSPACE)),
):
    client = get_firm_client(db, client_id, current_user.firm_id)

    runs = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.client_id == client.id, ReconciliationRun.firm_id == current_user.firm_id)
        .order_by(ReconciliationRun.created_at.desc())
        .all()
    )
    docs = (
        db.query(UploadedDocument)
        .filter(UploadedDocument.client_id == client.id, UploadedDocument.firm_id == current_user.firm_id)
        .order_by(UploadedDocument.uploaded_at.desc())
        .all()
    )
    return {
        "client": _to_client_out(db, client),
        "runs": [
            {
                "id": r.id,
                "run_code": r.run_code,
                "period_label": r.period_label,
                "reconciliation_type": r.reconciliation_type,
                "status": r.status,
                "summary": r.summary_json,
                "created_at": r.created_at.isoformat(),
            }
            for r in runs
        ],
        "documents": [
            {
                "id": d.id,
                "source_type": d.source_type,
                "original_filename": d.original_filename,
                "file_size_bytes": d.file_size_bytes,
                "row_count": d.row_count,
                "uploaded_by": d.uploaded_by,
                "uploaded_at": d.uploaded_at.isoformat(),
            }
            for d in docs
        ],
    }


@router.put("/{client_id}", response_model=ClientOut)
def update_client(
    client_id: int,
    payload: ClientUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_CLIENTS)),
):
    client = get_firm_client(db, client_id, current_user.firm_id)

    before = {"name": client.name, "business_name": client.business_name, "financial_year": client.financial_year, "status": client.status}
    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(client, field, val)

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="CLIENT_UPDATED",
        entity_type="client",
        entity_id=client.client_code,
        client_id=client.id,
        before_json=before,
        after_json={"name": client.name, "business_name": client.business_name, "financial_year": client.financial_year, "status": client.status},
        details=f"Updated client record {client.client_code}.",
    )
    db.commit()
    db.refresh(client)
    return _to_client_out(db, client)
