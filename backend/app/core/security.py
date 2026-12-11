import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import has_permission
from app.models.entities import Client, DiscrepancyException, Firm, ReconciliationRun, UploadedDocument, User

ALGORITHM = "HS256"
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(digest.hex(), expected_hex)


def create_access_token(user_id: int, email: str, role: str, firm_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "firm_id": firm_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")

    try:
        uid_int = int(user_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject") from exc

    user = db.get(User, uid_int)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Accountant user not found")

    # Authoritative firm_id comes from the database User row; JWT firm_id is a strict consistency check.
    firm = db.get(Firm, user.firm_id) if user.firm_id is not None else None
    if not firm:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User firm association is invalid")

    token_firm_id = payload.get("firm_id")
    try:
        token_firm_int = int(token_firm_id) if token_firm_id is not None else None
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token firm context") from exc

    if token_firm_int is None or token_firm_int != user.firm_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token firm context mismatch",
        )

    if (settings.ENVIRONMENT == "production" or settings.AUTH_MODE == "production") and (user.is_demo or firm.is_demo):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo authentication tokens are rejected in production mode.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive. Contact your Firm Administrator.",
        )

    return user


def require_permission(permission: str):
    """FastAPI dependency enforcing canonical role-based permission checks on backend routes."""

    def _dependency(current_user: User = Depends(get_current_user)) -> User:
        if not has_permission(current_user.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' is not authorized to perform '{permission}'.",
            )
        return current_user

    return _dependency


def get_firm_client(db: Session, client_id: int, firm_id: int) -> Client:
    client = (
        db.query(Client)
        .filter(Client.id == client_id, Client.firm_id == firm_id)
        .first()
    )
    if not client:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found.")
    return client


def get_firm_run(db: Session, run_id: int, firm_id: int) -> ReconciliationRun:
    run = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.id == run_id, ReconciliationRun.firm_id == firm_id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reconciliation run not found.")
    return run


def get_firm_exception(db: Session, exception_id: int, firm_id: int) -> tuple[DiscrepancyException, ReconciliationRun]:
    exc = (
        db.query(DiscrepancyException)
        .filter(DiscrepancyException.id == exception_id, DiscrepancyException.firm_id == firm_id)
        .first()
    )
    if not exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exception not found.")
    run = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.id == exc.run_id, ReconciliationRun.firm_id == firm_id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exception not found.")
    return exc, run


def get_firm_document(db: Session, document_id: int, firm_id: int) -> UploadedDocument:
    doc = (
        db.query(UploadedDocument)
        .filter(UploadedDocument.id == document_id, UploadedDocument.firm_id == firm_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return doc
