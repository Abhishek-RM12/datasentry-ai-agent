from sqlalchemy.orm import Session
from app.models.entities import AuditEvent, Client, ReconciliationRun


def record_audit_event(
    db: Session,
    *,
    firm_id: int | None = None,
    actor_user_id: int | None = None,
    actor_name: str,
    actor_email: str,
    actor_role: str = "",
    action: str,
    entity_type: str,
    entity_id: str,
    client_id: int | None = None,
    run_id: int | None = None,
    before_json: dict | None = None,
    after_json: dict | None = None,
    details: str = "",
) -> AuditEvent:
    """Append an immutable tenant-scoped audit trail event."""
    resolved_firm_id = firm_id
    if run_id is not None:
        run_obj = db.get(ReconciliationRun, run_id)
        if not run_obj:
            raise ValueError(f"AuditEvent references unknown run_id={run_id}")
        if resolved_firm_id is not None and run_obj.firm_id != resolved_firm_id:
            raise ValueError("AuditEvent cross-firm run_id mismatch")
        if client_id is not None and run_obj.client_id != client_id:
            raise ValueError("AuditEvent run_id/client_id mismatch")
        resolved_firm_id = run_obj.firm_id
    if client_id is not None:
        client_obj = db.get(Client, client_id)
        if not client_obj:
            raise ValueError(f"AuditEvent references unknown client_id={client_id}")
        if resolved_firm_id is not None and client_obj.firm_id != resolved_firm_id:
            raise ValueError("AuditEvent cross-firm client_id mismatch")
        resolved_firm_id = client_obj.firm_id

    if resolved_firm_id is None:
        raise ValueError("AuditEvent requires a valid firm_id derived from firm, client, or run.")

    evt = AuditEvent(
        firm_id=resolved_firm_id,
        client_id=client_id,
        run_id=run_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_email=actor_email,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        before_json=before_json or {},
        after_json=after_json or {},
        details=details,
    )
    db.add(evt)
    return evt
