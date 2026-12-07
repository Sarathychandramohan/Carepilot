"""
D:\\CarePilotAI\\backend\\tests\\test_appointments_http.py

Focused pre-migration HTTP-layer verification for the appointment
recommendation workflow, executed through the REAL FastAPI request stack
(TestClient) against an EXPLICIT disposable PostgreSQL database.

Scope of this file (authorized review phase):
- authentication and token validation through the HTTP stack (401/403 paths,
  real /api/auth/login password verification, server-side principal loading
  from PostgreSQL users rows),
- patient ownership enforcement,
- clinician-only recommendation creation and cancellation,
- appointment create -> response -> cancel lifecycle transitions,
- duplicate-creation handling with honest HTTP 409 mapping,
- request validation (422) and response serialization incl. timezone-aware
  timestamps,
- truthful HTTP 503 responses for the unconfigured appointment-request
  feature (Module 2 stubs).

Hard safety model (Phase 3/5 pattern, unchanged):
- CAREPILOT_TEST_DB_URL must be explicitly supplied; absence skips the module.
- The URL must use the psycopg3 dialect and the disposable name pattern
  ^carepilot_conc_[0-9]{8}_[0-9]{6}$; 'carepilot_v3' must never appear.
- SELECT current_database() must equal the approved name BEFORE EVERY
  database-backed test (autouse identity guard) and at module setup.
- carepilot_v3 is never connected to, no migration SQL is executed, and no
  Chroma client is ever initialized (kb_retrieval_enabled stays False).
- The application's REAL dependency chain is exercised; only database
  sessions are re-pointed at the disposable engine via dependency overrides.

Run:
    $env:CAREPILOT_TEST_DB_URL = "postgresql+psycopg://postgres:<pw>@localhost:5432/carepilot_conc_<stamp>"
    .\\.venv\\Scripts\\python.exe -m pytest backend/tests/test_appointments_http.py -v
"""
from __future__ import annotations

import datetime
import hashlib
import os
import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from backend.app.core.settings import settings
from backend.app.db.models_v3 import Base, Consultation, Patient, User
from backend.app.db.session import get_db as session_get_db
from backend.app.main import app, get_db as main_get_db
from backend.app.api.appointments import get_db as appointments_get_db
from backend.app.api.consult import get_db as consult_get_db
from backend.app.api.patient import get_db as patient_get_db
from backend.app.api.queue import get_db as queue_get_db

# ---------------------------------------------------------------------------
# Safety constants (identity enforcement, identical to the Phase 3/5 suites)
# ---------------------------------------------------------------------------

ALLOWED_DBNAME_PATTERN = r"^carepilot_conc_[0-9]{8}_[0-9]{6}$"
FORBIDDEN_TOKEN = "carepilot_v3"
STATEMENT_TIMEOUT = "15000"  # ms

PATIENT_USER_ID = 7001
PATIENT2_USER_ID = 7002
DOCTOR1_ID = 7101
DOCTOR2_ID = 7102
LOGIN_USER_ID = 7003

TZ_PLUS_0530 = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def _require_test_url():
    """Return a psycopg3 URL for an allowed disposable database, or skip."""
    raw = os.environ.get("CAREPILOT_TEST_DB_URL", "")
    if not raw:
        pytest.skip(
            "Integration test DB not configured: set CAREPILOT_TEST_DB_URL "
            "(explicit, psycopg3 dialect, disposable carepilot_conc_* database)."
        )
    url = make_url(raw.strip())
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        pytest.fail(f"SAFETY: test URL must use the psycopg3 dialect; got '{url.drivername}'")
    dbname = (url.database or "").strip()
    if not dbname:
        pytest.skip(
            "Integration test DB name not configured in CAREPILOT_TEST_DB_URL "
            "(expected disposable carepilot_conc_YYYYMMDD_HHMMSS database)."
        )
    if FORBIDDEN_TOKEN in dbname:
        pytest.fail(f"SAFETY: test database name '{dbname}' must not contain '{FORBIDDEN_TOKEN}'.")
    if not re.match(ALLOWED_DBNAME_PATTERN, dbname):
        pytest.fail(
            f"SAFETY: database name '{dbname}' does not match the allowed disposable "
            f"identity pattern {ALLOWED_DBNAME_PATTERN}"
        )
    return url


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine_url():
    return _require_test_url()


@pytest.fixture(scope="module")
def engine(engine_url):
    eng = create_engine(
        engine_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c statement_timeout={STATEMENT_TIMEOUT}",
        },
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=10,
        pool_timeout=10,
    )
    _assert_db_identity(eng, engine_url.database)
    print(f"[appointments-http] module engine bound to '{engine_url.database}'")
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


def _assert_db_identity(eng, approved_name: str) -> None:
    """Exact database identity check: connected name == approved disposable name."""
    with eng.connect() as conn:
        current = conn.execute(text("SELECT current_database()")).scalar_one()
        assert current == approved_name, (
            f"SAFETY: connected to '{current}' but the approved test DB is '{approved_name}'"
        )
        assert FORBIDDEN_TOKEN not in current, "SAFETY: forbidden target database."


@pytest.fixture(autouse=True)
def db_identity_guard(engine, engine_url):
    """Verify the EXACT database identity before every database-backed test."""
    _assert_db_identity(engine, engine_url.database)
    yield


@pytest.fixture()
def sm(engine):
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


@pytest.fixture(scope="module")
def seeded(engine):
    """users rows (doctors first, FK order), two patients, patient-linked users,
    plus one login-enabled patient user with a PBKDF2 password hash."""
    sm_ = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    patient_a = f"pchttp-{uuid.uuid4().hex[:10]}"
    patient_b = f"pchttp-{uuid.uuid4().hex[:10]}"
    salt = "http-test-salt"
    digest = hashlib.pbkdf2_hmac("sha256", b"correct-password", salt.encode(), 100_000).hex()
    login_hash = f"pbkdf2:sha256:100000${salt}${digest}"

    with sm_() as db:
        db.add(User(id=DOCTOR1_ID, username="http-doc1", email="http-doc1@hctest.local",
                    full_name="Doctor One", role="doctor", password_hash=None, is_active=True))
        db.add(User(id=DOCTOR2_ID, username="http-doc2", email="http-doc2@hctest.local",
                    full_name="Doctor Two", role="clinician", password_hash=None, is_active=True))
        db.commit()
    with sm_() as db:
        db.add(Patient(id=patient_a, stable_eid=f"ehr:patient:{patient_a}",
                       first_name="HttpA", last_name="Patient",
                       is_demo_fixture=True, is_alive=True))
        db.add(Patient(id=patient_b, stable_eid=f"ehr:patient:{patient_b}",
                       first_name="HttpB", last_name="Patient",
                       is_demo_fixture=True, is_alive=True))
        db.commit()
    with sm_() as db:
        db.add(User(id=PATIENT_USER_ID, username="http-pat1", email="http-pat1@hctest.local",
                    full_name="Patient One", role="patient", patient_id=patient_a,
                    password_hash=None, is_active=True))
        db.add(User(id=PATIENT2_USER_ID, username="http-pat2", email="http-pat2@hctest.local",
                    full_name="Patient Two", role="patient", patient_id=patient_b,
                    password_hash=None, is_active=True))
        db.add(User(id=LOGIN_USER_ID, username="http-login", email="http-login@hctest.local",
                    full_name="Login Patient", role="patient", patient_id=patient_a,
                    password_hash=login_hash, is_active=True))
        db.commit()
    return {"patient_a": patient_a, "patient_b": patient_b}


@pytest.fixture()
def client(sm, seeded, monkeypatch):
    """TestClient over the REAL app; every router-local get_db (and the shared
    db.session get_db used by the principal loader) is re-pointed at the
    disposable engine. No other dependency is touched: HTTPBearer, pydantic
    validation, exception handlers, and principal resolution all run for real."""
    monkeypatch.setattr(settings, "auth_secret_key",
                        "test-only-secret-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "auth_token_issuer", "carepilot-appointments-http")
    monkeypatch.setattr(settings, "auth_token_ttl_minutes", 60)

    def _resolve_db():
        session = sm()
        try:
            yield session
        finally:
            session.close()

    for dep in (session_get_db, main_get_db, appointments_get_db,
                consult_get_db, patient_get_db, queue_get_db):
        app.dependency_overrides[dep] = _resolve_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Seeding helpers
# ---------------------------------------------------------------------------


def _seed_consultation(sm, patient_id, *, thread_status="approved",
                       doctor_action="approved", is_red_flag_override=False,
                       urgency_final="routine") -> str:
    cid = f"htest-{uuid.uuid4().hex[:12]}"
    with sm() as db:
        db.add(Consultation(
            id=cid,
            patient_id=patient_id,
            query_text="HTTP-layer appointment test query",
            validation_status="passed",
            thread_status=thread_status,
            is_red_flag_override=is_red_flag_override,
            is_high_priority=False,
            urgency_final=urgency_final,
            doctor_action=doctor_action,
        ))
        db.commit()
    return cid


def _login_token(http: TestClient, identifier: str, password: str) -> str:
    response = http.post("/api/auth/login", json={"identifier": identifier, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


TOKEN_CACHE: dict[int, str] = {}


def bearer(http: TestClient, user_id: int) -> dict[str, str]:
    """Real signed token (mints/verifies through the _secret() path)."""
    if user_id not in TOKEN_CACHE:
        from backend.app.core.auth import create_access_token
        TOKEN_CACHE[user_id] = create_access_token(user_id)
    return {"Authorization": f"Bearer {TOKEN_CACHE[user_id]}"}


@pytest.fixture(autouse=True)
def _clear_token_cache():
    TOKEN_CACHE.clear()
    yield
    TOKEN_CACHE.clear()


RECOMMEND_BODY = {"follow_up_window": "next 10 days", "recommendation_note": "HTTP follow-up"}


def _recommend(http, token_headers, consultation_id, body=None):
    return http.post(
        f"/api/consult/{consultation_id}/appointment-recommendation",
        headers=token_headers,
        json=body if body is not None else dict(RECOMMEND_BODY),
    )


# ---------------------------------------------------------------------------
# Authentication through the HTTP stack
# ---------------------------------------------------------------------------


def test_real_login_issues_token_and_headers_work(client, sm, seeded):
    """Part 2/3: real password verification + real token issuance through the
    full HTTP stack; the returned token then authorizes an appointment call."""
    token = _login_token(client, "http-login@hctest.local", "correct-password")
    headers = {"Authorization": f"Bearer {token}"}
    listing = client.get("/api/appointments", headers=headers)
    assert listing.status_code == 200, listing.text
    assert listing.json() == []

    # Wrong password is rejected; unknown identifiers follow the same 401 path
    # (enumeration-safe dummy hash burns the same PBKDF2 work).
    wrong = client.post("/api/auth/login",
                        json={"identifier": "http-login@hctest.local", "password": "wrong-password"})
    assert wrong.status_code == 401
    miss = client.post("/api/auth/login",
                       json={"identifier": "nobody@hctest.local", "password": "whatever"})
    assert miss.status_code == 401

    # A minted token for a nonexistent user id is rejected by DB lookback.
    from backend.app.core.auth import create_access_token
    ghost = create_access_token(999999)
    ghost_resp = client.get("/api/appointments", headers={"Authorization": f"Bearer {ghost}"})
    assert ghost_resp.status_code == 401


def test_unauthenticated_garbage_and_bad_scheme_are_401(client):
    no_token = client.get("/api/appointments")
    assert no_token.status_code == 401
    garbage = client.get("/api/appointments", headers={"Authorization": "Bearer not-a-token"})
    assert garbage.status_code == 401
    signed_but_bad_scheme = client.get(
        "/api/appointments",
        headers={"Authorization": f"Basic {TOKEN_CACHE.get(0, 'x') or 'x'}"},
    )
    assert signed_but_bad_scheme.status_code == 401
    # Legacy caller-controlled role headers grant nothing.
    fake_header = client.get("/api/appointments", headers={"X-User-Role": "doctor"})
    assert fake_header.status_code == 401


def test_unconfigured_secret_fails_closed_via_http(client, monkeypatch):
    """Part 2: with an unconfigured AUTH_SECRET_KEY, login cannot mint tokens
    and bearer verification fails closed (HTTP 503), not fail-open."""
    # 1) Empty secret in settings -> login is refused as 503.
    monkeypatch.setattr(settings, "auth_secret_key", "")
    login_attempt = client.post(
        "/api/auth/login",
        json={"identifier": "http-login@hctest.local", "password": "correct-password"},
    )
    assert login_attempt.status_code == 503
    assert login_attempt.json()["detail"] == "Local authentication is not configured"
    # 2) Placeholder-too-short secrets are likewise refused (minting side).
    monkeypatch.setattr(settings, "auth_secret_key", "short")
    assert client.post("/api/auth/login",
                       json={"identifier": "http-login@hctest.local",
                             "password": "correct-password"}).status_code == 503
    # 3) Verification side: a decode attempt under an unconfigured secret is 503.
    assert client.get(
        "/api/appointments",
        headers={"Authorization": "Bearer a.b"},
    ).status_code == 503


# ---------------------------------------------------------------------------
# Clinician-only recommendation creation
# ---------------------------------------------------------------------------


def test_clinician_recommend_creates_row_and_patient_list(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    cid = _seed_consultation(sm, seeded["patient_a"])
    response = _recommend(client, doctor, cid)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["status"] == "recommended"
    assert row["consultation_id"] == cid
    assert row["patient_id"] == seeded["patient_a"]      # server-derived, never caller-supplied
    assert row["doctor_user_id"] == DOCTOR1_ID           # server-verified principal
    assert row["recommended_at"] and "T" in row["recommended_at"]
    # 13 serialized fields (honest schema contract)
    assert set(row) == {"appointment_id", "consultation_id", "patient_id", "doctor_user_id",
                        "status", "proposed_start_at", "follow_up_window",
                        "recommendation_note", "patient_response_note",
                        "recommended_at", "patient_responded_at", "created_at", "updated_at"}

    # Patient A sees the row; a clinician who did not create it does not.
    pat_headers = bearer(client, PATIENT_USER_ID)
    mine = client.get("/api/appointments", headers=pat_headers)
    assert mine.status_code == 200
    assert [r["appointment_id"] for r in mine.json()] == [row["appointment_id"]]

    other_doc = bearer(client, DOCTOR2_ID)
    theirs = client.get("/api/appointments", headers=other_doc)
    assert theirs.status_code == 200 and theirs.json() == []

    other_patient = bearer(client, PATIENT2_USER_ID)
    foreign = client.get("/api/appointments", headers=other_patient)
    assert foreign.status_code == 200 and foreign.json() == []


def test_patient_cannot_recommend_or_cancel(client, sm, seeded):
    """Patients can neither create recommendations (role gate) nor cancel."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    patient = bearer(client, PATIENT_USER_ID)
    assert _recommend(client, patient, cid).status_code == 403

    # A clinician passes the role gate; an unknown consultation is an honest 404.
    doctor = bearer(client, DOCTOR1_ID)
    assert _recommend(client, doctor, "missing-consultation").status_code == 404


def test_d7_guards_reject_unapproved_redflag_urgent_via_http(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    cases = [
        dict(thread_status="awaiting_doctor", doctor_action=None),
        dict(thread_status="approved", doctor_action="rejected"),
        dict(thread_status="approved", doctor_action=None),
        dict(thread_status="approved", doctor_action="approved", is_red_flag_override=True),
        dict(thread_status="approved", doctor_action="approved", urgency_final="urgent"),
        dict(thread_status="delivered", doctor_action="rejected"),
    ]
    for case in cases:
        cid = _seed_consultation(sm, seeded["patient_a"], **case)
        response = _recommend(client, doctor, cid)
        assert response.status_code == 409, (case, response.text)


def test_delivered_consultation_is_still_recommendable(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    cid = _seed_consultation(sm, seeded["patient_a"], thread_status="delivered")
    assert _recommend(client, doctor, cid).status_code == 201


def test_duplicate_creation_is_http_409_and_persists_one_row(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    cid = _seed_consultation(sm, seeded["patient_a"])
    first = _recommend(client, doctor, cid)
    assert first.status_code == 201
    second = _recommend(client, doctor, cid)
    assert second.status_code == 409, second.text
    assert second.json()["detail"] == (
        "An appointment recommendation already exists for this consultation")
    with sm() as db:
        count = db.execute(text(
            "SELECT count(*) FROM appointments WHERE consultation_id = :c"), {"c": cid}).scalar_one()
        assert count == 1


# ---------------------------------------------------------------------------
# Request validation (422) and unknown resources (404)
# ---------------------------------------------------------------------------


def test_validation_errors_are_http_422(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    cid = _seed_consultation(sm, seeded["patient_a"])

    # Window over the 100-char limit (pydantic Field through FastAPI).
    too_long = dict(RECOMMEND_BODY, follow_up_window="w" * 101)
    assert _recommend(client, doctor, cid, too_long).status_code == 422

    # Neither a proposed time nor a window.
    assert _recommend(client, doctor, cid,
                      {"follow_up_window": None}).status_code == 422  # type: ignore[arg-type]

    # Malformed body.
    assert client.post(f"/api/consult/{cid}/appointment-recommendation",
                       headers=doctor, content=b"{not json").status_code == 422

    # Response route validation: invalid response value.
    rec = _recommend(client, doctor, cid)
    assert rec.status_code == 201
    patient = bearer(client, PATIENT_USER_ID)
    assert client.post(f"/api/appointments/{rec.json()['appointment_id']}/response",
                       headers=patient,
                       json={"response": "maybe"}).status_code == 422

    # Unknown appointment id -> 404.
    assert client.post("/api/appointments/nope-missing-id/response", headers=patient,
                       json={"response": "confirm"}).status_code == 404


# ---------------------------------------------------------------------------
# Serialization incl. timezone-aware timestamps (D1)
# ---------------------------------------------------------------------------


def test_serialization_aware_and_naive_instants_roundtrip(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    patient = bearer(client, PATIENT_USER_ID)

    aware_dt = datetime.datetime(2026, 11, 5, 10, 30, 0, tzinfo=TZ_PLUS_0530)
    resp_aware = _recommend(client, doctor, _seed_consultation(sm, seeded["patient_a"]),
                            {"proposed_start_at": aware_dt.isoformat(),
                             "follow_up_window": None})  # type: ignore[arg-type]
    assert resp_aware.status_code == 201, resp_aware.text
    aware_row = resp_aware.json()
    # Returned instant: ISO-8601 with an explicit offset
    returned = datetime.datetime.fromisoformat(aware_row["proposed_start_at"])
    assert returned.tzinfo is not None
    assert returned.astimezone(datetime.timezone.utc) == aware_dt.astimezone(datetime.timezone.utc)
    # Audit timestamps remain naive UTC (no offset suffix) — D1 convention.
    for naive_field in ("recommended_at", "created_at", "updated_at"):
        parsed = datetime.datetime.fromisoformat(aware_row[naive_field])
        assert parsed.tzinfo is None, naive_field

    naive_val = "2026-12-02T09:45:00"          # interpreted as UTC by the route (D1)
    resp_naive = _recommend(client, doctor, _seed_consultation(sm, seeded["patient_a"]),
                            {"proposed_start_at": naive_val,
                             "follow_up_window": None})  # type: ignore[arg-type]
    assert resp_naive.status_code == 201
    naive_row = resp_naive.json()
    stored = datetime.datetime.fromisoformat(naive_row["proposed_start_at"])
    assert stored.tzinfo is not None
    assert stored.astimezone(datetime.timezone.utc) == datetime.datetime(
        2026, 12, 2, 9, 45, 0, tzinfo=datetime.timezone.utc)

    # Round trip through GET: patient list returns the same instants.
    listing = client.get("/api/appointments", headers=patient).json()
    by_id = {r["appointment_id"]: r for r in listing}
    assert datetime.datetime.fromisoformat(by_id[aware_row["appointment_id"]]["proposed_start_at"]
                                           ).astimezone(datetime.timezone.utc) == (
        aware_dt.astimezone(datetime.timezone.utc))
    assert datetime.datetime.fromisoformat(by_id[naive_row["appointment_id"]]["proposed_start_at"]
                                           ).astimezone(datetime.timezone.utc) == datetime.datetime(
        2026, 12, 2, 9, 45, 0, tzinfo=datetime.timezone.utc)


# ---------------------------------------------------------------------------
# Patient ownership + full lifecycle through HTTP
# ---------------------------------------------------------------------------


def test_full_lifecycle_confirm_conflict_idempotent_cancel_chain(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    patient_a = bearer(client, PATIENT_USER_ID)
    patient_b = bearer(client, PATIENT2_USER_ID)
    other_doctor = bearer(client, DOCTOR2_ID)

    cid = _seed_consultation(sm, seeded["patient_a"])
    created = _recommend(client, doctor, cid)
    assert created.status_code == 201
    appt = created.json()["appointment_id"]

    # Patient B cannot respond to (or see) patient A's row.
    foreign_response = client.post(f"/api/appointments/{appt}/response", headers=patient_b,
                                   json={"response": "confirm"})
    assert foreign_response.status_code == 403
    assert foreign_response.json()["detail"] == (
        "Forbidden: appointment is not linked to your patient record")
    assert all(r["appointment_id"] != appt for r in
               client.get("/api/appointments", headers=patient_b).json())
    # Patient B cannot cancel either — the clinician-only ROLE gate fires first.
    patient_cancel = client.post(f"/api/appointments/{appt}/cancel", headers=patient_b)
    assert patient_cancel.status_code == 403
    assert patient_cancel.json()["detail"] == "Clinician access required"
    # A DIFFERENT clinician passes the role gate but fails the D3 owner check.
    other_cancel = client.post(f"/api/appointments/{appt}/cancel", headers=other_doctor)
    assert other_cancel.status_code == 403
    assert other_cancel.json()["detail"] == (
        "Only the clinician who created the recommendation may cancel it")

    # Confirm persists.
    confirmed = client.post(f"/api/appointments/{appt}/response", headers=patient_a,
                            json={"response": "confirm", "response_note": "Works."})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "patient_confirmed"
    assert confirmed.json()["patient_responded_at"] is not None
    # Conflicting decline is a 409 that names the recorded state honestly.
    conflict = client.post(f"/api/appointments/{appt}/response", headers=patient_a,
                           json={"response": "decline"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == (
        "Appointment response already recorded as 'patient_confirmed'; "
        "a conflicting response is not allowed")
    # Identical repeat is idempotent 200 with unchanged note.
    repeat = client.post(f"/api/appointments/{appt}/response", headers=patient_a,
                         json={"response": "confirm"})
    assert repeat.status_code == 200
    assert repeat.json()["patient_response_note"] == "Works."

    # Owner cancels from patient_confirmed (allowed), repeat-cancel idempotent.
    cancel1 = client.post(f"/api/appointments/{appt}/cancel", headers=doctor)
    assert cancel1.status_code == 200 and cancel1.json()["status"] == "cancelled"
    cancel2 = client.post(f"/api/appointments/{appt}/cancel", headers=doctor)
    assert cancel2.status_code == 200 and cancel2.json()["status"] == "cancelled"
    # Responses are now refused (state is terminal 'cancelled').
    cancelled_response = client.post(f"/api/appointments/{appt}/response", headers=patient_a,
                                     json={"response": "confirm"})
    assert cancelled_response.status_code == 409
    assert cancelled_response.json()["detail"] == (
        "Appointment response already recorded as 'cancelled'; "
        "a conflicting response is not allowed")
    assert client.post(f"/api/appointments/{appt}/response", headers=patient_a,
                       json={"response": "decline"}).status_code == 409


def test_decline_first_then_confirm_conflict_and_cancelled_decline(client, sm, seeded):
    doctor = bearer(client, DOCTOR1_ID)
    patient_a = bearer(client, PATIENT_USER_ID)

    cid_d = _seed_consultation(sm, seeded["patient_a"])
    declined_row = _recommend(client, doctor, cid_d).json()
    resp = client.post(f"/api/appointments/{declined_row['appointment_id']}/response",
                       headers=patient_a,
                       json={"response": "decline", "response_note": "Not now."})
    assert resp.status_code == 200 and resp.json()["status"] == "patient_declined"
    late_confirm = client.post(f"/api/appointments/{declined_row['appointment_id']}/response",
                               headers=patient_a, json={"response": "confirm"})
    assert late_confirm.status_code == 409
    assert late_confirm.json()["detail"] == (
        "Appointment response already recorded as 'patient_declined'; "
        "a conflicting response is not allowed")
    # Cancelling a declined recommendation is refused for the owner too.
    late_cancel = client.post(f"/api/appointments/{declined_row['appointment_id']}/cancel",
                              headers=doctor)
    assert late_cancel.status_code == 409

    cid_r = _seed_consultation(sm, seeded["patient_a"])
    recommended_row = _recommend(client, doctor, cid_r).json()
    cancel_from_recommended = client.post(
        f"/api/appointments/{recommended_row['appointment_id']}/cancel", headers=doctor)
    assert cancel_from_recommended.status_code == 200
    assert cancel_from_recommended.json()["status"] == "cancelled"
    assert cancel_from_recommended.json()["patient_responded_at"] is None


# ---------------------------------------------------------------------------
# Truthful responses for unavailable features (Module 2 stubs)
# ---------------------------------------------------------------------------


def test_module2_appointment_request_stubs_stay_truthful_503(client, sm, seeded):
    clinician = bearer(client, DOCTOR1_ID)
    patient = bearer(client, PATIENT_USER_ID)

    get_resp = client.get("/api/appointments/requests", headers=clinician)
    assert get_resp.status_code == 503
    assert get_resp.json()["detail"] == "Appointment persistence is not configured"

    quoted = client.get("/api/appointments/requests", headers=patient)
    assert quoted.status_code == 403   # patients cannot read the doctor queue

    create_resp = client.post(
        "/api/appointments/requests",
        headers=patient,
        params={"patient_id": seeded["patient_a"], "request_type": "new",
                "requested_date": "2026-11-10", "requested_time": "morning",
                "reason": "Need a follow-up"},
    )
    assert create_resp.status_code == 503
    assert create_resp.json()["detail"] == "Appointment persistence is not configured"

    foreign_create = client.post(
        "/api/appointments/requests",
        headers=patient,
        params={"patient_id": seeded["patient_b"], "request_type": "new",
                "requested_date": "2026-11-10", "requested_time": "morning",
                "reason": "Not mine"},
    )
    assert foreign_create.status_code == 403   # ownership check runs BEFORE the stub refusal

    respond = client.put("/api/appointments/requests/req-1/respond",
                         headers=clinician, params={"action": "approve"})
    assert respond.status_code == 503
    assert respond.json()["detail"] == "Appointment persistence is not configured"
