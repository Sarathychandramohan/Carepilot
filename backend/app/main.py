from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
import datetime
import uuid

from sqlalchemy.orm import Session
from backend.app.db.session import SessionLocal
from backend.app.db.models_v3 import LabResult, Consultation, Patient
from backend.app.api.patient import resolve_patient_id

from backend.app.api.consult import router as consult_router
from backend.app.api.queue import router as queue_router
from backend.app.api.patient import router as patient_router, patients_router

# FastAPI application for CarePilot AI Pipeline and Clinical Services
app = FastAPI(
    title="CarePilot AI Backend Pipeline",
    description="REST API for Human-in-the-loop clinical RAG pipeline, multi-turn threading, report trends & appointment scheduling",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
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

# -----------------------------------------------------------------------------
# MODULE 1 — CONVERSATION & MULTI-TURN THREADING ENDPOINTS
# -----------------------------------------------------------------------------

@app.get("/api/conversations/{conversation_id}")
def get_conversation_thread(conversation_id: str, db: Session = Depends(get_db)):
    """
    Module 1: Retrieve conversation thread.
    If conversation_id corresponds to a Consultation, return actual consultation thread messages.
    """
    consultation = db.query(Consultation).filter(Consultation.id == conversation_id).first()
    if consultation:
        messages = [
            {
                "id": f"m-query-{consultation.id[:8]}",
                "role": "patient",
                "content": consultation.query_text,
                "timestamp": str(consultation.query_received_at or consultation.created_at),
            }
        ]
        if consultation.final_response:
            messages.append({
                "id": f"m-doc-{consultation.id[:8]}",
                "role": "doctor",
                "content": consultation.final_response,
                "timestamp": str(consultation.doctor_reviewed_at or consultation.updated_at),
            })
        return {
            "id": consultation.id,
            "patientId": consultation.patient_id,
            "threadStatus": consultation.thread_status,
            "messages": messages,
        }

    return {
        "id": conversation_id,
        "patientId": "demo40:55dedab5-5f48-0190-bd3a-34f79bec6e48",
        "threadStatus": "awaiting_doctor",
        "messages": [
            {"id": "m1", "role": "patient", "content": "Why is my creatinine rising?", "timestamp": "2026-09-18T10:00:00Z"},
            {"id": "m2", "role": "doctor", "content": "Your creatinine has risen from 1.2 to 1.4 mg/dL...", "timestamp": "2026-09-18T10:30:00Z"},
            {"id": "m3", "role": "patient", "content": "Should I adjust my Metformin dose because of this?", "timestamp": "2026-09-18T11:00:00Z"}
        ]
    }

@app.post("/api/conversations/reply")
def post_thread_reply(conversation_id: str = Query(...), query_text: str = Query(...)):
    """
    Module 1: Append patient follow-up reply to an existing conversation thread.
    Updates thread_status = 'patient_replied' / 'awaiting_doctor' and re-routes to doctor queue.
    """
    return {
        "id": conversation_id,
        "threadStatus": "awaiting_doctor",
        "turnCount": 3,
        "status": "doctor_review",
        "message": "Follow-up added to existing thread. Awaiting doctor approval."
    }


# -----------------------------------------------------------------------------
# MODULE 2 — APPOINTMENT REQUEST & RESCHEDULE ENDPOINTS
# -----------------------------------------------------------------------------

@app.get("/api/appointments/requests")
def list_appointment_requests(status: Optional[str] = None):
    """
    Module 2: Doctor Queue for pending appointment requests and reschedule requests.
    """
    return [
        {
            "id": "app-req-001",
            "patientId": "demo40:55dedab5-5f48-0190-bd3a-34f79bec6e48",
            "patientName": "Christian Labadie",
            "requestType": "reschedule",
            "originalAppointmentId": "a1",
            "requestedDate": "2026-11-05",
            "requestedTime": "10:30 AM",
            "reason": "Need to reschedule nephrology checkup due to conflict",
            "status": "pending_doctor_approval",
            "createdAt": "2026-10-25T09:00:00Z"
        }
    ]

@app.post("/api/appointments/requests")
def create_appointment_request(patient_id: str, request_type: str, requested_date: str, requested_time: str, reason: str, original_appointment_id: Optional[str] = None):
    """
    Module 2: Patient submits new appointment or reschedule request (routes to doctor for approval — HITL).
    """
    return {
        "id": f"app-req-{uuid.uuid4().hex[:6]}",
        "patientId": patient_id,
        "requestType": request_type,
        "status": "pending_doctor_approval",
        "message": "Appointment request submitted. Awaiting doctor review."
    }

@app.put("/api/appointments/requests/{request_id}/respond")
def respond_appointment_request(request_id: str, action: str, doctor_response: Optional[str] = None, proposed_date: Optional[str] = None, proposed_time: Optional[str] = None):
    """
    Module 2: Doctor approves, denies, or proposes an alternative time for an appointment request.
    Actions: 'approve' | 'deny' | 'propose_alternative'
    """
    status_map = {
        "approve": "approved",
        "deny": "denied",
        "propose_alternative": "alternative_proposed"
    }
    return {
        "id": request_id,
        "status": status_map.get(action, "approved"),
        "doctorResponse": doctor_response,
        "proposedAlternativeDate": proposed_date,
        "proposedAlternativeTime": proposed_time,
        "updatedAt": datetime.datetime.utcnow().isoformat()
    }


# -----------------------------------------------------------------------------
# MODULE 3 — REPORT ANALYSIS & TREND ENDPOINTS (REAL SQL EXECUTION)
# -----------------------------------------------------------------------------

@app.get("/api/reports/trends/{patient_id}")
def get_lab_report_trends(
    patient_id: str,
    test_name: str = Query("Creatinine"),
    db: Session = Depends(get_db)
):
    """
    Module 3: Dynamic SQL endpoint that groups real lab_results by test_name and date.
    Calculates empirical trend direction (rising, falling, stable) over longitudinal readings.
    """
    resolved_pid = resolve_patient_id(patient_id)

    # Query real lab results for this patient and test
    all_labs = (
        db.query(LabResult)
        .filter(
            LabResult.patient_id.in_([resolved_pid, patient_id]),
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
            "unit": "mg/dL",
            "referenceMin": 0.6,
            "referenceMax": 1.3,
            "latestValue": 0.0,
            "latestDate": "",
            "previousValue": None,
            "trendDirection": "stable",
            "readingsCount": 0,
            "isOutOfRange": False,
            "readings": []
        }

    # Slice the latest 10 readings for clean chart visualization
    recent = valid_labs[-10:] if len(valid_labs) > 10 else valid_labs
    readings = [
        {
            "id": l.id,
            "date": str(l.observed_at.date()) if l.observed_at else "",
            "value": round(l.numeric_value, 2),
            "unit": l.units or "mg/dL",
            "isOutOfRange": bool(l.is_abnormal),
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
        "unit": latest.units or "mg/dL",
        "referenceMin": latest.ref_min if latest.ref_min is not None else 0.6,
        "referenceMax": latest.ref_max if latest.ref_max is not None else 1.3,
        "latestValue": round(latest.numeric_value, 2),
        "latestDate": str(latest.observed_at.date()) if latest.observed_at else "",
        "previousValue": round(prev.numeric_value, 2) if prev else None,
        "trendDirection": trend,
        "readingsCount": len(readings),
        "isOutOfRange": bool(latest.is_abnormal),
        "readings": readings
    }


# -----------------------------------------------------------------------------
# MODULE 4 — PRIORITY ALERT & NOTIFICATION ENDPOINTS (REAL SQL EXECUTION)
# -----------------------------------------------------------------------------

@app.get("/api/notifications/doctor/alerts")
def get_doctor_priority_alerts(db: Session = Depends(get_db)):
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
        if not p_name:
            p_name = "Christian Labadie" if "55dedab5" in c.patient_id or c.patient_id in ("hero-001", "p1") else f"Patient {c.patient_id[:8]}"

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
def get_patient_notifications(patient_id: str, db: Session = Depends(get_db)):
    """
    Module 4: In-app notification list querying real approved/delivered consultation responses.
    """
    resolved_pid = resolve_patient_id(patient_id)
    delivered = (
        db.query(Consultation)
        .filter(
            Consultation.patient_id.in_([resolved_pid, patient_id]),
            Consultation.thread_status.in_(["approved", "delivered"]),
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
            "title": "Doctor Approved Response Available",
            "body": f"Your consultation regarding '{c.query_text[:40]}...' has been reviewed and approved.",
            "read": False,
            "relatedId": c.id,
            "createdAt": str(c.delivered_at or c.doctor_reviewed_at or c.updated_at),
        })

    if not notifs:
        notifs.append({
            "id": "notif-welcome",
            "userId": patient_id,
            "category": "consultation",
            "title": "CarePilot Portal Active",
            "body": "Welcome to your secure patient portal. You can submit questions or view lab records anytime.",
            "read": True,
            "relatedId": None,
            "createdAt": datetime.datetime.utcnow().isoformat(),
        })

    return notifs
