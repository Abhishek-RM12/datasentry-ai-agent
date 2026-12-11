from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PERM_MANAGE_USERS, ROLE_ADMIN, permissions_for_role
from app.core.security import hash_password, require_permission
from app.models.entities import Firm, User
from app.schemas.schemas import (
    FirmUserCreateRequest,
    FirmUserRoleUpdateRequest,
    FirmUserStatusUpdateRequest,
    UserOut,
)

router = APIRouter(prefix="/users", tags=["users"])


def _to_user_out(user: User, firm_name: str) -> UserOut:
    return UserOut(
        id=user.id,
        firm_id=user.firm_id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        firm_name=firm_name,
        is_active=user.is_active,
        is_demo=user.is_demo,
        permissions=permissions_for_role(user.role),
    )


@router.get("", response_model=list[UserOut])
def list_firm_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_USERS)),
):
    firm = db.get(Firm, current_user.firm_id)
    firm_name = firm.name if firm else current_user.firm_name
    users = (
        db.query(User)
        .filter(User.firm_id == current_user.firm_id)
        .order_by(User.id.asc())
        .all()
    )
    return [_to_user_out(u, firm_name) for u in users]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_firm_user(
    payload: FirmUserCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_USERS)),
):
    existing = db.query(User).filter(User.email == payload.email.lower()).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    firm = db.get(Firm, current_user.firm_id)
    firm_name = firm.name if firm else current_user.firm_name

    new_user = User(
        firm_id=current_user.firm_id,
        email=payload.email.lower(),
        full_name=payload.full_name.strip(),
        role=payload.role,
        firm_name=firm_name,
        hashed_password=hash_password(payload.password),
        is_active=True,
        is_demo=(settings.AUTH_MODE == "demo" and bool(firm and firm.is_demo)),
    )
    db.add(new_user)
    db.flush()

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="USER_CREATED",
        entity_type="user",
        entity_id=str(new_user.id),
        after_json={"email": new_user.email, "role": new_user.role, "is_active": new_user.is_active},
        details=f"Firm Administrator provisioned user {new_user.email} with role '{new_user.role}'.",
    )
    db.commit()
    db.refresh(new_user)
    return _to_user_out(new_user, firm_name)


@router.put("/{user_id}/role", response_model=UserOut)
def update_firm_user_role(
    user_id: int,
    payload: FirmUserRoleUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_USERS)),
):
    target = (
        db.query(User)
        .filter(User.id == user_id, User.firm_id == current_user.firm_id)
        .first()
    )
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if target.role == ROLE_ADMIN and payload.role != ROLE_ADMIN:
        other_admins = (
            db.query(User)
            .filter(
                User.firm_id == current_user.firm_id,
                User.id != target.id,
                User.role == ROLE_ADMIN,
                User.is_active.is_(True),
            )
            .count()
        )
        if other_admins == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Firm must retain at least one active Firm Administrator.",
            )

    before_role = target.role
    target.role = payload.role
    firm = db.get(Firm, current_user.firm_id)
    firm_name = firm.name if firm else current_user.firm_name

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="USER_ROLE_UPDATED",
        entity_type="user",
        entity_id=str(target.id),
        before_json={"role": before_role},
        after_json={"role": target.role},
        details=f"Changed role for {target.email} from '{before_role}' to '{target.role}'.",
    )
    db.commit()
    db.refresh(target)
    return _to_user_out(target, firm_name)


@router.put("/{user_id}/status", response_model=UserOut)
def update_firm_user_status(
    user_id: int,
    payload: FirmUserStatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_MANAGE_USERS)),
):
    target = (
        db.query(User)
        .filter(User.id == user_id, User.firm_id == current_user.firm_id)
        .first()
    )
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if target.id == current_user.id and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Firm Administrator cannot deactivate their own active session account.",
        )

    if target.role == ROLE_ADMIN and not payload.is_active:
        other_admins = (
            db.query(User)
            .filter(
                User.firm_id == current_user.firm_id,
                User.id != target.id,
                User.role == ROLE_ADMIN,
                User.is_active.is_(True),
            )
            .count()
        )
        if other_admins == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Firm must retain at least one active Firm Administrator.",
            )

    before_active = target.is_active
    target.is_active = payload.is_active
    firm = db.get(Firm, current_user.firm_id)
    firm_name = firm.name if firm else current_user.firm_name

    record_audit_event(
        db,
        firm_id=current_user.firm_id,
        actor_user_id=current_user.id,
        actor_name=current_user.full_name,
        actor_email=current_user.email,
        actor_role=current_user.role,
        action="USER_STATUS_UPDATED",
        entity_type="user",
        entity_id=str(target.id),
        before_json={"is_active": before_active},
        after_json={"is_active": target.is_active},
        details=f"{'Activated' if target.is_active else 'Deactivated'} user {target.email}.",
    )
    db.commit()
    db.refresh(target)
    return _to_user_out(target, firm_name)
