import datetime
import hmac
import json
import os
import time
import urllib.request
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Depends, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session
from backend.app.db.session import get_db, get_ehr_db
from backend.app.db.models_v3 import LabResult, Consultation, ConsultationReply, Patient, User


def _iso_utc(dt: object) -> Optional[str]:
    if dt is None:
        return None
    if isinstance(dt, datetime.datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    return str(dt)
from backend.app.core.settings import settings
from backend.app.core.job_queue import enqueue_pipeline_job, publish_queue_event
from backend.app.core.phi_logging import configure_phi_safe_logging
from backend.app.core.secrets import (
    apply_runtime_secrets,
    validate_production_security,
    validate_redis_fail_closed,
)
from backend.app.core.telemetry import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    get_tracer,
    render_prometheus_metrics,
)
from backend.app.core.llm import DEFAULT_OLLAMA_URL
from backend.app.pipeline.redflag import evaluate_red_flags
from backend.app.pipeline.orchestrator import run_followup_pipeline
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
from backend.app.api.analytics import router as analytics_router
from backend.app.api.realtime import router as realtime_router
from backend.app.api.documents import router as documents_router
from backend.app.api.kb import router as kb_router
from backend.app.api.ehr_fhir import router as ehr_fhir_router

configure_phi_safe_logging()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    apply_runtime_secrets(settings)
    validate_redis_fail_closed({
        "APP_ENV": os.environ.get("APP_ENV") or getattr(settings, "app_env", "development"),
        "REDIS_URL": os.environ.get("REDIS_URL") or getattr(settings, "redis_url", ""),
        "WEB_CONCURRENCY": os.environ.get("WEB_CONCURRENCY", ""),
    })
    validate_production_security(settings)
    configure_phi_safe_logging()
    get_tracer()
    yield


# FastAPI application for CarePilot AI Pipeline and Clinical Services
app = FastAPI(
    title="CarePilot AI Backend Pipeline",
    description="REST API for Human-in-the-loop clinical RAG pipeline, multi-turn threading, report trends & appointment scheduling",
    version="2.0.0",
    lifespan=_lifespan,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = max(0.0, time.perf_counter() - started)
    if settings.metrics_enabled and request.url.path != "/metrics":
        route = request.scope.get("route")
        path_tpl = getattr(route, "path", None) or request.url.path
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            path_template=path_tpl,
            status_code=str(response.status_code),
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            path_template=path_tpl,
        ).observe(elapsed)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'",
        )
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").lower()
    if settings.enforce_https_headers and (
        settings.is_production or request.url.scheme == "https" or forwarded_proto == "https"
    ):
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains; preload",
        )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

# Pillar B Routers
app.include_router(consult_router)
app.include_router(queue_router)
app.include_router(patient_router)
app.include_router(patients_router)
app.include_router(auth_router)
app.include_router(appointments_router)
app.include_router(analytics_router)
app.include_router(realtime_router)
app.include_router(documents_router)
app.include_router(kb_router)
app.include_router(ehr_fhir_router)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics(request: Request, db: Session = Depends(get_db)) -> Response:
    """Expose Prometheus telemetry (latency, NLI rates, red flags, worker queue depth)."""
    if not settings.metrics_enabled:
        raise HTTPException(status_code=404, detail="Metrics endpoint disabled")
    metrics_token = (getattr(settings, "metrics_auth_token", "") or "").strip()
    if metrics_token:
        auth_header = (request.headers.get("authorization") or "").strip()
        supplied = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
        if not supplied or not hmac.compare_digest(supplied, metrics_token):
            raise HTTPException(status_code=401, detail="Metrics bearer token required")
    payload, content_type = render_prometheus_metrics(db)
    return Response(content=payload, media_type=content_type)


@app.get("/health")
def health_check(
    db: Session = Depends(get_db),
    ehr_db: Session = Depends(get_ehr_db),
) -> dict:
    """Service health check verifying DB connectivity and runtime subsystem flags."""
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    ehr_db_ok = False
    try:
        ehr_db.execute(text("SELECT 1"))
        ehr_db_ok = True
    except Exception:
        ehr_db_ok = False

    llm_reachable = False
    llm_model = None
    ollama_url = (settings.ollama_base_url or DEFAULT_OLLAMA_URL).rstrip("/")
    try:
        with urllib.request.urlopen(f"{ollama_url}/api/tags", timeout=1) as resp:
            tags = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name") for m in tags.get("models", []) if m.get("name")]
            llm_model = models[0] if models else None
            llm_reachable = True
    except Exception:
        llm_reachable = False

    project_root = Path(__file__).resolve().parents[2]
    bm25_path = Path(settings.bm25_index_path)
    if not bm25_path.is_absolute():
        bm25_path = project_root / bm25_path
    chroma_dir = Path(settings.chroma_persist_dir) if getattr(settings, "chroma_persist_dir", "") else (project_root / "rag_knowledge" / "chroma_db")
    if not chroma_dir.is_absolute():
        chroma_dir = project_root / chroma_dir
    kb_index_ready = bm25_path.exists() and chroma_dir.is_dir()
    classifiers_ready = (
        (project_root / "backend" / "models" / "intent_classifier.pkl").exists()
        and (project_root / "backend" / "models" / "urgency_classifier.pkl").exists()
    )

    return {
        "status": "ok" if (db_ok and ehr_db_ok) else "degraded",
        "database_connected": db_ok and ehr_db_ok,
        "consultations_db_connected": db_ok,
        "ehr_db_connected": ehr_db_ok,
        "kb_retrieval_enabled": settings.kb_retrieval_enabled,
        "kb_index_ready": kb_index_ready,
        "classifiers_ready": classifiers_ready,
        "llm_reachable": llm_reachable,
        "llm_model": llm_model,
        "server_time": _iso_utc(datetime.datetime.now(datetime.timezone.utc)),
        "version": "2.0.0",
    }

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
                "timestamp": _iso_utc(consultation.query_received_at or consultation.created_at),
            }
        ]
        followups = []
        if consultation.final_response and (principal.is_clinician or consultation.thread_status == "delivered"):
            followups.append({
                "id": f"m-doc-{consultation.id[:8]}",
                "role": "doctor",
                "content": consultation.final_response,
                "timestamp": _iso_utc(consultation.doctor_reviewed_at or consultation.updated_at),
            })
        replies = (
            db.query(ConsultationReply)
            .filter(ConsultationReply.consultation_id == consultation.id)
            .order_by(ConsultationReply.created_at.asc())
            .all()
        )
        for rep in replies:
            followups.append({
                "id": rep.id,
                "role": rep.sender_role,
                "content": rep.content,
                "timestamp": _iso_utc(rep.created_at),
            })
        followups.sort(key=lambda m: m["timestamp"])
        messages.extend(followups)
        # Red-flag threads must always surface emergency guidance, including in
        # the chat thread view, regardless of any downstream response state.
        emergency_guidance = (
            EMERGENCY_PORTAL_GUIDANCE if getattr(consultation, "is_red_flag_override", False) else None
        )
        return {
            "id": consultation.id,
            "patientId": consultation.patient_id,
            "threadStatus": consultation.thread_status,
            "turnCount": len(messages),
            "messages": messages,
            "emergencyGuidance": emergency_guidance,
        }

    raise HTTPException(status_code=404, detail="Conversation not found")

@app.post("/api/conversations/reply")
def post_thread_reply(
    conversation_id: str = Query(...),
    query_text: str = Query(...),
    db: Session = Depends(get_db),
    ehr_db: Session = Depends(get_ehr_db),
    principal: Principal = Depends(require_patient),
):
    """
    Module 1: Append patient follow-up reply to an existing conversation thread.
    Persists to consultation_replies, upgrades urgency if a red flag is detected,
    and re-routes the consultation to the doctor queue.
    """
    cleaned = query_text.strip()
    if len(cleaned) < 2:
        raise HTTPException(status_code=422, detail="Reply text must be at least 2 characters")

    consultation = (
        db.query(Consultation)
        .filter(Consultation.id == conversation_id)
        .with_for_update()
        .first()
    )
    if not consultation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    authorize_patient(principal, consultation.patient_id)

    redflag = evaluate_red_flags(cleaned)
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    # Preserve the previous clinician response in consultation_replies
    # before reopening the consultation for the new follow-up turn.
    if consultation.final_response and consultation.thread_status in ("approved", "delivered"):
        prior_ts = consultation.doctor_reviewed_at or consultation.delivered_at or consultation.updated_at or now
        if prior_ts >= now:
            prior_ts = now - datetime.timedelta(microseconds=1)
        clinician_row = (
            db.query(User.id)
            .filter(User.role.in_(["doctor", "clinician", "physician"]), User.is_active.is_(True))
            .order_by(User.id.asc())
            .first()
        )
        db.add(
            ConsultationReply(
                id=str(uuid.uuid4()),
                consultation_id=consultation.id,
                patient_id=consultation.patient_id,
                sender_user_id=clinician_row[0] if clinician_row else principal.user_id,
                sender_role="doctor",
                content=consultation.final_response,
                created_at=prior_ts,
            )
        )
        consultation.final_response = None
        consultation.approved_content_hash = None
        consultation.delivered_at = None
        consultation.doctor_reviewed_at = None

    reply = ConsultationReply(
        id=str(uuid.uuid4()),
        consultation_id=consultation.id,
        patient_id=consultation.patient_id,
        sender_user_id=principal.user_id,
        sender_role="patient",
        content=cleaned,
        created_at=now,
    )
    db.add(reply)
    db.flush()

    consultation.thread_status = "awaiting_doctor"
    consultation.doctor_action = None
    consultation.reject_reason = None
    consultation.approval_version = int(getattr(consultation, "approval_version", 1) or 1) + 1
    consultation.updated_at = now

    if redflag.get("has_firm_hit"):
        consultation.is_red_flag_override = True
        consultation.is_high_priority = True
        consultation.urgency_final = "urgent"
        consultation.redflag_hit_type = redflag.get("hit_type", "firm")
        consultation.redflag_category = redflag.get("primary_category")
        consultation.ai_draft_json = None
        consultation.validation_status = "manual_required"
        consultation.skip_reason = "emergency"
        db.commit()
        db.refresh(consultation)
        publish_queue_event({
            "type": "consultation_updated",
            "consultation_id": consultation.id,
            "thread_status": consultation.thread_status,
            "is_high_priority": True,
            "is_red_flag_override": True,
        })
    else:
        prior_rows = (
            db.query(ConsultationReply)
            .filter(ConsultationReply.consultation_id == consultation.id)
            .order_by(ConsultationReply.created_at.asc())
            .all()
        )
        history = [{"role": "patient", "content": consultation.query_text}] + [
            {"role": r.sender_role, "content": r.content} for r in prior_rows[:-1]
        ]
        exec_mode = (getattr(settings, "pipeline_execution_mode", "inline") or "inline").strip().lower()
        if exec_mode == "async":
            consultation.thread_status = "processing"
            consultation.validation_status = "pending"
            consultation.ai_draft_json = None
            db.commit()
            db.refresh(consultation)
            enqueue_pipeline_job({
                "job_type": "followup",
                "consultation_id": consultation.id,
                "followup_text": cleaned,
                "history": history,
            })
            publish_queue_event({
                "type": "consultation_queued",
                "consultation_id": consultation.id,
                "thread_status": consultation.thread_status,
            })
        else:
            try:
                consultation = run_followup_pipeline(consultation, cleaned, history, db, ehr_db=ehr_db)
            except Exception:
                consultation.ai_draft_json = None
                consultation.validation_status = "manual_required"
                consultation.skip_reason = "followup_pipeline_failed"
                db.commit()
                db.refresh(consultation)
            publish_queue_event({
                "type": "consultation_updated",
                "consultation_id": consultation.id,
                "thread_status": consultation.thread_status,
                "has_draft": consultation.ai_draft_json is not None,
            })

    reply_count = (
        db.query(ConsultationReply)
        .filter(ConsultationReply.consultation_id == consultation.id)
        .count()
    )
    base_turns = 1 + (1 if consultation.final_response else 0)
    return {
        "id": consultation.id,
        "threadStatus": consultation.thread_status,
        "turnCount": base_turns + reply_count,
        "status": "reply_saved",
        "hasDraft": consultation.ai_draft_json is not None,
        "validationStatus": consultation.validation_status,
        "isRedFlagOverride": bool(consultation.is_red_flag_override),
        "emergencyGuidance": EMERGENCY_PORTAL_GUIDANCE if consultation.is_red_flag_override else None,
        "message": "Follow-up reply submitted for clinician review.",
    }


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
    ehr_db: Session = Depends(get_ehr_db),
    principal: Principal = Depends(get_current_principal),
):
    """
    Module 3: Dynamic SQL endpoint that groups real lab_results by test_name and date.
    Calculates empirical trend direction (rising, falling, stable) over longitudinal readings.
    """
    authorize_patient(principal, patient_id)

    # Query real lab results for this patient and test
    all_labs = (
        ehr_db.query(LabResult)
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
    ehr_db: Session = Depends(get_ehr_db),
    _principal: Principal = Depends(require_clinician),
):
    """
    Module 4: Real priority alert data querying high-urgency or red-flag consultations awaiting review.
    """
    rows = (
        db.query(Consultation)
        .filter(
            Consultation.thread_status == "awaiting_doctor",
            Consultation.is_eval == False,
            (Consultation.urgency_final == "urgent") | (Consultation.is_high_priority == True) | (Consultation.is_red_flag_override == True)
        )
        .order_by(Consultation.created_at.desc())
        .limit(10)
        .all()
    )

    patient_ids = list({c.patient_id for c in rows if c.patient_id})
    patient_names: dict[str, str] = {}
    if patient_ids:
        for pid, first_name, last_name in (
            ehr_db.query(Patient.id, Patient.first_name, Patient.last_name)
            .filter(Patient.id.in_(patient_ids))
            .all()
        ):
            patient_names[pid] = f"{first_name or ''} {last_name or ''}".strip()

    alerts = []
    for c in rows:
        p_name = patient_names.get(c.patient_id) or None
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
            "createdAt": _iso_utc(c.created_at),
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
            "createdAt": _iso_utc(c.delivered_at or c.doctor_reviewed_at or c.updated_at),
        })

    return notifs
