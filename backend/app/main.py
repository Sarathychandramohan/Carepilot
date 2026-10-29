from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional

from sqlalchemy.orm import Session
from backend.app.db.session import SessionLocal
from backend.app.db.models_v3 import LabResult, Consultation, Patient
from backend.app.core.settings import settings
from backend.app.core.auth import (
    Principal,
    authorize_patient,
    get_current_principal,
    require_clinician,
    require_patient,
)
from backend.app.api.patient import EMERGENCY_PORTAL_GUIDANCE

from backend.app.api.consult import router as consult_router
from backend.app.api.queue import router as queue_router
from backend.app.api.patient import router as patient_router, patients_router
from backend.app.api.auth import router as auth_router
from backend.app.api.appointments import router as appointments_router

# FastAPI application for CarePilot AI Pipeline and Clinical Services
app = FastAPI(
    title="CarePilot AI Backend Pipeline",
    description="REST API for Human-in-the-loop clinical RAG pipeline, multi-turn threading, report trends & appointment scheduling",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    """Dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Pillar B Routers
app.include_router(consult_router)
app.include_router(queue_router)
app.include_router(patient_router)
app.include_router(patients_router)
app.include_router(auth_router)
app.include_router(appointments_router)

# -----------------------------------------------------------------------------
# MODULE 1 — CONVERSATION & MULTI-TURN THREADING ENDPOINTS
# -----------------------------------------------------------------------------

@app.get("/api/conversations/{conversation_id}")
def get_conversation_thread(
    conversation_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
):
    """
    Module 1: Retrieve conversation thread.
    If conversation_id corresponds to a Consultation, return actual consultation thread messages.
    """
    conversation_query = db.query(Consultation).filter(Consultation.id == conversation_id)
    if not principal.is_clinician:
        conversation_query = conversation_query.filter(Consultation.patient_id == principal.patient_id)
    consultation = conversation_query.first()
    if consultation:
        authorize_patient(principal, consultation.patient_id)
        messages = [
            {
                "id": f"m-query-{consultation.id[:8]}",
                "role": "patient",
                "content": consultation.query_text,
                "timestamp": str(consultation.query_received_at or consultation.created_at),
            }
        ]
        if consultation.final_response and (principal.is_clinician or consultation.thread_status == "delivered"):
            messages.append({
                "id": f"m-doc-{consultation.id[:8]}",
                "role": "doctor",
                "content": consultation.final_response,
                "timestamp": str(consultation.doctor_reviewed_at or consultation.updated_at),
            })
        # Red-flag threads must always surface emergency guidance, including in
        # the chat thread view, regardless of any downstream response state.
        emergency_guidance = (
            EMERGENCY_PORTAL_GUIDANCE if getattr(consultation, "is_red_flag_override", False) else None
        )
        return {
            "id": consultation.id,
            "patientId": consultation.patient_id,
            "threadStatus": consultation.thread_status,
            "messages": messages,
            "emergencyGuidance": emergency_guidance,
        }

    raise HTTPException(status_code=404, detail="Conversation not found")

@app.post("/api/conversations/reply")
def post_thread_reply(
    conversation_id: str = Query(...),
    query_text: str = Query(...),
    _principal: Principal = Depends(require_patient),
):
    """
    Module 1: Append patient follow-up reply to an existing conversation thread.
    Updates thread_status = 'patient_replied' / 'awaiting_doctor' and re-routes to doctor queue.
    """
    raise HTTPException(
        status_code=501,
        detail="Persistent follow-up replies are not yet available; no reply was saved",
    )


# -----------------------------------------------------------------------------
# MODULE 2 — APPOINTMENT REQUEST & RESCHEDULE ENDPOINTS
# -----------------------------------------------------------------------------

@app.get("/api/appointments/requests")
def list_appointment_requests(
    status: Optional[str] = None,
    _principal: Principal = Depends(require_clinician),
):
    """
    Module 2: Doctor Queue for pending appointment requests and reschedule requests.
    """
    raise HTTPException(status_code=503, detail="Appointment persistence is not configured")

@app.post("/api/appointments/requests")
def create_appointment_request(
    patient_id: str,
    request_type: str,
    requested_date: str,
    requested_time: str,
    reason: str,
    original_appointment_id: Optional[str] = None,
    principal: Principal = Depends(require_patient),
):
    """
    Module 2: Patient submits new appointment or reschedule request (routes to doctor for approval — HITL).
    """
    authorize_patient(principal, patient_id)
    raise HTTPException(status_code=503, detail="Appointment persistence is not configured")

@app.put("/api/appointments/requests/{request_id}/respond")
def respond_appointment_request(
    request_id: str,
    action: str,
    doctor_response: Optional[str] = None,
    proposed_date: Optional[str] = None,
    proposed_time: Optional[str] = None,
    _principal: Principal = Depends(require_clinician),
):
    """
    Module 2: Doctor approves, denies, or proposes an alternative time for an appointment request.
    Actions: 'approve' | 'deny' | 'propose_alternative'
    """
    raise HTTPException(status_code=503, detail="Appointment persistence is not configured")


# -----------------------------------------------------------------------------
# MODULE 3 — REPORT ANALYSIS & TREND ENDPOINTS (REAL SQL EXECUTION)
# -----------------------------------------------------------------------------

@app.get("/api/reports/trends/{patient_id}")
def get_lab_report_trends(
    patient_id: str,
    test_name: str = Query("Creatinine"),
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
):
    """
    Module 3: Dynamic SQL endpoint that groups real lab_results by test_name and date.
    Calculates empirical trend direction (rising, falling, stable) over longitudinal readings.
    """
    authorize_patient(principal, patient_id)

    # Query real lab results for this patient and test
    all_labs = (
        db.query(LabResult)
        .filter(
            LabResult.patient_id == patient_id,
            LabResult.description.ilike(f"%{test_name}%"),
        )
        .order_by(LabResult.observed_at.asc())
        .all()
    )

    valid_labs = [l for l in all_labs if l.numeric_value is not None]

    if not valid_labs:
        return {
            "patientId": patient_id,
            "testName": test_name,
            "unit": None,
            "referenceMin": None,
            "referenceMax": None,
            "latestValue": None,
            "latestDate": None,
            "previousValue": None,
            "trendDirection": None,
            "readingsCount": 0,
            "isOutOfRange": None,
            "dataStatus": "no_records_available",
            "readings": []
        }

    # Slice the latest 10 readings for clean chart visualization
    recent = valid_labs[-10:] if len(valid_labs) > 10 else valid_labs
    readings = [
        {
            "id": l.id,
            "date": str(l.observed_at.date()) if l.observed_at else None,
            "value": round(l.numeric_value, 2),
            "unit": l.units or None,
            "isOutOfRange": bool(l.is_abnormal) if l.is_abnormal is not None else None,
        }
        for l in recent
    ]

    latest = recent[-1]
    prev = recent[-2] if len(recent) > 1 else None

    trend = "stable"
    if prev:
        diff = latest.numeric_value - prev.numeric_value
        if diff > 0.05:
            trend = "rising"
        elif diff < -0.05:
            trend = "falling"

    return {
        "patientId": patient_id,
        "testName": test_name,
        "unit": latest.units or None,
        "referenceMin": latest.ref_min,
        "referenceMax": latest.ref_max,
        "latestValue": round(latest.numeric_value, 2),
        "latestDate": str(latest.observed_at.date()) if latest.observed_at else None,
        "previousValue": round(prev.numeric_value, 2) if prev else None,
        "trendDirection": trend,
        "readingsCount": len(readings),
        "isOutOfRange": bool(latest.is_abnormal) if latest.is_abnormal is not None else None,
        "dataStatus": "available",
        "readings": readings
    }


# -----------------------------------------------------------------------------
# MODULE 4 — PRIORITY ALERT & NOTIFICATION ENDPOINTS (REAL SQL EXECUTION)
# -----------------------------------------------------------------------------

@app.get("/api/notifications/doctor/alerts")
def get_doctor_priority_alerts(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
):
    """
    Module 4: Real priority alert data querying high-urgency or red-flag consultations awaiting review.
    """
    rows = (
        db.query(Consultation, Patient.first_name, Patient.last_name)
        .outerjoin(Patient, Consultation.patient_id == Patient.id)
        .filter(
            Consultation.thread_status == "awaiting_doctor",
            Consultation.is_eval == False,
            (Consultation.urgency_final == "urgent") | (Consultation.is_high_priority == True) | (Consultation.is_red_flag_override == True)
        )
        .order_by(Consultation.created_at.desc())
        .limit(10)
        .all()
    )

    alerts = []
    for c, first_name, last_name in rows:
        p_name = f"{first_name} {last_name}".strip() if first_name else None
        reason = "Emergency Red-Flag Override" if c.is_red_flag_override else "Urgent Acuity Triage"
        if c.redflag_category:
            reason += f" ({c.redflag_category.replace('_', ' ').title()})"

        alerts.append({
            "id": f"alert-{c.id[:8]}",
            "consultationId": c.id,
            "patientId": c.patient_id,
            "patientName": p_name,
            "urgency": c.urgency_final or "urgent",
            "isHighPriorityAlert": bool(c.is_high_priority),
            "isRedFlagOverride": bool(c.is_red_flag_override),
            "alertReason": reason,
            "createdAt": str(c.created_at),
        })

    return alerts

@app.get("/api/notifications/patient/{patient_id}")
def get_patient_notifications(
    patient_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
):
    """
    Module 4: In-app notification list querying real approved/delivered consultation responses.
    """
    authorize_patient(principal, patient_id)
    delivered = (
        db.query(Consultation)
        .filter(
            Consultation.patient_id == patient_id,
            Consultation.thread_status == "delivered",
        )
        .order_by(Consultation.updated_at.desc())
        .limit(5)
        .all()
    )

    notifs = []
    for c in delivered:
        notifs.append({
            "id": f"notif-{c.id[:8]}",
            "userId": patient_id,
            "category": "consultation",
            "title": "Clinician Response Released",
            "body": f"A clinician response to your consultation regarding '{c.query_text[:40]}...' is available.",
            "read": None,
            "readStatus": "unavailable",
            "relatedId": c.id,
            "createdAt": str(c.delivered_at or c.doctor_reviewed_at or c.updated_at),
        })

    return notifs
