"""API-level security tests using dependency mocks only; no PostgreSQL or Chroma access."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock
import hashlib

import pytest
from fastapi.testclient import TestClient

from backend.app.core.auth import create_access_token
from backend.app.core.settings import settings
from backend.app.db.session import get_db as router_get_db
from backend.app.main import app, get_db as main_get_db
# consult.py / patient.py / queue.py each define their own local get_db
# dependency using SessionLocal; they must be overridden separately or any
# route they guard would silently construct a live PostgreSQL session.
from backend.app.api.consult import get_db as consult_get_db
from backend.app.api.patient import get_db as patient_get_db
from backend.app.api.queue import get_db as queue_get_db


def _query_returning(value):
    query = MagicMock()
    query.filter.return_value = query
    query.order_by.return_value = query
    query.offset.return_value = query
    query.limit.return_value = query
    query.with_for_update.return_value = query
    query.first.return_value = value
    query.all.return_value = value if isinstance(value, list) else []
    return query


def _user(*, role="patient", patient_id="patient-a", user_id=10):
    return SimpleNamespace(
        id=user_id,
        username=f"{role}-user",
        email=f"{role}@example.invalid",
        full_name="Test Principal",
        role=role,
        patient_id=patient_id,
        is_active=True,
        password_hash=None,
    )


def _password_hash(password: str) -> str:
    salt = "api-test-salt"
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return f"pbkdf2:sha256:100000${salt}${digest}"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", "test-only-secret-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "auth_token_issuer", "carepilot-test")
    monkeypatch.setattr(settings, "auth_token_ttl_minutes", 60)
    db = MagicMock()
    app.dependency_overrides[router_get_db] = lambda: db
    app.dependency_overrides[main_get_db] = lambda: db
    app.dependency_overrides[consult_get_db] = lambda: db
    app.dependency_overrides[patient_get_db] = lambda: db
    app.dependency_overrides[queue_get_db] = lambda: db
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()


def _bearer(user_id=10):
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def test_unauthenticated_and_invalid_tokens_are_rejected(client):
    http, _db = client
    assert http.get("/api/queue").status_code == 401
    assert http.get("/api/queue", headers={"Authorization": "Bearer invalid.token"}).status_code == 401
    # Caller-controlled legacy role headers do not grant access.
    assert http.get("/api/queue", headers={"X-User-Role": "doctor"}).status_code == 401


def test_login_route_verifies_password_and_returns_minimal_principal(client):
    http, db = client
    user = _user()
    user.password_hash = _password_hash("correct-password")
    db.query.return_value = _query_returning(user)
    response = http.post(
        "/api/auth/login",
        json={"identifier": user.email, "password": "correct-password"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "patient"
    assert body["patient_id"] == "patient-a"
    assert body["token_type"] == "bearer"
    assert "password" not in body


def test_patient_cannot_change_url_to_access_another_patient(client):
    http, db = client
    db.query.return_value = _query_returning(_user())
    response = http.get("/api/patient/patient-b/ehr", headers=_bearer())
    assert response.status_code == 403
    assert "patient-b" not in response.text


def test_patient_cannot_review_or_deliver(client):
    http, db = client
    db.query.return_value = _query_returning(_user())
    review = http.post(
        "/api/consult/consultation-a/review",
        headers=_bearer(),
        json={"doctor_action": "approved", "final_response": "Reviewed response"},
    )
    delivery = http.post("/api/consult/consultation-a/deliver", headers=_bearer())
    assert review.status_code == 403
    assert delivery.status_code == 403


def test_patient_conversation_hides_approved_response_until_delivered(client):
    http, db = client
    consultation = SimpleNamespace(
        id="consultation-a", patient_id="patient-a", query_text="Patient question",
        query_received_at=None, created_at="2026-01-01T00:00:00",
        final_response="Approved but not released", doctor_reviewed_at=None,
        updated_at="2026-01-01T01:00:00", thread_status="approved",
    )
    db.query.side_effect = [_query_returning(_user()), _query_returning(consultation), _query_returning(None)]
    response = http.get("/api/conversations/consultation-a", headers=_bearer())
    assert response.status_code == 200
    assert [message["role"] for message in response.json()["messages"]] == ["patient"]
    assert "Approved but not released" not in response.text


def test_clinician_missing_record_is_404_not_mock_fallback(client):
    http, db = client
    db.query.side_effect = [_query_returning(_user(role="doctor", patient_id=None)), _query_returning(None)]
    response = http.get("/api/consult/consult-001", headers=_bearer())
    assert response.status_code == 404
    assert response.json()["detail"] == "Consultation not found"


def test_cors_allows_configured_origin_and_denies_unlisted_origin(client):
    http, _db = client
    allowed_origin = settings.cors_origins_list[0]
    preflight_headers = {
        "Origin": allowed_origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    allowed = http.options("/api/auth/login", headers=preflight_headers)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == allowed_origin
    assert allowed.headers["access-control-allow-credentials"] == "true"

    denied = http.options(
        "/api/auth/login",
        headers={**preflight_headers, "Origin": "https://untrusted.example"},
    )
    assert denied.status_code == 400
    assert denied.headers.get("access-control-allow-origin") is None


def test_login_wrong_password_returns_generic_401(client):
    http, db = client
    user = _user()
    user.password_hash = _password_hash("correct-password")
    db.query.return_value = _query_returning(user)
    response = http.post(
        "/api/auth/login",
        json={"identifier": user.username, "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


def test_unknown_identifier_constant_work_path(client):
    """Unknown identifier must still run password work and give a generic 401."""
    http, db = client
    db.query.return_value = _query_returning(None)
    response = http.post(
        "/api/auth/login",
        json={"identifier": "does-not-exist", "password": "whatever-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


@pytest.mark.parametrize(
    "invalid_secret",
    [
        "",
        "short",
        "REPLACE_WITH_A_RANDOM_32_PLUS_CHARACTER_SECRET",
    ],
)
def test_unconfigured_short_and_placeholder_secrets_fail_closed(monkeypatch, invalid_secret):
    from fastapi import HTTPException

    from backend.app.core import auth as auth_mod

    monkeypatch.setattr(settings, "auth_secret_key", invalid_secret)
    with pytest.raises(HTTPException) as exc:
        auth_mod.create_access_token(1)
    assert exc.value.status_code == 503
