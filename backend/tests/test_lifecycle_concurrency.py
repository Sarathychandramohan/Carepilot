"""
D:\\CarePilotAI\\backend\\tests\\test_lifecycle_concurrency.py

Phase 3: real PostgreSQL transaction/concurrency tests for the consultation
lifecycle, executed ONLY against an explicitly supplied disposable test
database (no application .env is read, carepilot_v3 is never touched, no
ChromaDB is initialized in any code path).

Hard safety model (Phase 3 authorization conditions 2/3/4/6):
- CAREPILOT_TEST_DB_URL must be explicitly supplied; absence skips the module.
- The URL must use the psycopg3 dialect explicitly.
- The database name must match the allowed disposable identity pattern
  ^carepilot_conc_[0-9]{8}_[0-9]{6}$ exactly, and must never contain
  'carepilot_v3'. A mismatch FAILS the module before any connection is opened.
- After connecting, SELECT current_database() must equal the approved name;
  asserted at fixture setup and in verification reads below.
- Concurrency tests call the REAL route functions
  (backend/app/api/consult.py, backend/app/api/patient.py) so the actual
  transaction code (SELECT ... FOR UPDATE, guarded transitions, single commit)
  is exercised with correctly configured principals. Route bodies use no
  awaitable work, so each worker drives its coroutine with asyncio.run() on
  its own event loop; SQLAlchemy sessions are never shared across threads.

Run:
    $env:CAREPILOT_TEST_DB_URL = "postgresql+psycopg://postgres:<pw>@localhost:5432/carepilot_conc_<stamp>"
    .\\.venv\\Scripts\\python.exe -m pytest backend/tests/test_lifecycle_concurrency.py -v
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import inspect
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
from sqlalchemy.orm import Session, sessionmaker

from backend.app.api.consult import (
    DoctorReviewRequest,
    deliver_consultation,
    submit_doctor_review,
)
from backend.app.api.patient import get_patient_consultation
from backend.app.core.auth import (
    Principal,
    authorize_patient,
    create_access_token,
    get_current_principal,
)
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Base, Consultation, Patient, User

# ---------------------------------------------------------------------------
# Safety constants
# ---------------------------------------------------------------------------

ALLOWED_DBNAME_PATTERN = r"^carepilot_conc_[0-9]{8}_[0-9]{6}$"
FORBIDDEN_TOKEN = "carepilot_v3"
STATEMENT_TIMEOUT = "15000"  # ms — bounded lock waits; a stuck test fails loudly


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
    # Hard fail (not skip) BEFORE any connection is opened when identity is wrong.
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
    """Execute an API call; async route bodies have no awaits, so a private
    event loop per call is sufficient and thread-safe. Handles both async
    route functions and plain wrappers that return awaitables."""
    result = route_fn(**kwargs)
    if inspect.iscoroutine(result):
        return asyncio.run(result)
    return result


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
        # Runtime verification: disposable identity positively confirmed post-connect.
        current = conn.execute(text("SELECT current_database()")).scalar_one()
        assert current == engine_url.database, (
            f"SAFETY: connected to '{current}' but the approved test DB is "
            f"'{engine_url.database}'; stopping."
        )
        assert FORBIDDEN_TOKEN not in current, "SAFETY: forbidden target database."
    print(
        "[lifecycle-concurrency] connected to disposable DB "
        f"'{engine_url.database}' (sqlalchemy {sqlalchemy.__version__})"
    )
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture()
def sessionmaker_test(engine):
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


# ---------------------------------------------------------------------------
# Seeds and helpers
# ---------------------------------------------------------------------------


def _principal(role: str, patient_id: str | None, user_id: int = 1) -> Principal:
    from backend.app.core.auth import CLINICIAN_ROLES

    assert role in CLINICIAN_ROLES | {"patient"}
    return Principal(
        user_id=user_id,
        username="ctest-user",
        role=role,
        patient_id=patient_id,
        full_name="Concurrency Test",
    )


def _seed(sm, *, status: str, patient_id: str, bits: dict) -> str:
    """Insert one consultation in the requested lifecycle state; returns its ID."""
    cid = f"ctest-{uuid.uuid4().hex[:12]}"
    with sm() as db:
        db.add(
            Consultation(
                id=cid,
                patient_id=patient_id,
                query_text="Concurrency test query",
                validation_status=bits.get("validation_status", "passed"),
                thread_status=status,
                is_red_flag_override=False,
                is_high_priority=False,
                ai_draft_json=(
                    {"sentences": [{"text": "Draft sentence.", "citations": []}]}
                    if status == "awaiting_doctor"
                    else None
                ),
                final_response=bits.get("final_response"),
                doctor_action=bits.get("doctor_action"),
                delivered_at=bits.get("delivered_at"),
                reject_reason=bits.get("reject_reason"),
            )
        )
        db.commit()
    return cid


def _run_concurrently(sm, calls, timeout=15.0):
    """Run two route calls at the same time, each with its OWN session/thread."""
    barrier = threading.Barrier(2)
    results: dict = {}

    def worker(name, fn, principal_kwargs):
        try:
            with sm() as db:
                principal = _principal(**principal_kwargs)
                barrier.wait(timeout=10)
                results[name] = ("ok", _invoke(fn, db=db, principal=principal))
        except Exception as exc:  # HTTPException or injected failure
            results[name] = ("err", exc)

    threads = [
        threading.Thread(target=worker, name=name, args=(name, fn, principal_kw), daemon=True)
        for name, (fn, principal_kw) in calls.items()
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=timeout)
        assert not t.is_alive(), f"Thread '{t.name}' exceeded the {timeout}s bounded wait."
    return results


def _review_fn(cid: str, action: str, final_response, reject_reason=None):
    def _call(db: Session, principal):
        return submit_doctor_review(
            consultation_id=cid,
            req=DoctorReviewRequest(
                doctor_action=action,
                final_response=final_response,
                reject_reason=reject_reason,
                doctor_review_seconds=5,
            ),
            db=db,
            _principal=principal,
        )

    return _call


def _deliver_fn(cid: str):
    def _call(db: Session, principal):
        return deliver_consultation(consultation_id=cid, db=db, _principal=principal)

    return _call


@pytest.fixture(scope="module")
def patients(engine):
    """Two synthetic patients for this module run; uniquely prefixed IDs."""
    sm = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    patient_a = f"pctest-{uuid.uuid4().hex[:10]}"
    patient_b = f"pctest-{uuid.uuid4().hex[:10]}"
    with sm() as db:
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
    return {"patient_a": patient_a, "patient_b": patient_b}


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------


def test_two_concurrent_approvals(sessionmaker_test, patients):
    """Exactly one committed review; the second sees committed state and gets 409."""
    cid = _seed(sessionmaker_test, status="awaiting_doctor",
                patient_id=patients["patient_a"], bits={})
    results = _run_concurrently(sessionmaker_test, {
        "approver1": (_review_fn(cid, "approved", "Response A"),
                      {"role": "doctor", "patient_id": None, "user_id": 1}),
        "approver2": (_review_fn(cid, "approved", "Response B"),
                      {"role": "clinician", "patient_id": None, "user_id": 2}),
    })
    winners = [name for name, (kind, _) in results.items() if kind == "ok"]
    losers = [name for name, (kind, value) in results.items()
              if kind == "err" and getattr(value, "status_code", None) == 409]
    assert len(winners) == 1, f"expected exactly one winning review; got {results}"
    assert len(losers) == 1, f"expected exactly one 409; got {results}"
    with sessionmaker_test() as check:
        row = check.query(Consultation).filter(Consultation.id == cid).first()
        assert row.thread_status == "approved"
        assert row.doctor_action == "approved"
        assert (row.final_response or "").strip() in {"Response A", "Response B"}
        assert row.doctor_reviewed_at is not None
        # No loser artifact persisted.
        assert row.doctor_action != "rejected"
        assert row.reject_reason is None


def test_concurrent_approve_and_reject(sessionmaker_test, patients):
    """Approve-vs-reject cannot both commit; the final state is mutually exclusive."""
    cid = _seed(sessionmaker_test, status="awaiting_doctor",
                patient_id=patients["patient_a"], bits={})
    results = _run_concurrently(sessionmaker_test, {
        "approver": (_review_fn(cid, "approved", "Approve text"),
                     {"role": "doctor", "patient_id": None}),
        "rejecter": (_review_fn(cid, "rejected", None, reject_reason="other"),
                     {"role": "clinician", "patient_id": None, "user_id": 2}),
    })
    winner_action = None
    for name, (kind, value) in results.items():
        if kind == "ok":
            winner_action = value.doctor_action
        else:
            assert getattr(value, "status_code", None) == 409, f"unexpected loser error: {value}"
    assert winner_action in ("approved", "edited", "rejected")
    with sessionmaker_test() as check:
        row = check.query(Consultation).filter(Consultation.id == cid).first()
        if row.thread_status == "approved":
            assert row.doctor_action in ("approved", "edited")
            assert (row.final_response or "").strip() == "Approve text"
            assert row.reject_reason is None
        elif row.thread_status == "rejected":
            assert row.doctor_action == "rejected"
            assert row.final_response is None
            assert row.reject_reason == "other"
        else:
            pytest.fail("contract violation: final state must be approved or rejected, "
                        f"got '{row.thread_status}'")


def test_concurrent_deliveries_are_idempotent(sessionmaker_test, patients):
    """Two concurrent deliveries converge to ONE released response; both get 200."""
    cid = _seed(
        sessionmaker_test, status="approved",
        patient_id=patients["patient_a"],
        bits={"doctor_action": "approved",
              "final_response": "Approved doctor response for delivery."},
    )
    principal = {"role": "doctor", "patient_id": None}
    results = _run_concurrently(sessionmaker_test, {
        "deliverer1": (_deliver_fn(cid), principal),
        "deliverer2": (_deliver_fn(cid), {**principal, "user_id": 2}),
    })
    for name, (kind, value) in results.items():
        assert kind == "ok", f"delivery '{name}' failed unexpectedly: {value}"
        assert value.thread_status == "delivered"
    one, two = results["deliverer1"][1], results["deliverer2"][1]
    # Idempotency: identical released content and a single delivered_at.
    assert one.final_response == two.final_response
    assert one.delivered_at == two.delivered_at
    with sessionmaker_test() as check:
        row = check.query(Consultation).filter(Consultation.id == cid).first()
        assert row.thread_status == "delivered"
        assert row.delivered_at is not None


def test_delivery_of_rejected_consultation_blocked(sessionmaker_test, patients):
    """Rejected consultations must remain undeliverable (409, unchanged state)."""
    cid = _seed(
        sessionmaker_test, status="rejected",
        patient_id=patients["patient_a"],
        bits={"doctor_action": "rejected", "reject_reason": "other", "delivered_at": None},
    )
    with sessionmaker_test() as db:
        with pytest.raises(HTTPException) as exc:
            _invoke(deliver_consultation, consultation_id=cid, db=db,
                    _principal=_principal("doctor", None))
        assert exc.value.status_code == 409
        assert "rejected" in exc.value.detail
        db.rollback()
    with sessionmaker_test() as check:
        row = check.query(Consultation).filter(Consultation.id == cid).first()
        assert row.thread_status == "rejected"
        assert row.delivered_at is None
        assert row.final_response is None


def test_delivery_of_awaiting_doctor_blocked(sessionmaker_test, patients):
    """Unapproved consultations must remain undeliverable (409, unchanged state)."""
    cid = _seed(sessionmaker_test, status="awaiting_doctor",
                patient_id=patients["patient_b"], bits={})
    with sessionmaker_test() as db:
        with pytest.raises(HTTPException) as exc:
            _invoke(deliver_consultation, consultation_id=cid, db=db,
                    _principal=_principal("doctor", None))
        assert exc.value.status_code == 409
        assert "awaiting_doctor" in exc.value.detail
        db.rollback()
    with sessionmaker_test() as check:
        row = check.query(Consultation).filter(Consultation.id == cid).first()
        assert row.thread_status == "awaiting_doctor"
        assert row.delivered_at is None


def test_patient_access_gating(sessionmaker_test, patients):
    """Patients see final responses only after portal release, and only their rows."""
    pid = patients["patient_a"]
    patient_principal = _principal("patient", pid, user_id=7)
    cid_waiting = _seed(sessionmaker_test, status="awaiting_doctor", patient_id=pid, bits={})
    cid_approved = _seed(
        sessionmaker_test, status="approved", patient_id=pid,
        bits={"doctor_action": "approved",
              "final_response": "Approved but not released text"},
    )
    cid_delivered = _seed(
        sessionmaker_test, status="delivered", patient_id=pid,
        bits={"doctor_action": "approved",
              "final_response": "Released portal text",
              "delivered_at": dt.datetime.utcnow()},
    )
    with sessionmaker_test() as db:
        view = _invoke(get_patient_consultation, patient_id=pid,
                       consultation_id=cid_waiting, db=db, principal=patient_principal)
        assert view.thread_status == "pending_review"
        assert view.final_response is None

        # approved-but-not-released: response must NOT be exposed to the patient.
        view = _invoke(get_patient_consultation, patient_id=pid,
                       consultation_id=cid_approved, db=db, principal=patient_principal)
        assert view.thread_status == "pending_review"
        assert view.final_response is None
        assert "Approved but not released text" not in (view.message or "")

        view = _invoke(get_patient_consultation, patient_id=pid,
                       consultation_id=cid_delivered, db=db, principal=patient_principal)
        assert view.thread_status == "delivered"
        assert view.final_response == "Released portal text"
        assert view.delivered_at is not None


class _FailingCommitSession(Session):
    """Session subclass that simulates a database failure at commit time."""

    def commit(self):
        raise RuntimeError("injected commit failure for rollback verification")


def test_rollback_on_mid_transaction_failure(sessionmaker_test, patients, engine):
    """Failure after mutation but before commit must leave no partial state."""
    pid = patients["patient_a"]
    cid = _seed(sessionmaker_test, status="awaiting_doctor", patient_id=pid, bits={})
    failing_factory = sessionmaker(
        bind=engine, class_=_FailingCommitSession, autocommit=False, autoflush=False
    )
    db = failing_factory()
    try:
        with pytest.raises(RuntimeError):
            _invoke(
                submit_doctor_review,
                consultation_id=cid,
                req=DoctorReviewRequest(
                    doctor_action="approved",
                    final_response="Should never persist",
                    doctor_review_seconds=5,
                ),
                db=db,
                _principal=_principal("doctor", None),
            )
        db.rollback()
    finally:
        db.close()
    with sessionmaker_test() as check:
        row = check.query(Consultation).filter(Consultation.id == cid).first()
        assert row.thread_status == "awaiting_doctor"
        assert row.doctor_action is None
        assert row.final_response is None
        assert row.doctor_reviewed_at is None


def test_invalid_and_repeated_transitions(sessionmaker_test, patients):
    """All out-of-order transitions are 409/422; re-release is idempotent; 404 on unknown."""
    pid_a = patients["patient_a"]
    cid_approved = _seed(
        sessionmaker_test, status="approved", patient_id=pid_a,
        bits={"doctor_action": "approved", "final_response": "Approved text"},
    )
    cid_rejected = _seed(
        sessionmaker_test, status="rejected", patient_id=pid_a,
        bits={"doctor_action": "rejected", "reject_reason": "other"},
    )
    cid_delivered = _seed(
        sessionmaker_test, status="delivered", patient_id=pid_a,
        bits={"doctor_action": "approved", "final_response": "Released text",
              "delivered_at": dt.datetime.utcnow()},
    )
    doctor = _principal("doctor", None)
    # Review of any terminal state is refused with 409.
    for target in (cid_approved, cid_rejected, cid_delivered):
        with sessionmaker_test() as db:
            with pytest.raises(HTTPException) as exc:
                _invoke(submit_doctor_review, consultation_id=target,
                        req=DoctorReviewRequest(doctor_action="approved",
                                                final_response="Retry text"),
                        db=db, _principal=doctor)
            assert exc.value.status_code == 409
            db.rollback()
    # Invalid action string is 422 before any lock is taken.
    with sessionmaker_test() as db:
        with pytest.raises(HTTPException) as exc:
            _invoke(submit_doctor_review, consultation_id=cid_approved,
                    req=DoctorReviewRequest(doctor_action="teleport"),
                    db=db, _principal=doctor)
        assert exc.value.status_code == 422
        db.rollback()
    # A repeated review of a fresh consultation succeeds once, then 409.
    cid_fresh = _seed(sessionmaker_test, status="awaiting_doctor",
                      patient_id=pid_a, bits={})
    with sessionmaker_test() as db:
        first = _invoke(submit_doctor_review, consultation_id=cid_fresh,
                        req=DoctorReviewRequest(doctor_action="approved",
                                                final_response="First approval"),
                        db=db, _principal=doctor)
        assert first.thread_status == "approved"
        with pytest.raises(HTTPException) as exc:
            _invoke(submit_doctor_review, consultation_id=cid_fresh,
                    req=DoctorReviewRequest(doctor_action="approved",
                                            final_response="Second approval"),
                    db=db, _principal=doctor)
        assert exc.value.status_code == 409
        db.rollback()
    # Retrying release of a delivered consultation stays idempotent (200).
    with sessionmaker_test() as db:
        again = _invoke(deliver_consultation, consultation_id=cid_delivered,
                        db=db, _principal=doctor)
        assert again.thread_status == "delivered"
        assert again.final_response == "Released text"
        assert again.delivered_at is not None
    # Unknown consultation IDs are 404 for both review and delivery.
    unknown = f"ctest-missing-{uuid.uuid4().hex[:6]}"
    with sessionmaker_test() as db:
        with pytest.raises(HTTPException) as exc:
            _invoke(deliver_consultation, consultation_id=unknown, db=db, _principal=doctor)
        assert exc.value.status_code == 404
        with pytest.raises(HTTPException) as exc:
            _invoke(submit_doctor_review, consultation_id=unknown,
                    req=DoctorReviewRequest(doctor_action="approved", final_response="x"),
                    db=db, _principal=doctor)
        assert exc.value.status_code == 404
        db.rollback()


def test_cross_patient_and_consultation_isolation(sessionmaker_test, patients):
    """Concurrent transitions on different consultations are independent; patient
    access never crosses ownership boundaries."""
    pid_a = patients["patient_a"]
    pid_b = patients["patient_b"]
    cid_a = _seed(
        sessionmaker_test, status="approved", patient_id=pid_a,
        bits={"doctor_action": "approved", "final_response": "A approved text"},
    )
    cid_b = _seed(sessionmaker_test, status="awaiting_doctor", patient_id=pid_b, bits={})
    results = _run_concurrently(sessionmaker_test, {
        "deliver_a": (_deliver_fn(cid_a), {"role": "doctor", "patient_id": None}),
        "approve_b": (_review_fn(cid_b, "approved", "B approved text"),
                      {"role": "doctor", "patient_id": None, "user_id": 3}),
    })
    assert all(kind == "ok" for kind, _ in results.values()), results
    assert results["deliver_a"][1].thread_status == "delivered"
    assert results["approve_b"][1].thread_status in ("approved", "edited")
    with sessionmaker_test() as check:
        a = check.query(Consultation).filter(Consultation.id == cid_a).first()
        b = check.query(Consultation).filter(Consultation.id == cid_b).first()
        assert a.thread_status == "delivered"
        assert b.thread_status in ("approved", "edited")
        assert a.delivered_at is not None and b.delivered_at is None
    # Patient B asking for patient A's consultation while claiming B's patient
    # scope: own scope, foreign consultation → indistinguishable 404.
    with sessionmaker_test() as db:
        with pytest.raises(HTTPException) as exc:
            _invoke(get_patient_consultation, patient_id=pid_b, consultation_id=cid_a,
                    db=db, principal=_principal("patient", pid_b, user_id=8))
        assert exc.value.status_code == 404
        db.rollback()
    # Spoofed path: patient B requests consultation data under patient A's record → 403.
    with sessionmaker_test() as db:
        with pytest.raises(HTTPException) as exc:
            _invoke(get_patient_consultation, patient_id=pid_a, consultation_id=cid_a,
                    db=db, principal=_principal("patient", pid_b, user_id=8))
        assert exc.value.status_code == 403
        db.rollback()
    # Patient A can never see B's consultation even after its full lifecycle.
    with sessionmaker_test() as db:
        got = _invoke(deliver_consultation, consultation_id=cid_b, db=db,
                      _principal=_principal("doctor", None))
        assert got.thread_status == "delivered"
        db.commit()
        with pytest.raises(HTTPException) as exc:
            _invoke(get_patient_consultation, patient_id=pid_a, consultation_id=cid_b,
                    db=db, principal=_principal("patient", pid_a, user_id=7))
        assert exc.value.status_code == 404
        db.rollback()


def test_principal_loading_from_real_database(sessionmaker_test, patients, monkeypatch):
    """Server-side principal is loaded from the users table, not from client claims."""
    monkeypatch.setattr(settings, "auth_secret_key",
                        "test-only-secret-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "auth_token_ttl_minutes", 60)
    monkeypatch.setattr(settings, "auth_token_issuer", "carepilot-conc-test")
    pid = patients["patient_b"]
    salt = "ctest-salt"
    digest = hashlib.pbkdf2_hmac("sha256", "pw".encode(), salt.encode(), 100_000).hex()
    password_hash = f"pbkdf2:sha256:100000${salt}${digest}"
    with sessionmaker_test() as db:
        user = User(
            username=f"ctest-user-{uuid.uuid4().hex[:8]}",
            email=f"ctest-{uuid.uuid4().hex[:8]}@example.invalid",
            full_name="Ctest Patient",
            role="patient",
            patient_id=pid,
            is_active=True,
            password_hash=password_hash,
        )
        db.add(user)
        db.commit()
        user_id = user.id
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=create_access_token(user_id)
    )
    with sessionmaker_test() as db:
        principal = get_current_principal(credentials, db)
        assert principal.role == "patient"
        assert principal.patient_id == pid
        assert authorize_patient(principal, pid) is None  # authorized for own record only
        # A token for a nonexistent user is rejected with 401.
        ghost = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=create_access_token(999_999)
        )
        with pytest.raises(HTTPException) as exc:
            get_current_principal(ghost, db)
        assert exc.value.status_code == 401
