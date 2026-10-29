"""Local demo login endpoint. Not production identity management."""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.core.auth import create_access_token, verify_password
from backend.app.db.models_v3 import User
from backend.app.db.session import get_db

router = APIRouter(prefix="/api/auth", tags=["Local demo authentication"])

# Precomputed hash for the unknown-identifier path so the response time of a
# failed login does not depend on whether the account exists (enumeration
# timing oracle). One 100k-iteration PBKDF2 per miss, same as a valid user.
_DUMMY_HASH = "pbkdf2:sha256:100000$carepilot-login-dummy$" + hashlib.pbkdf2_hmac(
    "sha256", b"invalid-password", b"carepilot-login-dummy", 100_000
).hex()


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=1024)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user_id: int
    username: str
    full_name: str | None
    role: str
    patient_id: str | None


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    identifier = req.identifier.strip()
    user = db.query(User).filter(
        or_(User.username == identifier, User.email == identifier),
        User.is_active.is_(True),
    ).first()
    if not user:
        verify_password(req.password, _DUMMY_HASH)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    role = (user.role or "").strip().lower()
    if role not in {"patient", "doctor", "clinician", "physician"}:
        raise HTTPException(status_code=403, detail="Account role is not authorized")
    if role == "patient" and not user.patient_id:
        raise HTTPException(status_code=403, detail="Patient account is not linked")
    token = create_access_token(user.id)
    from backend.app.core.settings import settings
    return LoginResponse(
        access_token=token,
        expires_in_seconds=settings.auth_token_ttl_minutes * 60,
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=role,
        patient_id=user.patient_id,
    )
