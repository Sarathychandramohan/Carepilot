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

from backend.app.db.session import get_db, get_ehr_db
from backend.app.core.auth import (
    Principal,
    get_current_principal,
    require_clinician,
    require_patient,
)
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Appointment, Condition, Consultation, Patient
from backend.app.integrations.scheduling_webhooks import dispatch_appointment_webhooks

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
    ai_suggested_start_at: Optional[datetime.datetime] = Field(
        None,
        description="Optional AI-generated initial suggestion recorded for audit.",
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
    """Patient response to a recommendation ('confirm', 'decline', or 'suggest')."""

    response: str = Field(..., description="'confirm' | 'decline' | 'suggest'")
    suggested_start_at: Optional[datetime.datetime] = Field(
        None,
        description="Alternative date/time proposed by the patient when response='suggest'.",
    )
    response_note: Optional[str] = Field(
        None, description="Optional patient response note."
    )


class PatientSuggestDateRequest(BaseModel):
    """Patient counter-proposal for an alternative follow-up date/time."""

    suggested_start_at: datetime.datetime = Field(
        ...,
        description="Alternative date/time proposed by the patient (UTC or tz-aware).",
    )
    response_note: Optional[str] = Field(
        None, max_length=2000, description="Optional availability note from the patient."
    )


class ClinicianReviseRequest(BaseModel):
    """Clinician revision of a pending recommendation (accept patient date or set new time)."""

    accept_patient_suggestion: bool = Field(
        False,
        description="If true, accept the patient's suggested_start_at and confirm the appointment.",
    )
    proposed_start_at: Optional[datetime.datetime] = Field(
        None,
        description="Updated proposed date/time edited by the clinician.",
    )
    follow_up_window: Optional[str] = Field(None, max_length=100)
    recommendation_note: Optional[str] = None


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


class AppointmentPortalOut(AppointmentOut):
    """Extended portal view including AI & patient-suggested timestamps and patient name."""

    ai_suggested_start_at: Optional[str] = None
    patient_suggested_start_at: Optional[str] = None
    patient_name: Optional[str] = None
    external_booking_id: Optional[str] = None
    external_booking_status: str = "not_configured"
    webhook_last_event: Optional[str] = None
    webhook_last_status: Optional[str] = None
    webhook_last_attempt_at: Optional[str] = None


class AppointmentSuggestionOut(BaseModel):
    consultation_id: str
    suggested_start_at: str
    follow_up_window: str
    urgency: str
    rationale: str
    generated_at: str


def _serialize_dt(value: Optional[datetime.datetime]) -> Optional[str]:
    """ISO-8601 serialization. Timezone-aware values keep their offset; the
    naive-UTC audit timestamps serialize without inventing a timezone."""
    return value.isoformat() if value is not None else None


def _serialize_utc(value: Optional[datetime.datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _normalize_aware_utc(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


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


def _appointment_portal_out(row: Appointment, patient_name: Optional[str] = None) -> AppointmentPortalOut:
    return AppointmentPortalOut(
        appointment_id=row.id,
        consultation_id=row.consultation_id,
        patient_id=row.patient_id,
        doctor_user_id=row.doctor_user_id,
        status=row.status,
        proposed_start_at=_serialize_utc(row.proposed_start_at),
        ai_suggested_start_at=_serialize_utc(getattr(row, "ai_suggested_start_at", None)),
        patient_suggested_start_at=_serialize_utc(getattr(row, "patient_suggested_start_at", None)),
        follow_up_window=row.follow_up_window,
        recommendation_note=row.recommendation_note,
        patient_response_note=row.patient_response_note,
        recommended_at=_serialize_utc(row.recommended_at) or "",
        patient_responded_at=_serialize_utc(row.patient_responded_at),
        created_at=_serialize_utc(row.created_at) or "",
        updated_at=_serialize_utc(row.updated_at) or "",
        patient_name=patient_name,
        external_booking_id=getattr(row, "external_booking_id", None),
        external_booking_status=getattr(row, "external_booking_status", None) or "not_configured",
        webhook_last_event=getattr(row, "webhook_last_event", None),
        webhook_last_status=getattr(row, "webhook_last_status", None),
        webhook_last_attempt_at=_serialize_utc(getattr(row, "webhook_last_attempt_at", None)),
    )


def _emit_appointment_webhook_if_configured(db: Session, row: Appointment, event_type: str) -> None:
    """Deliver outbound scheduling/notification webhooks after commit when URLs are configured."""
    sched_url = (getattr(settings, "scheduling_webhook_url", "") or "").strip()
    notify_url = (getattr(settings, "notification_webhook_url", "") or "").strip()
    if not sched_url and not notify_url:
        return
    res = dispatch_appointment_webhooks(
        event_type=event_type,
        appointment_id=row.id,
        patient_id=row.patient_id,
        doctor_user_id=row.doctor_user_id,
        consultation_id=row.consultation_id,
        status=row.status,
        proposed_start_at=row.proposed_start_at,
        patient_suggested_start_at=getattr(row, "patient_suggested_start_at", None),
        follow_up_window=row.follow_up_window,
        current_external_booking_id=getattr(row, "external_booking_id", None),
    )
    row.external_booking_id = res.external_booking_id
    row.external_booking_status = res.external_booking_status
    row.webhook_last_event = res.last_event
    row.webhook_last_status = res.last_status
    row.webhook_last_attempt_at = res.attempted_at
    db.commit()
    db.refresh(row)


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
    proposed_start_at = _normalize_aware_utc(req.proposed_start_at)
    ai_suggested_start_at = _normalize_aware_utc(req.ai_suggested_start_at)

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
        ai_suggested_start_at=ai_suggested_start_at,
        follow_up_window=window,
        recommendation_note=req.recommendation_note,
        status="recommended",
        recommended_at=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(row)
    _emit_appointment_webhook_if_configured(db, row, "appointment.recommended")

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
# Portal extended views + AI slot suggestion + bidirectional rescheduling
# ---------------------------------------------------------------------------

def _advance_business_days(start_date: datetime.date, business_days: int) -> datetime.date:
    current = start_date
    added = 0
    while added < business_days:
        current += datetime.timedelta(days=1)
        if current.weekday() < 5:  # Mon-Fri
            added += 1
    while current.weekday() >= 5:
        current += datetime.timedelta(days=1)
    return current


@router.get(
    "/api/consult/{consultation_id}/appointment-suggestion",
    response_model=AppointmentSuggestionOut,
)
def suggest_appointment_slot(
    consultation_id: str,
    db: Session = Depends(get_db),
    ehr_db: Session = Depends(get_ehr_db),
    principal: Principal = Depends(require_clinician),
) -> AppointmentSuggestionOut:
    """
    Compute the AI's next available follow-up slot synced with current UTC/local
    time, clinician's existing active appointments, consultation urgency, and
    patient's active EHR condition load.
    """
    consultation = db.query(Consultation).filter(Consultation.id == consultation_id).first()
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")

    urgency = (consultation.urgency_final or "routine").strip().lower()
    if consultation.is_red_flag_override or urgency == URGENT_URGENCY:
        raise HTTPException(
            status_code=409,
            detail="Urgent/red-flag consultations should not enter routine scheduling",
        )

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    # Use local system timezone to pick friendly daytime clinic hours (10:00-16:30), then convert to UTC
    local_tz = datetime.datetime.now().astimezone().tzinfo or datetime.timezone.utc
    now_local = now_utc.astimezone(local_tz)

    if urgency == "priority":
        lead_business_days = 2
        default_window = "within 2-3 business days"
    else:
        lead_business_days = 5
        default_window = "within 1 week"

    target_date = _advance_business_days(now_local.date(), lead_business_days)

    # Fetch clinician's active non-cancelled appointments to avoid slot collisions
    active_appts = (
        db.query(Appointment)
        .filter(
            Appointment.doctor_user_id == principal.user_id,
            Appointment.status.in_(("recommended", "patient_confirmed")),
            Appointment.proposed_start_at.isnot(None),
        )
        .all()
    )
    busy_times = [
        _normalize_aware_utc(a.proposed_start_at)
        for a in active_appts
        if a.proposed_start_at is not None
    ]

    candidate_utc: Optional[datetime.datetime] = None
    for day_offset in range(0, 21):
        d = target_date + datetime.timedelta(days=day_offset)
        if d.weekday() >= 5:
            continue
        for hour, minute in ((10, 0), (10, 30), (11, 0), (11, 30), (14, 0), (14, 30), (15, 0), (16, 0)):
            local_slot = datetime.datetime(d.year, d.month, d.day, hour, minute, tzinfo=local_tz)
            slot_utc = local_slot.astimezone(datetime.timezone.utc)
            if slot_utc <= now_utc + datetime.timedelta(minutes=30):
                continue
            conflict = any(abs((slot_utc - bt).total_seconds()) < 45 * 60 for bt in busy_times if bt)
            if not conflict:
                candidate_utc = slot_utc
                break
        if candidate_utc is not None:
            break

    if candidate_utc is None:
        candidate_utc = (now_utc + datetime.timedelta(days=lead_business_days)).replace(
            second=0, microsecond=0
        )

    active_cond_count = (
        ehr_db.query(Condition)
        .filter(Condition.patient_id == consultation.patient_id, Condition.stop_date.is_(None))
        .count()
    )
    ai_timeframe = None
    if isinstance(consultation.ai_draft_json, dict):
        ai_timeframe = consultation.ai_draft_json.get("follow_up_timeframe")

    rationale = (
        f"Next conflict-free weekday slot based on {urgency} priority "
        f"({active_cond_count} active EHR condition(s) tracked)"
    )
    if ai_timeframe:
        rationale += f"; AI draft noted follow-up window: {ai_timeframe}"

    return AppointmentSuggestionOut(
        consultation_id=consultation.id,
        suggested_start_at=_serialize_utc(candidate_utc) or "",
        follow_up_window=str(ai_timeframe or default_window)[:100],
        urgency=urgency,
        rationale=rationale,
        generated_at=_serialize_utc(now_utc) or "",
    )


@router.get("/api/appointments/portal", response_model=list[AppointmentPortalOut])
def list_appointments_portal(
    db: Session = Depends(get_db),
    ehr_db: Session = Depends(get_ehr_db),
    principal: Principal = Depends(get_current_principal),
) -> list[AppointmentPortalOut]:
    """Extended principal-scoped appointment listing including AI & patient-suggested dates."""
    query = db.query(Appointment)
    if principal.is_clinician:
        query = query.filter(Appointment.doctor_user_id == principal.user_id)
    elif principal.role == "patient":
        query = query.filter(Appointment.patient_id == principal.patient_id)
    else:
        raise HTTPException(status_code=403, detail="Caller role is not authorized")

    rows = query.order_by(Appointment.updated_at.desc()).all()
    patient_names: dict[str, str] = {}
    if principal.is_clinician and rows:
        pids = list({r.patient_id for r in rows})
        for pid, fn, ln in (
            ehr_db.query(Patient.id, Patient.first_name, Patient.last_name)
            .filter(Patient.id.in_(pids))
            .all()
        ):
            patient_names[pid] = f"{fn or ''} {ln or ''}".strip()

    return [_appointment_portal_out(row, patient_names.get(row.patient_id)) for row in rows]


@router.post(
    "/api/appointments/{appointment_id}/suggest-date",
    response_model=AppointmentPortalOut,
)
def suggest_patient_appointment_date(
    appointment_id: str,
    req: PatientSuggestDateRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_patient),
) -> AppointmentPortalOut:
    """Allow the owning patient to propose an alternative future date/time while keeping status 'recommended'."""
    suggested_utc = _normalize_aware_utc(req.suggested_start_at)
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    if suggested_utc is None or suggested_utc < now_utc - datetime.timedelta(minutes=5):
        raise HTTPException(
            status_code=422,
            detail="Suggested appointment date/time must be in the future",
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
    if appointment.status != "recommended":
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Alternative dates can only be suggested while pending (current: '{appointment.status}')",
        )

    appointment.patient_suggested_start_at = suggested_utc
    if req.response_note is not None:
        appointment.patient_response_note = req.response_note
    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(appointment)
    _emit_appointment_webhook_if_configured(db, appointment, "appointment.patient_suggested_date")
    return _appointment_portal_out(appointment)


@router.post(
    "/api/appointments/{appointment_id}/revise",
    response_model=AppointmentPortalOut,
)
def revise_appointment_recommendation(
    appointment_id: str,
    req: ClinicianReviseRequest,
    db: Session = Depends(get_db),
    ehr_db: Session = Depends(get_ehr_db),
    principal: Principal = Depends(require_clinician),
) -> AppointmentPortalOut:
    """
    Clinician accepts the patient's suggested date/time OR updates the proposed time
    to match their schedule. Accepting the patient's suggested time confirms it;
    proposing a different time clears patient_suggested_start_at for patient confirmation.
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
            detail="Only the recommending clinician may revise this appointment",
        )
    if appointment.status not in ("recommended", "patient_confirmed"):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Cannot revise appointment from state '{appointment.status}'",
        )

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    if req.accept_patient_suggestion:
        if not getattr(appointment, "patient_suggested_start_at", None):
            db.rollback()
            raise HTTPException(
                status_code=422,
                detail="Patient has not suggested an alternative date to accept",
            )
        appointment.proposed_start_at = appointment.patient_suggested_start_at
        appointment.patient_suggested_start_at = None
        appointment.status = "patient_confirmed"
        appointment.patient_responded_at = now_utc.replace(tzinfo=None)
    else:
        new_dt = _normalize_aware_utc(req.proposed_start_at)
        if new_dt is None:
            db.rollback()
            raise HTTPException(status_code=422, detail="proposed_start_at is required when editing time")
        if new_dt < now_utc - datetime.timedelta(minutes=5):
            db.rollback()
            raise HTTPException(status_code=422, detail="Proposed appointment date/time must be in the future")
        appointment.proposed_start_at = new_dt
        appointment.patient_suggested_start_at = None
        appointment.status = "recommended"
        appointment.patient_responded_at = None

    if req.follow_up_window is not None:
        appointment.follow_up_window = req.follow_up_window.strip() or None
    if req.recommendation_note is not None:
        appointment.recommendation_note = req.recommendation_note

    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(appointment)
    revise_event = "appointment.patient_confirmed" if req.accept_patient_suggestion else "appointment.clinician_revised"
    _emit_appointment_webhook_if_configured(db, appointment, revise_event)

    patient_row = ehr_db.query(Patient.first_name, Patient.last_name).filter(Patient.id == appointment.patient_id).first()
    p_name = f"{patient_row[0] or ''} {patient_row[1] or ''}".strip() if patient_row else None
    return _appointment_portal_out(appointment, p_name)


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
    appointment.patient_responded_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    appointment.patient_response_note = req.response_note
    try:
        db.commit()
    except IntegrityError as exc:
        raise _rollback_integrity(db, exc)
    db.refresh(appointment)
    _emit_appointment_webhook_if_configured(db, appointment, f"appointment.{canonical}")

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
    _emit_appointment_webhook_if_configured(db, appointment, "appointment.cancelled")

    return _appointment_out(appointment)
