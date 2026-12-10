"""Item 2 (SEC-03) tests: server-side token revocation on POST /api/auth/logout."""
from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from backend.app.core.auth import hash_password
from backend.app.core.settings import settings
from backend.app.db.models_v3 import User
from backend.app.db.session import SessionLocal
from backend.app.main import app


def test_sec03_logout_revokes_all_local_tokens_and_is_idempotent(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "hybrid")

    db = SessionLocal()
    username = f"logout_test_{uuid.uuid4().hex[:8]}"
    password = "StrongTestPassword123!"
    uid = 99103
    db.query(User).filter(User.id == uid).delete()
    db.commit()
    user = User(
        id=uid,
        username=username,
        email=f"{username}@carepilot.local",
        full_name="Dr. Logout Test",
        role="doctor",
        password_hash=hash_password(password),
        is_active=True,
        token_version=1,
    )
    db.add(user)
    db.commit()

    try:
        client = TestClient(app)

        # 1. Login twice to mint two separate active tokens for the same user
        r1 = client.post("/api/auth/login", json={"identifier": username, "password": password})
        assert r1.status_code == 200, r1.text
        tok1 = r1.json()["access_token"]

        r2 = client.post("/api/auth/login", json={"identifier": username, "password": password})
        assert r2.status_code == 200, r2.text
        tok2 = r2.json()["access_token"]
        ref2 = r2.json()["refresh_token"]

        # 2. Protected endpoint succeeds before logout
        me1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"})
        assert me1.status_code == 200

        # 3. Call POST /api/auth/logout with tok1
        out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
        assert out.status_code == 200, out.text
        assert out.json()["logged_out"] is True
        assert out.json()["revoked"] is True

        # 4. Both tok1, tok2, and refresh token ref2 are now invalid (401)
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
        assert client.post("/api/auth/refresh", json={"refresh_token": ref2}).status_code == 401

        # 5. Re-logging in after logout issues fresh working tokens
        r3 = client.post("/api/auth/login", json={"identifier": username, "password": password})
        assert r3.status_code == 200
        tok3 = r3.json()["access_token"]
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 200

        # 6. Calling logout with no token, garbage token, or already-revoked token never 500s
        no_tok = client.post("/api/auth/logout")
        assert no_tok.status_code == 200
        assert no_tok.json()["logged_out"] is True

        bad_tok = client.post("/api/auth/logout", headers={"Authorization": "Bearer invalid.jwt.token"})
        assert bad_tok.status_code == 200
        assert bad_tok.json()["logged_out"] is True

        stale_tok = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
        assert stale_tok.status_code == 200
        assert stale_tok.json()["logged_out"] is True
        assert stale_tok.json()["revoked"] is False

        # 7. External/OIDC mode returns idempotent no-op success
        monkeypatch.setattr(settings, "auth_mode", "oidc")
        oidc_out = client.post("/api/auth/logout", headers={"Authorization": "Bearer rs256.external.token"})
        assert oidc_out.status_code == 200
        assert oidc_out.json() == {"logged_out": True, "revoked": False}
    finally:
        db.query(User).filter(User.id == uid).delete()
        db.commit()
        db.close()
