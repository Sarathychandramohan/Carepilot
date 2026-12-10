"""Local demo login, token refresh, and profile update endpoints."""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.app.core.auth import (
    CLINICIAN_ROLES,
    Principal,
    REFRESH_TOKEN_TTL_MINUTES,
    _token_alg,
    create_access_token,
    create_refresh_token,
    decode_access_token_claims,
    decode_refresh_token_claims,
    get_current_principal,
    hash_password,
    verify_password,
)
from backend.app.core.rate_limit import rate_limit
from backend.app.core.settings import settings
from backend.app.db.models_v3 import User
from backend.app.db.session import get_db

router = APIRouter(prefix="/api/auth", tags=["Local demo authentication"])
_optional_bearer = HTTPBearer(auto_error=False)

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
    refresh_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    refresh_expires_in_seconds: int
    user_id: int
    username: str
    full_name: str | None
    role: str
    patient_id: str | None


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10, max_length=4096)


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    current_password: str | None = Field(default=None, min_length=1, max_length=1024)
    new_password: str | None = Field(default=None, min_length=8, max_length=1024)


class ProfileUpdateResponse(BaseModel):
    user_id: int
    username: str
    full_name: str | None
    role: str
    password_updated: bool
    access_token: str | None = None
    refresh_token: str | None = None


def _build_login_response(user: User, role: str) -> LoginResponse:
    ver = int(getattr(user, "token_version", 1) or 1)
    return LoginResponse(
        access_token=create_access_token(user.id, token_version=ver),
        refresh_token=create_refresh_token(user.id, token_version=ver),
        expires_in_seconds=settings.auth_token_ttl_minutes * 60,
        refresh_expires_in_seconds=REFRESH_TOKEN_TTL_MINUTES * 60,
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=role,
        patient_id=user.patient_id,
    )


def _ensure_local_auth_enabled() -> None:
    mode = "oidc" if settings.is_production else (settings.auth_mode or "hybrid").strip().lower()
    if mode == "oidc" or settings.is_production:
        raise HTTPException(
            status_code=403,
            detail="Local password login is disabled; authenticate with Auth0 OIDC.",
        )


@router.get("/config")
def get_auth_config() -> dict:
    """Public non-secret discovery config so frontends detect Auth0 OIDC vs local dev mode."""
    effective_mode = "oidc" if settings.is_production else (settings.auth_mode or "hybrid").strip().lower()
    return {
        "auth_mode": effective_mode,
        "oidc_enabled": settings.oidc_configured,
        "auth0_domain": (settings.auth0_domain or "").strip() or None,
        "auth0_audience": (settings.auth0_audience or "").strip() or None,
        "oidc_issuer": settings.oidc_issuer or None,
        "local_login_enabled": effective_mode in ("local_dev", "hybrid") and not settings.is_production,
    }


@router.get("/me")
def get_me(principal: Principal = Depends(get_current_principal)) -> dict:
    """Return the PostgreSQL-verified principal for the current bearer token (OIDC or local)."""
    return {
        "user_id": principal.user_id,
        "username": principal.username,
        "full_name": principal.full_name,
        "role": principal.role,
        "patient_id": principal.patient_id,
        "is_clinician": principal.is_clinician,
    }


@router.post("/login", response_model=LoginResponse, dependencies=[Depends(rate_limit("auth_login", 15, 60))])
def login(req: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    _ensure_local_auth_enabled()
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
    if role not in CLINICIAN_ROLES and role != "patient":
        raise HTTPException(status_code=403, detail="Account role is not authorized")
    if role == "patient" and not user.patient_id:
        raise HTTPException(status_code=403, detail="Patient account is not linked")
    return _build_login_response(user, role)


@router.post("/refresh", response_model=LoginResponse, dependencies=[Depends(rate_limit("auth_refresh", 30, 60))])
def refresh_tokens(req: RefreshRequest, db: Session = Depends(get_db)) -> LoginResponse:
    _ensure_local_auth_enabled()
    user_id, token_ver = decode_refresh_token_claims(req.refresh_token.strip())
    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or inactive account")
    if int(getattr(user, "token_version", 1) or 1) != token_ver:
        raise HTTPException(status_code=401, detail="Refresh token has been revoked")
    role = (user.role or "").strip().lower()
    if role not in CLINICIAN_ROLES and role != "patient":
        raise HTTPException(status_code=403, detail="Account role is not authorized")
    if role == "patient" and not user.patient_id:
        raise HTTPException(status_code=403, detail="Patient account is not linked")
    return _build_login_response(user, role)


@router.post("/logout")
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """
    Idempotent server-side logout for local-JWT users.
    Atomically increments token_version so all existing local tokens for the user
    across all sessions/devices stop working. External OIDC / invalid / missing tokens
    return a clean no-op success.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        return {"logged_out": True, "revoked": False}

    raw_token = (credentials.credentials or "").strip()
    if not raw_token:
        return {"logged_out": True, "revoked": False}

    effective_mode = "oidc" if settings.is_production else (settings.auth_mode or "hybrid").strip().lower()
    alg = _token_alg(raw_token)
    if effective_mode == "oidc" or (
        effective_mode == "hybrid" and settings.oidc_configured and alg.startswith(("RS", "ES", "PS"))
    ):
        return {"logged_out": True, "revoked": False}

    try:
        user_id, token_ver = decode_access_token_claims(raw_token)
    except Exception:
        return {"logged_out": True, "revoked": False}

    updated = (
        db.query(User)
        .filter(
            User.id == user_id,
            User.is_active.is_(True),
            User.password_hash.isnot(None),
            func.coalesce(User.token_version, 1) == token_ver,
        )
        .update(
            {User.token_version: func.coalesce(User.token_version, 1) + 1},
            synchronize_session=False,
        )
    )
    if updated:
        db.commit()
        return {"logged_out": True, "revoked": True}
    db.rollback()
    return {"logged_out": True, "revoked": False}


@router.patch("/profile", response_model=ProfileUpdateResponse)
def update_profile(
    req: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> ProfileUpdateResponse:
    user = db.query(User).filter(User.id == principal.user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=404, detail="Account not found")

    if req.full_name is None and req.new_password is None:
        raise HTTPException(status_code=422, detail="Provide full_name or new_password to update")

    password_updated = False
    if req.new_password is not None:
        _ensure_local_auth_enabled()
        if not req.current_password:
            raise HTTPException(status_code=422, detail="current_password is required to change password")
        if not verify_password(req.current_password, user.password_hash):
            raise HTTPException(status_code=401, detail="Current password is incorrect")
        user.password_hash = hash_password(req.new_password)
        user.token_version = int(getattr(user, "token_version", 1) or 1) + 1
        password_updated = True

    if req.full_name is not None:
        cleaned_name = req.full_name.strip()
        if not cleaned_name:
            raise HTTPException(status_code=422, detail="full_name cannot be blank")
        user.full_name = cleaned_name

    db.commit()
    db.refresh(user)

    ver = int(getattr(user, "token_version", 1) or 1)
    return ProfileUpdateResponse(
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=(user.role or "").strip().lower(),
        password_updated=password_updated,
        access_token=create_access_token(user.id, token_version=ver) if password_updated else None,
        refresh_token=create_refresh_token(user.id, token_version=ver) if password_updated else None,
    )
