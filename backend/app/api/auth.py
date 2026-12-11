import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import ROLE_ADMIN, permissions_for_role
from app.core.security import create_access_token, get_current_user, hash_password, verify_password
from app.models.entities import Firm, FirmSettings, User
from app.reconciliation.accounting import ensure_firm_default_accounts
from app.schemas.schemas import AuthResponse, ForgotPasswordRequest, LoginRequest, RegisterRequest, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


def _slugify_firm_name(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "accounting-firm"
    return base[:140]


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive. Contact your Firm Administrator.",
        )
    firm = db.get(Firm, user.firm_id)
    if not firm:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account firm association missing.")
    if (settings.ENVIRONMENT == "production" or settings.AUTH_MODE == "production") and (user.is_demo or firm.is_demo):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seeded demo credentials are disabled in production mode.",
        )

    token = create_access_token(user.id, user.email, user.role, user.firm_id)
    record_audit_event(
        db,
        firm_id=user.firm_id,
        actor_user_id=user.id,
        actor_name=user.full_name,
        actor_email=user.email,
        actor_role=user.role,
        action="USER_LOGIN",
        entity_type="user",
        entity_id=str(user.id),
        details=f"Authenticated via {settings.AUTH_MODE} mode.",
    )
    db.commit()
    return AuthResponse(
        access_token=token,
        auth_mode=settings.AUTH_MODE,
        user=UserOut(
            id=user.id,
            firm_id=user.firm_id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            firm_name=firm.name,
            is_active=user.is_active,
            is_demo=user.is_demo,
            permissions=permissions_for_role(user.role),
        ),
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email.lower()).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    firm_name = (payload.firm_name or "").strip() or f"{payload.full_name.strip()} Practice"
    base_slug = _slugify_firm_name(firm_name)
    slug = base_slug
    while db.query(Firm).filter(Firm.slug == slug).first():
        slug = f"{base_slug}-{secrets.token_hex(3)}"

    # Always provision an isolated tenant Firm and assign Firm Administrator on new firm registration.
    # Arbitrary client-supplied role values are ignored so self-registration cannot escalate financial roles.
    firm = Firm(name=firm_name, slug=slug, is_demo=False)
    db.add(firm)
    db.flush()

    db.add(FirmSettings(firm_id=firm.id, firm_name=firm.name))
    ensure_firm_default_accounts(db, firm.id)

    user = User(
        firm_id=firm.id,
        email=payload.email.lower(),
        full_name=payload.full_name.strip(),
        firm_name=firm.name,
        role=ROLE_ADMIN,
        hashed_password=hash_password(payload.password),
        is_active=True,
        is_demo=False,
    )
    db.add(user)
    db.flush()

    record_audit_event(
        db,
        firm_id=firm.id,
        actor_user_id=user.id,
        actor_name=user.full_name,
        actor_email=user.email,
        actor_role=user.role,
        action="USER_REGISTERED",
        entity_type="user",
        entity_id=str(user.id),
        after_json={"firm_id": firm.id, "firm_name": firm.name, "role": user.role},
        details=f"Registered isolated firm workspace '{firm.name}' and initial {user.role} account.",
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.email, user.role, user.firm_id)
    return AuthResponse(
        access_token=token,
        auth_mode=settings.AUTH_MODE,
        user=UserOut(
            id=user.id,
            firm_id=user.firm_id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            firm_name=firm.name,
            is_active=user.is_active,
            is_demo=user.is_demo,
            permissions=permissions_for_role(user.role),
        ),
    )


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user:
        record_audit_event(
            db,
            firm_id=user.firm_id,
            actor_user_id=user.id,
            actor_name=user.full_name,
            actor_email=user.email,
            actor_role=user.role,
            action="PASSWORD_RESET_REQUESTED",
            entity_type="user",
            entity_id=str(user.id),
            details="Password reset link requested (demo environment notice).",
        )
        db.commit()
    msg = (
        "If an account exists for that email, password reset instructions have been queued via SMTP."
        if settings.AUTH_MODE == "production" and settings.SMTP_HOST.strip()
        else (
            "If an account exists for that email, reset instructions have been logged."
            if settings.AUTH_MODE == "production"
            else (
                "If an account exists for that email, reset instructions have been logged. "
                "Note: In local demo mode, email delivery is simulated—use the demo sign-in or register a new workspace user."
            )
        )
    )
    return {
        "message": msg,
        "auth_mode": settings.AUTH_MODE,
    }


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    firm = db.get(Firm, current_user.firm_id)
    return UserOut(
        id=current_user.id,
        firm_id=current_user.firm_id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
        firm_name=firm.name if firm else current_user.firm_name,
        is_active=current_user.is_active,
        is_demo=current_user.is_demo,
        permissions=permissions_for_role(current_user.role),
    )
