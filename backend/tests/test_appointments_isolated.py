"""
D:\\CarePilotAI\\backend\\tests\\test_appointments_isolated.py

Isolated PostgreSQL tests for the authorized appointment recommendation
workflow (model + routes in backend/app/api/appointments.py), executed ONLY
against an explicitly supplied disposable test database. carepilot_v3 is
never touched, no application .env is read, and no ChromaDB client is ever
initialized.

Hard safety model (identical to backend/tests/test_lifecycle_concurrency.py):
- CAREPILOT_TEST_DB_URL must be explicitly supplied; absence skips the module.
- The URL must use the psycopg3 dialect explicitly.
- The database name must match ^carepilot_conc_[0-9]{8}_[0-9]{6}$ and never
  contain 'carepilot_v3'. A mismatch FAILS the module before any connection.
- After connecting, SELECT current_database() must equal the approved name.
- The REAL route functions run the actual transaction code (SELECT ... FOR
  UPDATE, guarded transitions, single commit, IntegrityError -> 409 mapping)
  with server-verified principals; wait times are hard-bounded.
- Every session opened in a test is closed deterministically so the module
  teardown can drop the schema without lock contention.

Run:
    $env:CAREPILOT_TEST_DB_URL = "postgresql+psycopg://postgres:<pw>@localhost:5432/carepilot_conc_<stamp>"
    .\\.venv\\Scripts\\python.exe -m pytest backend/tests/test_appointments_isolated.py -v
"""
from __future__ import annotations

import datetime
import os
import re
import threading
import uuid

import pytest
import sqlalchemy
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.api.appointments import (
    AppointmentRecommendationRequest,
    PatientResponseRequest,
    _rollback_integrity,
    cancel_appointment,
    create_appointment_recommendation,
    list_appointments,
    respond_to_appointment,
)
from backend.app.core.auth import (
    Principal,
    create_access_token,
    get_current_principal,
    require_clinician,
    require_patient,
)
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Appointment, Base, Consultation, Patient, User

# ---------------------------------------------------------------------------
# Safety constants (copied from the Phase 3 template)
# ---------------------------------------------------------------------------

ALLOWED_DBNAME_PATTERN = r"^carepilot_conc_[0-9]{8}_[0-9]{6}$"
FORBIDDEN_TOKEN = "carepilot_v3"
STATEMENT_TIMEOUT = "15000"  # ms — bounded lock waits; a stuck test fails loudly

# Explicit integer PKs for fixture users (disposable DB is fresh; nothing else
# seeds users in this module).
DOCTOR1_ID, DOCTOR2_ID, PATIENT_USER_ID = 5001, 5002, 6001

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
        pytest.fail(
            f"SAFETY: test URL must use the psycopg3 dialect; got '{url.drivername}'"
        )
    dbname = (url.database or "").strip()
    if not dbname:
        pytest.skip(
            "Integration test DB name not configured in CAREPILOT_TEST_DB_URL "
            "(expected disposable carepilot_conc_YYYYMMDD_HHMMSS database)."
        )
    if FORBIDDEN_TOKEN in dbname:
        pytest.fail(
            f"SAFETY: test database name '{dbname}' must not contain '{FORBIDDEN_TOKEN}'."
        )
    if not re.match(ALLOWED_DBNAME_PATTERN, dbname):
        pytest.fail(
            f"SAFETY: database name '{dbname}' does not match the allowed disposable "
            f"identity pattern {ALLOWED_DBNAME_PATTERN}"
        )
    return url


def _invoke(route_fn, **kwargs):
    """Execute an API call. These routes are plain sync functions."""
    return route_fn(**kwargs)


def _sqlstate(exc: IntegrityError) -> str | None:
    """psycopg3 exception SQLSTATE (psycopg2 exposed .pgcode; accept both)."""
    orig = getattr(exc, "orig", None)
    return getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)


def _call_route(sm, fn, principal):
    """Invoke a route closure with a deterministically-closed session."""
    with sm() as db:
        return fn(db, principal)



# ---------------------------------------------------------------------------
# Database fixtures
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
    with eng.connect() as conn:
        current = conn.execute(text("SELECT current_database()")).scalar_one()
        assert current == engine_url.database, (
            f"SAFETY: connected to '{current}' but the approved test DB is "
            f"'{engine_url.database}'; stopping."
        )
        assert FORBIDDEN_TOKEN not in current, "SAFETY: forbidden target database."
    print(
        "[appointments-isolated] connected to disposable DB "
        f"'{engine_url.database}' (sqlalchemy {sqlalchemy.__version__})"
    )
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture()
def sm(engine):
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def seeded(engine):
    """users rows exist BEFORE any appointment insert so the doctor_user_id FK
    targets resolve (D6); two linked patients for isolation tests."""
    sm_ = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    patient_a = f"pctest-{uuid.uuid4().hex[:10]}"
    patient_b = f"pctest-{uuid.uuid4().hex[:10]}"
    with sm_() as db:
        # Order matters for FKs: doctors first (no patient dependency), then
        # patients, then the patient-linked user whose users.patient_id FK
        # points at a patients row.
        db.add(User(id=DOCTOR1_ID, username="appt-doc1", email="appt-doc1@ctest.local",
                    full_name="Doctor One", role="doctor", password_hash=None, is_active=True))
        db.add(User(id=DOCTOR2_ID, username="appt-doc2", email="appt-doc2@ctest.local",
                    full_name="Doctor Two", role="clinician", password_hash=None, is_active=True))
        db.commit()
    with sm_() as db:
        db.add(Patient(
            id=patient_a,
            stable_eid=f"ehr:patient:{patient_a}",
            first_name="CtestA",
            last_name="Patient",
            is_demo_fixture=True,
            is_alive=True,
        ))
        db.add(Patient(
            id=patient_b,
            stable_eid=f"ehr:patient:{patient_b}",
            first_name="CtestB",
            last_name="Patient",
            is_demo_fixture=True,
            is_alive=True,
        ))
        db.commit()
    with sm_() as db:
        db.add(User(id=PATIENT_USER_ID, username="appt-pat1", email="appt-pat1@ctest.local",
                    full_name="Patient User One", role="patient",
                    patient_id=patient_a, password_hash=None, is_active=True))
        db.commit()
    return {"patient_a": patient_a, "patient_b": patient_b}


def _seed_consultation(sm, patient_id, *, thread_status="approved",
                       doctor_action="approved", is_red_flag_override=False,
                       urgency_final="routine") -> str:
    cid = f"actest-{uuid.uuid4().hex[:12]}"
    with sm() as db:
        db.add(Consultation(
            id=cid,
            patient_id=patient_id,
            query_text="Appointment isolation test query",
            validation_status="passed",
            thread_status=thread_status,
            is_red_flag_override=is_red_flag_override,
            is_high_priority=False,
            urgency_final=urgency_final,
            doctor_action=doctor_action,
        ))
        db.commit()
    return cid


def _principal(role: str, patient_id: str | None, user_id: int) -> Principal:
    return Principal(
        user_id=user_id,
        username="apptest-user",
        role=role,
        patient_id=patient_id,
        full_name="Appointment Test User",
    )


def _doctor_principal(user_id: int = DOCTOR1_ID) -> Principal:
    role = "doctor" if user_id == DOCTOR1_ID else "clinician"
    return _principal(role, None, user_id)


def _patient_principal(patient_id, user_id: int = PATIENT_USER_ID) -> Principal:
    return _principal("patient", patient_id, user_id)


def _recommend(cid: str, *, proposed_start_at=None, follow_up_window="within 2 weeks"):
    def _call(db: Session, principal):
        return _invoke(
            create_appointment_recommendation,
            consultation_id=cid,
            req=AppointmentRecommendationRequest(
                proposed_start_at=proposed_start_at,
                follow_up_window=follow_up_window,
                recommendation_note="Routine follow-up recommendation.",
            ),
            db=db,
            principal=principal,
        )

    return _call


def _response(appt_id: str, response: str, note: str | None = None):
    def _call(db: Session, principal):
        return _invoke(
            respond_to_appointment,
            appointment_id=appt_id,
            req=PatientResponseRequest(response=response, response_note=note),
            db=db,
            principal=principal,
        )

    return _call


def _cancel(appt_id: str):
    def _call(db: Session, principal):
        return _invoke(
            cancel_appointment,
            appointment_id=appt_id,
            db=db,
            principal=principal,
        )

    return _call


def _run_concurrently(sm, calls, timeout=15.0):
    """Run two route calls at the same time, each with its OWN session/thread.
    Sessions close deterministically at worker exit (lock hygiene)."""
    barrier = threading.Barrier(2)
    results: dict = {}

    def worker(name, fn, principal):
        try:
            with sm() as db:
                barrier.wait(timeout=10)
                try:
                    results[name] = ("ok", fn(db, principal))
                finally:
                    db.rollback()   # release any un-committed FOR UPDATE lock
        except Exception as exc:  # HTTPException or driver/lock failure
            results[name] = ("err", exc)

    threads = [
        threading.Thread(target=worker, name=name, args=(name, fn, principal), daemon=True)
        for name, (fn, principal) in calls.items()
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=timeout)
        assert not t.is_alive(), f"Thread '{t.name}' exceeded the {timeout}s bounded wait."
    return results


# ---------------------------------------------------------------------------
# Schema / prerequisite behavior in the disposable database
# ---------------------------------------------------------------------------


def test_schema_objects_match_approved_v1(engine):
    """Migration-verification checklist enforced against model create_all:
    TIMESTAMPTZ column, named UNIQUE, 3 named CHECKs, and the PK plus both
    named indexes and the implicit unique index of the named UNIQUE."""
    with engine.connect() as conn:
        (dtype,) = conn.execute(text(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name='appointments' "
            "AND column_name='proposed_start_at'"
        )).fetchone()
        assert dtype == "timestamp with time zone", dtype

        constraints = {
            name: kind
            for name, kind in conn.execute(text(
                "SELECT conname, contype FROM pg_constraint "
                "WHERE conrelid = to_regclass('public.appointments')"
            )).fetchall()
        }
        assert constraints.get("uq_appointments_consultation_id") == "u"
        for want in ("ck_appointments_status",
                     "ck_appointments_time_or_window",
                     "ck_appointments_patient_response_time"):
            assert constraints.get(want) == "c", (want, constraints)

        indexes = {
            name
            for (name,) in conn.execute(text(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname='public' AND tablename='appointments'"
            )).fetchall()
        }
        assert indexes == {
            "appointments_pkey",
            "uq_appointments_consultation_id",   # implicit index of the named UNIQUE constraint
            "idx_appointments_patient_status",
            "idx_appointments_doctor_status",
        }, indexes


def test_direct_constraint_violations(engine, sm, seeded):
    """Constraint behavior: PostgreSQL rejects direct violations of each named
    constraint (fail-closed; SQLSTATE verified per violation)."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    base = dict(
        id=str(uuid.uuid4()),
        patient_id=seeded["patient_a"],
        doctor_user_id=DOCTOR1_ID,
        consultation_id=cid,
        follow_up_window="within 2 weeks",
        recommended_at=datetime.datetime.utcnow(),
    )
    with sm() as db:
        db.add(Appointment(**base))
        db.commit()

    with sm() as db:
        db.add(Appointment(**{**base, "id": str(uuid.uuid4())}))
        with pytest.raises(IntegrityError) as ei:
            db.commit()
        assert _sqlstate(ei.value) == "23505"

    # status outside the four-state vocabulary ('completed' excluded in v1)
    with sm() as db:
        db.add(Appointment(**{**base, "id": str(uuid.uuid4()),
                              "consultation_id": _seed_consultation(sm, seeded["patient_a"]),
                              "status": "completed"}))
        with pytest.raises(IntegrityError) as ei:
            db.commit()
        assert _sqlstate(ei.value) == "23514"

    # neither proposed_start_at nor a non-empty window
    with sm() as db:
        db.add(Appointment(**{**base, "id": str(uuid.uuid4()),
                              "consultation_id": _seed_consultation(sm, seeded["patient_a"]),
                              "follow_up_window": "   "}))
        with pytest.raises(IntegrityError) as ei:
            db.commit()
        assert _sqlstate(ei.value) == "23514"

    # patient-decided state without a response timestamp
    with sm() as db:
        db.add(Appointment(**{**base, "id": str(uuid.uuid4()),
                              "consultation_id": _seed_consultation(sm, seeded["patient_a"]),
                              "status": "patient_confirmed"}))
        with pytest.raises(IntegrityError) as ei:
            db.commit()
        assert _sqlstate(ei.value) == "23514"

    # FK to a nonexistent users row
    with sm() as db:
        db.add(Appointment(**{**base, "id": str(uuid.uuid4()),
                              "consultation_id": _seed_consultation(sm, seeded["patient_a"]),
                              "doctor_user_id": 999999}))
        with pytest.raises(IntegrityError) as ei:
            db.commit()
        assert _sqlstate(ei.value) == "23503"


# ---------------------------------------------------------------------------
# Creation, duplicates, guards
# ---------------------------------------------------------------------------


def test_valid_recommendation_visible_to_owning_patient(sm, seeded):
    """Valid recommendation persists; the owning patient can list it (D7
    allows both 'approved' and 'delivered' consultation states; D1 serializes
    an aware proposal time with its UTC offset)."""
    cid_approved = _seed_consultation(sm, seeded["patient_a"], thread_status="approved")
    cid_delivered = _seed_consultation(sm, seeded["patient_a"], thread_status="delivered")

    aware = datetime.datetime(2026, 11, 5, 10, 30, 0, tzinfo=TZ_PLUS_0530)
    out_a = _call_route(sm,
                        _recommend(cid_approved, follow_up_window="next 10 days"),
                        _doctor_principal())
    out_b = _call_route(sm,
                        _recommend(cid_delivered, proposed_start_at=aware, follow_up_window=None),
                        _doctor_principal(DOCTOR2_ID))

    assert out_a.status == "recommended"
    assert out_a.appointment_id and out_a.consultation_id == cid_approved
    assert out_a.doctor_user_id == DOCTOR1_ID
    assert out_a.follow_up_window == "next 10 days"
    assert out_b.status == "recommended"
    assert out_b.proposed_start_at is not None and "T" in out_b.proposed_start_at

    listing = _call_route(sm, lambda db, _p: list_appointments(
        db=db, principal=_patient_principal(seeded["patient_a"])), None)
    ids = {row.appointment_id for row in listing}
    assert out_a.appointment_id in ids and out_b.appointment_id in ids


def test_duplicate_recommendation_409(sm, seeded):
    """Duplicate (sequential) recommendation → 409 and exactly one row."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    rec = _recommend(cid, follow_up_window="next 10 days")
    doctor = _doctor_principal()
    out = _call_route(sm, rec, doctor)
    assert out.status == "recommended"
    with pytest.raises(HTTPException) as ei:
        _call_route(sm, rec, doctor)
    assert ei.value.status_code == 409
    with sm() as db:
        assert db.query(Appointment).filter(Appointment.consultation_id == cid).count() == 1


def test_concurrent_duplicate_recommendation(sm, seeded):
    """Concurrent creation: exactly one commit wins, the other receives an
    honest 409; exactly one row exists afterwards."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    rec = _recommend(cid, follow_up_window="next 10 days")
    results = _run_concurrently(sm, {
        "recommender1": (rec, _doctor_principal()),
        "recommender2": (rec, _doctor_principal(DOCTOR2_ID)),
    })
    winners = [n for n, (kind, _) in results.items() if kind == "ok"]
    losers_409 = [n for n, (kind, v) in results.items()
                  if kind == "err" and getattr(v, "status_code", None) == 409]
    assert len(winners) == 1, f"expected exactly one winner; got {results}"
    assert len(losers_409) == 1, f"expected exactly one 409; got {results}"
    with sm() as db:
        assert db.query(Appointment).filter(Appointment.consultation_id == cid).count() == 1


def test_integrity_error_maps_to_409_and_rolls_back(sm, seeded):
    """IntegrityError contract: a REAL unique-constraint violation is
    translated by _rollback_integrity into HTTP 409 (the duplicate-specific
    message) with a rollback — no fabricated success, no 500."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    rec = _recommend(cid, follow_up_window="next 10 days")
    _call_route(sm, rec, _doctor_principal())

    session = sm()
    try:
        session.add(Appointment(
            id=str(uuid.uuid4()),
            patient_id=seeded["patient_a"],
            doctor_user_id=DOCTOR1_ID,
            consultation_id=cid,
            follow_up_window="another window",
        ))
        with pytest.raises(IntegrityError) as ei:
            session.commit()
        assert _sqlstate(ei.value) == "23505"
        http_exc = _rollback_integrity(session, ei.value)
        assert http_exc.status_code == 409, http_exc
        assert http_exc.detail == (
            "An appointment recommendation already exists for this consultation")
    finally:
        session.rollback()
        session.close()
    with sm() as db:
        assert db.query(Appointment).filter(Appointment.consultation_id == cid).count() == 1


def test_invalid_states_and_red_flag_urgent_rejected(sm, seeded):
    """D7 guards: unapproved/rejected/bad-action states, red-flag override and
    urgent consultations are refused; no row is persisted."""
    cases = [
        dict(thread_status="awaiting_doctor", doctor_action=None),
        dict(thread_status="rejected", doctor_action="rejected"),
        dict(thread_status="approved", doctor_action="rejected"),
        dict(thread_status="approved", doctor_action=None),
        dict(thread_status="approved", doctor_action="approved",
             is_red_flag_override=True),
        dict(thread_status="approved", doctor_action="approved",
             urgency_final="urgent"),
        dict(thread_status="delivered", doctor_action="rejected"),
    ]
    cids = []
    doctor = _doctor_principal()
    for case in cases:
        cid = _seed_consultation(sm, seeded["patient_a"], **case)
        cids.append(cid)
        with pytest.raises(HTTPException) as ei:
            _call_route(sm, _recommend(cid, follow_up_window="next 10 days"), doctor)
        assert ei.value.status_code == 409, (cid, case, ei.value.detail)
    with sm() as db:
        stored = {row for (row,) in db.query(Appointment.consultation_id).all()}
    for cid in cids:
        assert cid not in stored, f"row persisted for guarded state {cid}"


def test_missing_time_and_window_422(sm, seeded):
    """At least one of time/window must be present (pre-validates the DB CHECK)."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    with pytest.raises(HTTPException) as ei:
        _call_route(sm, _recommend(cid, follow_up_window=None), _doctor_principal())
    assert ei.value.status_code == 422
    with sm() as db:
        assert db.query(Appointment).filter(Appointment.consultation_id == cid).count() == 0


# ---------------------------------------------------------------------------
# Patient listing isolation
# ---------------------------------------------------------------------------


def test_patients_see_only_their_own_rows(sm, seeded):
    """Cross-patient exposure is impossible; clinicians see only the rows they
    themselves recommended (module DB accumulates rows from other tests, so
    membership semantics are used)."""
    cid_a = _seed_consultation(sm, seeded["patient_a"])
    cid_b = _seed_consultation(sm, seeded["patient_b"])
    _call_route(sm, _recommend(cid_a), _doctor_principal())
    _call_route(sm, _recommend(cid_b), _doctor_principal(DOCTOR2_ID))

    list_a = _call_route(sm, lambda db, _p: list_appointments(
        db=db, principal=_patient_principal(seeded["patient_a"])), None)
    list_b = _call_route(sm, lambda db, _p: list_appointments(
        db=db, principal=_patient_principal(seeded["patient_b"])), None)
    a_rows = {row.consultation_id for row in list_a}
    b_rows = {row.consultation_id for row in list_b}
    assert cid_a in a_rows and cid_b not in a_rows
    assert cid_b in b_rows and cid_a not in b_rows

    mine = _call_route(sm, lambda db, _p: list_appointments(
        db=db, principal=_doctor_principal()), None)
    theirs = _call_route(sm, lambda db, _p: list_appointments(
        db=db, principal=_doctor_principal(DOCTOR2_ID)), None)
    mine_ids = {row.consultation_id for row in mine}
    theirs_ids = {row.consultation_id for row in theirs}
    assert cid_a in mine_ids and cid_b not in mine_ids
    assert cid_b in theirs_ids and cid_a not in theirs_ids


def test_patient_cannot_read_or_respond_foreign_row(sm, seeded):
    """A patient cannot respond to (or list) another patient's proposal; the
    server-side ownership check fires before any mutation."""
    cid_b = _seed_consultation(sm, seeded["patient_b"])
    out = _call_route(sm, _recommend(cid_b), _doctor_principal())
    with pytest.raises(HTTPException) as ei:
        _call_route(sm, _response(out.appointment_id, "confirm"),
                    _patient_principal(seeded["patient_a"]))
    assert ei.value.status_code == 403
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out.appointment_id).one()
        assert row.status == "recommended" and row.patient_responded_at is None
    list_a = _call_route(sm, lambda db, _p: list_appointments(
        db=db, principal=_patient_principal(seeded["patient_a"])), None)
    assert all(row.appointment_id != out.appointment_id for row in list_a)


# ---------------------------------------------------------------------------
# Authentication / role authorization
# ---------------------------------------------------------------------------


def test_missing_token_is_401(sm):
    """Unauthenticated principal resolution is refused (HTTP bearer is None)."""
    with sm() as db:
        with pytest.raises(HTTPException) as ei:
            get_current_principal(None, db=db)
        assert ei.value.status_code == 401


def test_real_principal_loads_from_database_and_role_gates(sm, seeded, monkeypatch):
    """Server-verified roles only: a token issued with a runtime-patched test
    secret resolves the principal from PostgreSQL users rows (never from
    client claims); unknown users are 401; role gates enforce access.
    (Same pattern as test_lifecycle_concurrency.test_principal_loading_from_real_database.)"""
    monkeypatch.setattr(settings, "auth_secret_key",
                        "test-only-secret-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "auth_token_ttl_minutes", 60)
    monkeypatch.setattr(settings, "auth_token_issuer", "carepilot-appointment-test")

    with sm() as db:
        token = create_access_token(PATIENT_USER_ID)
        cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        principal = get_current_principal(cred, db=db)
        assert principal.role == "patient"
        assert principal.patient_id == seeded["patient_a"]

        fake = create_access_token(987654321)
        with pytest.raises(HTTPException) as ei:
            get_current_principal(
                HTTPAuthorizationCredentials(scheme="Bearer", credentials=fake), db=db)
        assert ei.value.status_code == 401

    patient = _patient_principal(seeded["patient_a"])
    with pytest.raises(HTTPException) as ei:
        require_clinician(patient)
    assert ei.value.status_code == 403
    with pytest.raises(HTTPException):
        require_patient(_doctor_principal())
    assert require_patient(patient).patient_id == seeded["patient_a"]
    assert require_clinician(_doctor_principal()).is_clinician


# ---------------------------------------------------------------------------
# Patient responses: confirm / decline, idempotent vs conflicting
# ---------------------------------------------------------------------------


def test_patient_confirm_conflict_and_idempotent_repeat(sm, seeded):
    """Confirm persists an honest portal response; a conflicting later decline
    is 409 with no state change; an identical repeat is idempotent."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    out = _call_route(sm, _recommend(cid), _doctor_principal())
    appt_id = out.appointment_id
    patient = _patient_principal(seeded["patient_a"])

    confirmed = _call_route(sm, _response(appt_id, "confirm", note="Works for me."), patient)
    assert confirmed.status == "patient_confirmed"
    assert confirmed.patient_responded_at is not None
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == appt_id).one()
        assert row.status == "patient_confirmed"
        assert row.patient_response_note == "Works for me."

    with pytest.raises(HTTPException) as ei:
        _call_route(sm, _response(appt_id, "decline"), patient)
    assert ei.value.status_code == 409

    again = _call_route(sm, _response(appt_id, "confirm"), patient)
    assert again.status == "patient_confirmed"
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == appt_id).one()
        assert row.patient_response_note == "Works for me."


def test_patient_decline_then_confirm_conflict(sm, seeded):
    """Decline first; a later confirm attempt is 409 (immutable decision)."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    out = _call_route(sm, _recommend(cid), _doctor_principal())
    patient = _patient_principal(seeded["patient_a"])
    declined = _call_route(sm, _response(out.appointment_id, "decline", note="Not now."), patient)
    assert declined.status == "patient_declined"
    with pytest.raises(HTTPException) as ei:
        _call_route(sm, _response(out.appointment_id, "confirm"), patient)
    assert ei.value.status_code == 409
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out.appointment_id).one()
        assert row.status == "patient_declined"


def test_invalid_response_value_and_unknown_id(sm, seeded):
    """422 for a bad response value; 404 for unknown appointment ids."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    out = _call_route(sm, _recommend(cid), _doctor_principal())
    patient = _patient_principal(seeded["patient_a"])

    with pytest.raises(HTTPException) as ei:
        _call_route(sm, _response(out.appointment_id, "maybe"), patient)
    assert ei.value.status_code == 422

    with pytest.raises(HTTPException) as ei2:
        _call_route(sm, _response(f"nope-{uuid.uuid4().hex[:8]}", "confirm"), patient)
    assert ei2.value.status_code == 404


def test_concurrent_conflicting_responses_serialize(sm, seeded):
    """Two simultaneous responses on one row serialize under FOR UPDATE:
    exactly one terminal state wins (200) and the other receives 409; the
    persisted row matches the winner's terminal status."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    out = _call_route(sm, _recommend(cid), _doctor_principal())
    results = _run_concurrently(sm, {
        "confirmer": (_response(out.appointment_id, "confirm"),
                      _patient_principal(seeded["patient_a"])),
        "decliner": (_response(out.appointment_id, "decline"),
                     _patient_principal(seeded["patient_a"])),
    })
    winners = [v for kind, v in results.values() if kind == "ok"]
    losers_409 = [v for kind, v in results.values()
                  if kind == "err" and getattr(v, "status_code", None) == 409]
    assert len(winners) == 1, f"expected exactly one committed response; got {results}"
    assert len(losers_409) == 1, f"expected exactly one 409; got {results}"
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out.appointment_id).one()
        assert row.status == winners[0].status
        assert row.status in ("patient_confirmed", "patient_declined")


# ---------------------------------------------------------------------------
# Clinician cancellation (D3)
# ---------------------------------------------------------------------------


def test_cancel_authorization_and_invalid_transitions(sm, seeded):
    """Only the creating clinician may cancel, from 'recommended' or
    'patient_confirmed'; cancelling 'patient_declined' is 409; owner
    repeat-cancel is idempotent; other clinicians and patients get 403."""
    cid_recommended = _seed_consultation(sm, seeded["patient_a"])
    cid_declined = _seed_consultation(sm, seeded["patient_a"])
    cid_confirmed = _seed_consultation(sm, seeded["patient_a"])
    doctor = _doctor_principal()
    other_doctor = _doctor_principal(DOCTOR2_ID)
    patient = _patient_principal(seeded["patient_a"])

    rec_out = _call_route(sm, _recommend(cid_recommended), doctor)

    # Non-owner clinician → 403 (row untouched)
    with pytest.raises(HTTPException) as ei:
        _call_route(sm, _cancel(rec_out.appointment_id), other_doctor)
    assert ei.value.status_code == 403
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == rec_out.appointment_id).one()
        assert row.status == "recommended"

    # Patient attempts cancel → owner-identity mismatch inside the route → 403
    with pytest.raises(HTTPException) as ei2:
        _call_route(sm, _cancel(rec_out.appointment_id), patient)
    assert ei2.value.status_code == 403

    # Owner cancels from 'recommended'; a repeat is idempotent
    cancelled = _call_route(sm, _cancel(rec_out.appointment_id), doctor)
    assert cancelled.status == "cancelled"
    again = _call_route(sm, _cancel(rec_out.appointment_id), doctor)
    assert again.status == "cancelled"

    # Cancel from 'patient_declined' → 409
    out_d = _call_route(sm, _recommend(cid_declined), doctor)
    _call_route(sm, _response(out_d.appointment_id, "decline"), patient)
    with pytest.raises(HTTPException) as ei3:
        _call_route(sm, _cancel(out_d.appointment_id), doctor)
    assert ei3.value.status_code == 409
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out_d.appointment_id).one()
        assert row.status == "patient_declined"

    # Cancel from 'patient_confirmed' is allowed (clinician overrides their recommendation)
    out_c = _call_route(sm, _recommend(cid_confirmed), doctor)
    _call_route(sm, _response(out_c.appointment_id, "confirm"), patient)
    cancelled_c = _call_route(sm, _cancel(out_c.appointment_id), doctor)
    assert cancelled_c.status == "cancelled"


def test_patient_cannot_respond_after_cancel(sm, seeded):
    """Responses cannot be recorded on a cancelled row (either value → 409)."""
    cid = _seed_consultation(sm, seeded["patient_a"])
    out = _call_route(sm, _recommend(cid), _doctor_principal())
    _call_route(sm, _cancel(out.appointment_id), _doctor_principal())
    patient = _patient_principal(seeded["patient_a"])
    for value in ("confirm", "decline"):
        with pytest.raises(HTTPException) as ei:
            _call_route(sm, _response(out.appointment_id, value), patient)
        assert ei.value.status_code == 409
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out.appointment_id).one()
        assert row.status == "cancelled" and row.patient_responded_at is None


# ---------------------------------------------------------------------------
# Rollback / no partial state
# ---------------------------------------------------------------------------


def test_failed_commit_leaves_no_partial_state(sm, seeded):
    """A commit failure after in-memory row mutation leaves the persisted
    state untouched (Phase 3 _FailingCommitSession pattern)."""

    class _FailingCommitSession(Session):
        def commit(self):
            raise RuntimeError("injected commit failure (rollback/no-partial-state)")

    def _failing():
        return _FailingCommitSession(sm.kw["bind"], autocommit=False, autoflush=False)

    cid = _seed_consultation(sm, seeded["patient_a"])

    # Create: injected failure at commit → nothing persisted.
    failing = _failing()
    try:
        with pytest.raises(RuntimeError):
            _recommend(cid, follow_up_window="next 10 days")(failing, _doctor_principal())
    finally:
        failing.rollback()
        failing.close()
    with sm() as db:
        assert db.query(Appointment).filter(Appointment.consultation_id == cid).count() == 0

    # Response: mutation then failing commit → still 'recommended', no timestamp.
    out = _call_route(sm, _recommend(cid, follow_up_window="next 10 days"), _doctor_principal())
    failing_response = _failing()
    try:
        with pytest.raises(RuntimeError):
            _response(out.appointment_id, "confirm")(
                failing_response, _patient_principal(seeded["patient_a"]))
    finally:
        failing_response.rollback()
        failing_response.close()

    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out.appointment_id).one()
        assert row.status == "recommended"
        assert row.patient_responded_at is None
        assert row.patient_response_note is None


# ---------------------------------------------------------------------------
# Timezone serialization (approved D1)
# ---------------------------------------------------------------------------


def test_timezone_aware_roundtrip_and_naive_utc(sm, seeded):
    """D1: an aware +05:30 proposal instant round-trips as the same instant
    (TIMESTAMPTZ); naive input is interpreted as UTC explicitly; audit
    columns remain naive UTC."""
    pronto = datetime.datetime(2026, 12, 1, 15, 0, 0, tzinfo=TZ_PLUS_0530)
    cid = _seed_consultation(sm, seeded["patient_a"])
    out = _call_route(sm, _recommend(cid, proposed_start_at=pronto, follow_up_window=None),
                      _doctor_principal())
    assert "T" in out.proposed_start_at
    with sm() as db:
        row = db.query(Appointment).filter(Appointment.id == out.appointment_id).one()
        assert row.proposed_start_at.tzinfo is not None
        assert row.proposed_start_at.astimezone(datetime.timezone.utc) == pronto.astimezone(datetime.timezone.utc)
        assert row.created_at.tzinfo is None and row.recommended_at.tzinfo is None

    naive = datetime.datetime(2026, 12, 2, 9, 45, 0)
    cid2 = _seed_consultation(sm, seeded["patient_a"])
    out2 = _call_route(sm, _recommend(cid2, proposed_start_at=naive, follow_up_window=None),
                       _doctor_principal())
    with sm() as db:
        row2 = db.query(Appointment).filter(Appointment.id == out2.appointment_id).one()
        assert row2.proposed_start_at.tzinfo is not None
        expected_utc = naive.replace(tzinfo=datetime.timezone.utc)
        assert row2.proposed_start_at.astimezone(datetime.timezone.utc) == expected_utc
