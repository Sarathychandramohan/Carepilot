"""
Clinic Scheduling & Patient/Clinician Notification Webhooks (Priority 1.4).

Sends HMAC-SHA256 signed JSON webhooks when CarePilot appointment states change
(recommended, patient_confirmed, patient_declined, patient_suggested_date,
clinician_revised, cancelled). Never fabricates external booking confirmations:
records `external_booking_status` honestly based on HTTP delivery outcomes.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from backend.app.core.settings import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WebhookDispatchResult:
    external_booking_id: str | None
    external_booking_status: str   # confirmed | pending_sync | cancelled | delivery_failed | not_configured
    last_event: str
    last_status: str               # delivered | failed | not_configured
    attempted_at: datetime.datetime


def sign_webhook_payload(secret: str, timestamp: str, body: bytes) -> str:
    signed = f"{timestamp}.".encode("utf-8") + body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def _post_signed_webhook(url: str, event_type: str, payload: dict[str, Any], delivery_id: str) -> tuple[bool, dict[str, Any]]:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-CarePilot-Event": event_type,
        "X-CarePilot-Delivery-Id": delivery_id,
        "X-CarePilot-Timestamp": ts,
    }
    secret = (getattr(settings, "webhook_signing_secret", "") or "").strip()
    if secret:
        headers["X-CarePilot-Signature"] = sign_webhook_payload(secret, ts, body)

    timeout = float(getattr(settings, "webhook_timeout_seconds", 5.0) or 5.0)
    resp = httpx.post(url, content=body, headers=headers, timeout=timeout)
    resp.raise_for_status()
    try:
        data = resp.json() if resp.content else {}
    except Exception:
        data = {}
    return True, data if isinstance(data, dict) else {}


def dispatch_appointment_webhooks(
    *,
    event_type: str,
    appointment_id: str,
    patient_id: str,
    doctor_user_id: int,
    consultation_id: str,
    status: str,
    proposed_start_at: datetime.datetime | None,
    patient_suggested_start_at: datetime.datetime | None = None,
    follow_up_window: str | None = None,
    current_external_booking_id: str | None = None,
) -> WebhookDispatchResult:
    """
    Deliver scheduling calendar & notification webhooks for a committed appointment event.
    """
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    sched_url = (getattr(settings, "scheduling_webhook_url", "") or "").strip()
    notify_url = (getattr(settings, "notification_webhook_url", "") or "").strip()

    if not sched_url and not notify_url:
        return WebhookDispatchResult(
            external_booking_id=current_external_booking_id,
            external_booking_status="not_configured",
            last_event=event_type,
            last_status="not_configured",
            attempted_at=now,
        )

    delivery_id = str(uuid.uuid4())
    payload = {
        "delivery_id": delivery_id,
        "event": event_type,
        "occurred_at": now.replace(tzinfo=datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "appointment": {
            "id": appointment_id,
            "patient_id": patient_id,
            "doctor_user_id": doctor_user_id,
            "consultation_id": consultation_id,
            "status": status,
            "proposed_start_at": proposed_start_at.isoformat() if proposed_start_at else None,
            "patient_suggested_start_at": patient_suggested_start_at.isoformat() if patient_suggested_start_at else None,
            "follow_up_window": follow_up_window,
            "external_booking_id": current_external_booking_id,
        },
    }

    ext_id = current_external_booking_id
    ext_status = "pending_sync"
    any_failed = False

    if sched_url:
        try:
            _, resp_data = _post_signed_webhook(sched_url, event_type, payload, delivery_id)
            ext_id = str(resp_data.get("bookingId") or resp_data.get("external_booking_id") or ext_id or "") or None
            returned_status = str(resp_data.get("status") or "").strip().lower()
            if returned_status:
                ext_status = returned_status[:40]
            elif status == "patient_confirmed":
                ext_status = "confirmed"
            elif status == "cancelled":
                ext_status = "cancelled"
            else:
                ext_status = "pending_sync"
        except Exception as exc:
            any_failed = True
            ext_status = "delivery_failed"
            logger.warning("Scheduling webhook failed for appointment %s (%s): %s", appointment_id, event_type, exc)

    if notify_url:
        try:
            _post_signed_webhook(notify_url, f"notify.{event_type}", payload, str(uuid.uuid4()))
        except Exception as exc:
            any_failed = True
            if not sched_url:
                ext_status = "delivery_failed"
            logger.warning("Notification webhook failed for appointment %s (%s): %s", appointment_id, event_type, exc)

    return WebhookDispatchResult(
        external_booking_id=ext_id,
        external_booking_status=ext_status,
        last_event=event_type,
        last_status="failed" if any_failed else "delivered",
        attempted_at=now,
    )
