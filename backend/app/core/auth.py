"""Minimal server-verified authentication for the local research prototype.

Tokens contain only a user ID and timestamps. Role and patient association are
loaded from PostgreSQL on every request, so caller-controlled claims are never
accepted as authorization.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass

import jwt
from jwt import PyJWKClient
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.core.settings import settings
from backend.app.db.models_v3 import User
from backend.app.db.session import get_db

_bearer = HTTPBearer(auto_error=False)
CLINICIAN_ROLES = frozenset({"doctor", "clinician", "physician"})
_JWK_CLIENTS: dict[str, PyJWKClient] = {}


@dataclass(frozen=True)
class Principal:
    user_id: int
    username: str
    role: str
    patient_id: str | None
    full_name: str | None

    @property
    def is_clinician(self) -> bool:
        return self.role in CLINICIAN_ROLES


def verify_password(password: str, encoded: str | None) -> bool:
    """Verify the PBKDF2 format produced by create_demo_accounts.py."""
    if not password or not encoded:
        return False
    try:
        algorithm, salt, expected = encoded.split("$", 2)
        prefix, digest_name, iterations_raw = algorithm.split(":", 2)
        if prefix != "pbkdf2" or digest_name != "sha256":
            return False
        iterations = int(iterations_raw)
        if iterations < 100_000:
            return False
        actual = hashlib.pbkdf2_hmac(
            digest_name, password.encode("utf-8"), salt.encode("utf-8"), iterations
        ).hex()
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError):
        return False


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-SHA256 (600,000 iterations, OWASP recommended)."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 600_000).hex()
    return f"pbkdf2:sha256:600000${salt}${digest}"


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _secret() -> bytes:
    value = settings.auth_secret_key
    lowered = value.lower()
    if (
        len(value) < 32
        or "replace" in lowered
        or "your_" in lowered
        or "changeme" in lowered
        or "change_me" in lowered
        or "example_secret" in lowered
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Local authentication is not configured",
        )
    return value.encode("utf-8")


REFRESH_TOKEN_TTL_MINUTES = 60 * 24 * 7


def create_access_token(
    user_id: int, *, token_version: int = 1, now: dt.datetime | None = None
) -> str:
    issued = now or dt.datetime.now(dt.timezone.utc)
    expires = issued + dt.timedelta(minutes=settings.auth_token_ttl_minutes)
    payload = {
        "sub": str(user_id),
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": settings.auth_token_issuer,
        "typ": "access",
        "ver": int(token_version),
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = _b64encode(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{signature}"


def create_refresh_token(
    user_id: int, *, token_version: int = 1, now: dt.datetime | None = None
) -> str:
    issued = now or dt.datetime.now(dt.timezone.utc)
    expires = issued + dt.timedelta(minutes=REFRESH_TOKEN_TTL_MINUTES)
    payload = {
        "sub": str(user_id),
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": settings.auth_token_issuer,
        "typ": "refresh",
        "ver": int(token_version),
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = _b64encode(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{signature}"


def _decode_token_payload(token: str, *, expected_type: str, now: dt.datetime | None = None) -> dict:
    try:
        body, supplied_signature = token.split(".", 1)
        expected = _b64encode(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(supplied_signature, expected):
            raise ValueError("bad signature")
        payload = json.loads(_b64decode(body))
        current = int((now or dt.datetime.now(dt.timezone.utc)).timestamp())
        if payload.get("iss") != settings.auth_token_issuer or current >= int(payload["exp"]):
            raise ValueError("expired or wrong issuer")
        token_type = payload.get("typ", "access")
        if token_type != expected_type:
            raise ValueError("wrong token type")
        return payload
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired {expected_type} token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def decode_access_token(token: str, *, now: dt.datetime | None = None) -> int:
    return int(_decode_token_payload(token, expected_type="access", now=now)["sub"])


def decode_refresh_token(token: str, *, now: dt.datetime | None = None) -> int:
    return int(_decode_token_payload(token, expected_type="refresh", now=now)["sub"])


def decode_access_token_claims(token: str, *, now: dt.datetime | None = None) -> tuple[int, int]:
    payload = _decode_token_payload(token, expected_type="access", now=now)
    return int(payload["sub"]), int(payload.get("ver", 1))


def decode_refresh_token_claims(token: str, *, now: dt.datetime | None = None) -> tuple[int, int]:
    payload = _decode_token_payload(token, expected_type="refresh", now=now)
    return int(payload["sub"]), int(payload.get("ver", 1))


def _get_jwk_client(jwks_uri: str) -> PyJWKClient:
    client = _JWK_CLIENTS.get(jwks_uri)
    if client is None:
        client = PyJWKClient(jwks_uri, cache_jwk_set=True, lifespan=300)
        _JWK_CLIENTS[jwks_uri] = client
    return client


def _token_alg(token: str) -> str:
    try:
        header = jwt.get_unverified_header(token)
        return str(header.get("alg") or "").upper()
    except Exception:
        return ""


def verify_oidc_access_token(token: str) -> dict:
    """
    Verify an external Auth0 / OIDC JWT access token via cached JWKS.
    Validates RS256 signature, issuer, audience, expiration, and subject.
    """
    if not settings.oidc_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC authentication is not configured",
        )
    try:
        jwk_client = _get_jwk_client(settings.oidc_jwks_uri)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=settings.oidc_algorithms_list,
            audience=settings.auth0_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "iss", "sub"]},
        )
        return dict(claims)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired OIDC access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _resolve_oidc_user(claims: dict, db: Session) -> User | None:
    sub = str(claims.get("sub") or "").strip()
    if not sub:
        return None
    user = db.query(User).filter(User.oidc_subject == sub, User.is_active.is_(True)).first()
    if user:
        return user

    email_verified = claims.get("email_verified")
    raw_email = (
        claims.get("email")
        or claims.get("https://carepilot.health/email")
        or claims.get("https://carepilot.ai/email")
    )
    if isinstance(raw_email, str) and raw_email.strip() and email_verified is True:
        norm_email = raw_email.strip().lower()
        candidate = (
            db.query(User)
            .filter(func.lower(User.email) == norm_email, User.is_active.is_(True))
            .first()
        )
        if candidate and not getattr(candidate, "oidc_subject", None):
            candidate.oidc_subject = sub
            db.commit()
            db.refresh(candidate)
            return candidate
    return None


def resolve_principal_from_token(token: str, db: Session) -> Principal:
    """
    Validate bearer token according to AUTH_MODE / APP_ENV and load the
    authoritative Principal record from PostgreSQL.
    """
    effective_mode = "oidc" if settings.is_production else (settings.auth_mode or "hybrid").strip().lower()
    if effective_mode not in {"oidc", "local_dev", "hybrid"}:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invalid AUTH_MODE configuration",
        )

    alg = _token_alg(token)
    use_oidc = False
    if effective_mode == "oidc":
        use_oidc = True
    elif effective_mode == "hybrid" and settings.oidc_configured and alg.startswith(("RS", "ES", "PS")):
        use_oidc = True

    if use_oidc:
        claims = verify_oidc_access_token(token)
        user = _resolve_oidc_user(claims, db)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Authenticated identity is not linked to an active CarePilot account",
            )
    else:
        user_id, token_ver = decode_access_token_claims(token)
        user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
        if not user:
            raise HTTPException(status_code=401, detail="Invalid or inactive account")
        if int(getattr(user, "token_version", 1) or 1) != token_ver:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )

    role = (user.role or "").strip().lower()
    if role not in CLINICIAN_ROLES and role != "patient":
        raise HTTPException(status_code=403, detail="Account role is not authorized")
    if role == "patient" and not user.patient_id:
        raise HTTPException(status_code=403, detail="Patient account is not linked to a patient record")
    return Principal(user.id, user.username, role, user.patient_id, user.full_name)


def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return resolve_principal_from_token(credentials.credentials, db)


def require_clinician(principal: Principal = Depends(get_current_principal)) -> Principal:
    if not principal.is_clinician:
        raise HTTPException(status_code=403, detail="Clinician access required")
    return principal


def require_patient(principal: Principal = Depends(get_current_principal)) -> Principal:
    if principal.role != "patient" or not principal.patient_id:
        raise HTTPException(status_code=403, detail="Patient access required")
    return principal


def authorize_patient(principal: Principal, patient_id: str) -> None:
    if principal.is_clinician:
        return
    if principal.role != "patient" or principal.patient_id != patient_id:
        raise HTTPException(status_code=403, detail="Forbidden: patient record is not authorized")
