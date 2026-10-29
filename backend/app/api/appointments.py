"""
D:\\CarePilotAI\\backend\\app\\api\\appointments.py

POST /api/consult/{consultation_id}/appointment-recommendation
     Clinician-only creation of ONE follow-up recommendation per consultation
     (the row itself is the proposed appointment).
GET  /api/appointments
     Patients receive only their own rows; clinicians receive only the rows
     they themselves recommended. Roles are derived from the server-verified
     principal from PostgreSQL — never from caller-controlled claims.
POST /api/appointments/{appointment_id}/response
     Owning patient confirms or declines from 'recommended'; identical
     repeated responses are idempotent, conflicting ones are 409.
POST /api/appointments/{appointment_id}/cancel
     Only the recommending clinician (D3) may cancel, from 'recommended' or
     'patient_confirmed'; repeated cancel is idempotent.

Truthfulness: a patient_confirmed row records an intention inside CarePilot's
portal. It is NOT an externally scheduled or clinic-booked appointment — no
calendar/booking/notification backend exists in this system.

Transaction discipline (mirrors api/consult.py): the first statement is the
SELECT ... FOR UPDATE, every guard failure rolls back before raising, and each
endpoint mutates and commits at most once. IntegrityError (e.g. the
consultation_id UNIQUE race) is rolled back and mapped to HTTP 409 — never to
a fabricated success.
"""
from __future__ import annotations

from typing import Optional
import datetime
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.auth import (
    Principal,
    get_current_principal,
    require_clinician,
    require_patient,
)
from backend.app.db.models_v3 import Appointment, Consultation

router = APIRouter(tags=["Pillar B — Appointment recommendation"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Guard constants (approved D7 timing / red-flag boundary)
# ---------------------------------------------------------------------------

# Recommendations are allowed for clinician-reviewed consultations only.
ALLOWED_THREAD_STATUSES = frozenset({"approved", "delivered"})
ALLOWED_DOCTOR_ACTIONS = frozenset({"approved", "edited"})
URGENT_URGENCY = "urgent"   # consultations.py urgency_final vocabulary

_TERMINAL_BY_RESPONSE = {
    "confirm": "patient_confirmed",
    "confirmed": "patient_confirmed",
    "decline": "patient_declined",
    "declined": "patient_declined",
}


def get_db():
    """Dependency that yields a SQLAlchemy session."""
    from backend.app.db.session import SessionLocal  # type: ignore
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class AppointmentRecommendationRequest(BaseModel):
    """Clinician inputs. At least one of the two time fields is required."""

    proposed_start_at: Optional[datetime.datetime] = Field(
        None,
        description="Specific proposed date/time (absolute instant). "
        "Naive values are interpreted as UTC.",
    )
    follow_up_window: Optional[str] = Field(
        None,
        max_length=100,
        description="Clinician-entered bounded text such as 'within 2 weeks'; "
        "never displayed to patients as a date/time.",
    )
    recommendation_note: Optional[str] = Field(
        None,
        description="Clinician-entered reason shown to the patient.",
    )


class PatientResponseRequest(BaseModel):
    """Patient response to a recommendation ('confirm' or 'decline')."""

    response: str = Field(..., description="'confirm' | 'decline'")
    response_note: Optional[str] = Field(
        None, description="Optional patient response note."
    )


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    appointment_id: str
    consultation_id: str
    patient_id: str
    doctor_user_id: int
    status: str
    proposed_start_at: Optional[str] = None
    follow_up_window: Optional[str] = None
    recommendation_note: Optional[str] = None
    patient_response_note: Optional[str] = None
    recommended_at: str
    patient_responded_at: Optional[str] = None
    created_at: str
    updated_at: str


def _serialize_dt(value: Optional[datetime.datetime]) -> Optional[str]:
    """ISO-8601 serialization. Timezone-aware values keep their offset; the
    naive-UTC audit timestamps serialize without inventing a timezone."""
    return value.isoformat() if value is not None else None


def _appointment_out(row: Appointment) -> AppointmentOut:
    return AppointmentOut(
        appointment_id=row.id,
        consultation_id=row.consultation_id,
        patient_id=row.patient_id,
        doctor_user_id=row.doctor_user_id,
        status=row.status,
        proposed_start_at=_serialize_dt(row.proposed_start_at),
        follow_up_window=row.follow_up_window,
        recommendation_note=row.recommendation_note,
        patient_response_note=row.patient_response_note,
        recommended_at=_serialize_dt(row.recommended_at),
        patient_responded_at=_serialize_dt(row.patient_responded_at),
        created_at=_serialize_dt(row.created_at),
        updated_at=_serialize_dt(row.updated_at),
    )


def _rollback_integrity(db: Session, exc: IntegrityError) -> HTTPException:
    """Roll back the current transaction and translate the underlying
    constraint error into an honest HTTP 409."""
    db.rollback()  # always before raising after a mutation
    orig = getattr(exc, "orig", None)
    # psycopg3 exposes .sqlstate; psycopg2 exposed .pgcode — accept both.
    pgcode = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if pgcode == "23505":     # unique_violation (e.g. uq_appointments_consultation_id)
        return HTTPException(
            status_code=409,
            detail="An appointment recommendation already exists for this consultation",
        )
    if pgcode == "23503":     # foreign_key_violation
        return HTTPException(
            status_code=409,
            detail="The recommendation references a record that does not exist",
        )
    logger.warning("Unmapped IntegrityError (pgcode=%s) on appointments", pgcode)
    return HTTPException(
        status_code=409,
        detail="The recommendation could not be saved because it conflicts with database constraints",
    )


# ---------------------------------------------------------------------------
# POST /api/consult/{consultation_id}/appointment-recommendation
# ---------------------------------------------------------------------------

@router.post(
    "/api/consult/{consultation_id}/appointment-recommendation",
    response_model=AppointmentOut,
    status_code=201,
)
def create_appointment_recommendation(
    consultation_id: str,
    req: AppointmentRecommendationRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_clinician),
) -> AppointmentOut:
    """
    Create the single proposed appointment for an approved consultation.

    Guards (approved D7): thread_status in ('approved', 'delivered'),
    doctor_action in ('approved', 'edited'), and never red-flag/emergency
    consultations (is_red_flag_override, urgency_final='urgent') — emergency
    flow must not enter routine scheduling. Exactly one recommendation per
    consultation is enforced by the UNIQUE constraint; a concurrent duplicate
    create is rolled back and returned as HTTP 409.
    """
    window = (req.follow_up_window or "").strip() or None
    proposed_start_at = req.proposed_start_at
    if proposed_start_at is not None and proposed_start_at.tzinfo is None:
        # D1 storage contract: TIMESTAMPTZ stores an absolute instant. Naive
        # input is interpreted as UTC and made explicit rather than left to the
        # driver's session-timezone interpretation.
        proposed_start_at = proposed_start_at.replace(tzinfo=datetime.timezone.utc)

    if proposed_start_at is None and window is None:
        raise HTTPException(
            status_code=422,
            detail="proposed_start_at or a non-empty follow_up_window is required",
        )

    # FOR UPDATE first: serialise duplicate/review races on this consultation.
    consultation = (
        db.query(Consultation)
        .filter(Consultation.id == consultation_id)
        .with_for_update()
        .first()
    )
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")

    if consultation.is_red_flag_override:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Red-flag (emergency) consultations cannot enter routine scheduling",
        )
    if (consultation.urgency_final or "").strip().lower() == URGENT_URGENCY:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Urgent consultations cannot enter routine scheduling",
        )
    if consultation.thread_status not in ALLOWED_THREAD_STATUSES:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Consultation has not been clinician-approved; appointment "
                f"recommendation is not allowed from state '{consultation.thread_status}'"
            ),
        )
    if consultation.doctor_action not in ALLOWED_DOCTOR_ACTIONS:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Consultation review requires doctor_action 'approved' or 'edited'; "
                f"current action is '{consultation.doctor_action}'"
            ),
        )

    existing = (
        db.query(Appointment)
        .filter(Appointment.consultation_id == consultation_id)
        .first()
    )
    if existing:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An appointment recommendation already exists for this consultation",
        )

    row = Appointment(
        id=str(uuid.uuid4()),
        patient_id=consultation.patient_id,          # server-derived, never caller-supplied
        doctor_user_id=principal.user_id,            # server-verified clinician identity
        consultation_id=consultation.id,
        proposed_start_at=proposed_start_at,
        follow_up_window=window,
        recommendation_note=req.recommendation_note,
        status="recommended",
        recommended_at=datetime.datetime.utcnow(),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(row)

    return _appointment_out(row)


# ---------------------------------------------------------------------------
# GET /api/appointments — principal-scoped listing
# ---------------------------------------------------------------------------

@router.get("/api/appointments", response_model=list[AppointmentOut])
def list_appointments(
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> list[AppointmentOut]:
    """
    List appointments visible to the caller, derived server-side from the
    authenticated principal: patients receive only rows linked to their own
    patient record; clinicians receive only rows they themselves recommended.
    No cross-patient exposure is possible from either branch.
    """
    query = db.query(Appointment)
    if principal.is_clinician:
        query = query.filter(Appointment.doctor_user_id == principal.user_id)
    elif principal.role == "patient":
        query = query.filter(Appointment.patient_id == principal.patient_id)
    else:
        raise HTTPException(status_code=403, detail="Caller role is not authorized")

    rows = query.order_by(Appointment.updated_at.desc()).all()
    return [_appointment_out(row) for row in rows]


# ---------------------------------------------------------------------------
# POST /api/appointments/{appointment_id}/response — owning patient only
# ---------------------------------------------------------------------------

@router.post(
    "/api/appointments/{appointment_id}/response",
    response_model=AppointmentOut,
)
def respond_to_appointment(
    appointment_id: str,
    req: PatientResponseRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_patient),
) -> AppointmentOut:
    """
    Confirm or decline the recommendation as its owning patient.

    Transitions: 'recommended' -> patient_confirmed | patient_declined.
    An identical repeated response is idempotent (200, unchanged row);
    a conflicting response or any other state returns 409. Cancelled rows
    can no longer be answered.
    """
    canonical = _TERMINAL_BY_RESPONSE.get(req.response.strip().lower())
    if canonical is None:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid response '{req.response}'. Must be 'confirm' or 'decline'",
        )

    appointment = (
        db.query(Appointment)
        .filter(Appointment.id == appointment_id)
        .with_for_update()
        .first()
    )
    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")

    if appointment.patient_id != principal.patient_id:
        db.rollback()
        raise HTTPException(
            status_code=403,
            detail="Forbidden: appointment is not linked to your patient record",
        )

    if appointment.status == canonical:
        return _appointment_out(appointment)   # identical repeat → idempotent

    if appointment.status != "recommended":
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                f"Appointment response already recorded as "
                f"'{appointment.status}'; a conflicting response is not allowed"
            ),
        )

    appointment.status = canonical
    appointment.patient_responded_at = datetime.datetime.utcnow()
    appointment.patient_response_note = req.response_note
    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(appointment)

    return _appointment_out(appointment)


# ---------------------------------------------------------------------------
# POST /api/appointments/{appointment_id}/cancel — recommending clinician only
# ---------------------------------------------------------------------------

@router.post(
    "/api/appointments/{appointment_id}/cancel",
    response_model=AppointmentOut,
)
def cancel_appointment(
    appointment_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_clinician),
) -> AppointmentOut:
    """
    Cancel the recommendation. Only the clinician who created it may cancel
    (approved D3); any other clinician receives 403. Allowed from
    'recommended' or 'patient_confirmed'; a clinician-own repeat cancel is
    idempotent (200); cancelling a patient_declined row is 409.
    """
    appointment = (
        db.query(Appointment)
        .filter(Appointment.id == appointment_id)
        .with_for_update()
        .first()
    )
    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")

    if appointment.doctor_user_id != principal.user_id:
        db.rollback()
        raise HTTPException(
            status_code=403,
            detail="Only the clinician who created the recommendation may cancel it",
        )

    if appointment.status == "cancelled":
        return _appointment_out(appointment)   # identical repeat → idempotent

    if appointment.status not in ("recommended", "patient_confirmed"):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Appointment cannot be cancelled from state '{appointment.status}'",
        )

    appointment.status = "cancelled"
    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(appointment)

    return _appointment_out(appointment)
