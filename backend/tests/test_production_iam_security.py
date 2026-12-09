"""
Tests for Priority 0.1 Production IAM, Auth0 OIDC RS256/JWKS Verification,
Fail-Closed Production Secrets/CORS Guards, and HTTP Security Headers.
"""
from __future__ import annotations

import datetime as dt
import json
import uuid
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.app.core.auth import create_access_token
from backend.app.core.secrets import apply_runtime_secrets, validate_production_security
from backend.app.core.settings import Settings, settings
from backend.app.db.models_v3 import User
from backend.app.db.session import SessionLocal
from backend.app.main import app


def _generate_rsa_keypair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    return priv, pub


def test_production_security_validation_fails_closed():
    insecure = Settings(
        _env_file=None,
        app_env="production",
        auth_mode="hybrid",
        cors_origins="http://localhost:5173",
        database_url="postgresql://postgres:CHOOSE_A_PASSWORD@db.internal:5432/carepilot_v3",
    )
    with pytest.raises(RuntimeError) as exc:
        validate_production_security(insecure)
    msg = str(exc.value)
    assert "AUTH_MODE='oidc'" in msg
    assert "https://" in msg
    assert "localhost" in msg
    assert "placeholder" in msg

    secure = Settings(
        _env_file=None,
        app_env="production",
        auth_mode="oidc",
        auth0_domain="carepilot-prod.us.auth0.com",
        auth0_audience="https://api.carepilot.health",
        cors_origins="https://clinic.carepilot.health,https://patient.carepilot.health",
        database_url="postgresql+psycopg://appuser:S3cureProdKey987!@db.internal:5432/carepilot_v3",
        consult_database_url="postgresql+psycopg://appuser:S3cureProdKey987!@db.internal:5432/carepilot_consultations",
        pipeline_execution_mode="async",
        redis_url="redis://redis:6379/0",
        object_storage_backend="s3",
        object_storage_bucket="carepilot-prod-documents",
        object_storage_sse="AES256",
    )
    assert validate_production_security(secure) == []


def test_secrets_loader_aws_mock(monkeypatch):
    class FakeClient:
        def get_secret_value(self, SecretId):
            assert SecretId == "carepilot/prod"
            return {"SecretString": json.dumps({"AUTH0_DOMAIN": "clinic.us.auth0.com", "AUTH0_AUDIENCE": "https://api.clinic"})}

    import sys
    fake_boto = SimpleNamespace(client=lambda svc, **kw: FakeClient())
    monkeypatch.setitem(sys.modules, "boto3", fake_boto)
    monkeypatch.delenv("AUTH0_DOMAIN", raising=False)
    monkeypatch.delenv("AUTH0_AUDIENCE", raising=False)

    cfg = Settings(_env_file=None, secrets_provider="aws", aws_secret_id="carepilot/prod", aws_region="us-east-1")
    res = apply_runtime_secrets(cfg)
    assert res["provider"] == "aws"
    assert cfg.auth0_domain == "clinic.us.auth0.com"
    assert cfg.auth0_audience == "https://api.clinic"


def test_security_headers_and_auth_config():
    client = TestClient(app)
    resp = client.get("/api/auth/config", headers={"X-Forwarded-Proto": "https"})
    assert resp.status_code == 200
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("cache-control") == "no-store"
    assert "max-age=31536000" in resp.headers.get("strict-transport-security", "")
    data = resp.json()
    assert "auth_mode" in data
    assert "local_login_enabled" in data
    assert "auth_secret_key" not in data


def test_oidc_rs256_jwks_verification_and_strict_mode(monkeypatch):
    priv, pub = _generate_rsa_keypair()

    class FakeJWKClient:
        def __init__(self, *args, **kwargs):
            pass

        def get_signing_key_from_jwt(self, token):
            return SimpleNamespace(key=pub)

    monkeypatch.setattr("backend.app.core.auth._get_jwk_client", lambda uri: FakeJWKClient())
    monkeypatch.setattr(settings, "auth0_domain", "carepilot-test.us.auth0.com")
    monkeypatch.setattr(settings, "auth0_audience", "https://api.carepilot.health")
    monkeypatch.setattr(settings, "auth_mode", "oidc")

    db = SessionLocal()
    test_uid = 99001
    sub = f"auth0|test-{uuid.uuid4().hex[:10]}"
    email = f"oidc-doc-{uuid.uuid4().hex[:8]}@carepilot.local"
    try:
        db.add(
            User(
                id=test_uid,
                username=f"oidc_doc_{uuid.uuid4().hex[:6]}",
                email=email,
                full_name="Dr. OIDC Verified",
                role="doctor",
                is_active=True,
                password_hash=None,
                oidc_subject=None,
            )
        )
        db.commit()

        client = TestClient(app)

        # 1. Local login must be disabled when AUTH_MODE=oidc
        login_resp = client.post("/api/auth/login", json={"identifier": email, "password": "any"})
        assert login_resp.status_code == 403

        # 2. Local HS256 tokens must be rejected in OIDC-only mode
        local_tok = create_access_token(test_uid)
        hs_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {local_tok}"})
        assert hs_resp.status_code == 401

        now = dt.datetime.now(dt.timezone.utc)
        # 3. Unverified email cannot auto-bind
        unverified_jwt = jwt.encode(
            {
                "sub": sub,
                "iss": "https://carepilot-test.us.auth0.com/",
                "aud": "https://api.carepilot.health",
                "email": email,
                "email_verified": False,
                "iat": int(now.timestamp()),
                "exp": int((now + dt.timedelta(minutes=15)).timestamp()),
            },
            priv,
            algorithm="RS256",
            headers={"kid": "test-kid"},
        )
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {unverified_jwt}"}).status_code == 403

        # 4. Verified email binds oidc_subject cleanly and returns Postgres Principal
        valid_jwt = jwt.encode(
            {
                "sub": sub,
                "iss": "https://carepilot-test.us.auth0.com/",
                "aud": "https://api.carepilot.health",
                "email": email,
                "email_verified": True,
                "iat": int(now.timestamp()),
                "exp": int((now + dt.timedelta(minutes=15)).timestamp()),
            },
            priv,
            algorithm="RS256",
            headers={"kid": "test-kid"},
        )
        me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {valid_jwt}"})
        assert me_resp.status_code == 200, me_resp.text
        assert me_resp.json()["user_id"] == test_uid
        assert me_resp.json()["is_clinician"] is True

        # 5. Subsequent OIDC token with only 'sub' works directly via persisted oidc_subject
        sub_only_jwt = jwt.encode(
            {
                "sub": sub,
                "iss": "https://carepilot-test.us.auth0.com/",
                "aud": "https://api.carepilot.health",
                "iat": int(now.timestamp()),
                "exp": int((now + dt.timedelta(minutes=15)).timestamp()),
            },
            priv,
            algorithm="RS256",
            headers={"kid": "test-kid"},
        )
        me2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {sub_only_jwt}"})
        assert me2.status_code == 200
        assert me2.json()["user_id"] == test_uid

        # 6. Wrong audience fails closed
        bad_aud_jwt = jwt.encode(
            {
                "sub": sub,
                "iss": "https://carepilot-test.us.auth0.com/",
                "aud": "https://wrong-api.example",
                "iat": int(now.timestamp()),
                "exp": int((now + dt.timedelta(minutes=15)).timestamp()),
            },
            priv,
            algorithm="RS256",
            headers={"kid": "test-kid"},
        )
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad_aud_jwt}"}).status_code == 401
    finally:
        db.query(User).filter(User.id == test_uid).delete()
        db.commit()
        db.close()
