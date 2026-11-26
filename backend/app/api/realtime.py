"""
D:\\CarePilotAI\\backend\\app\\api\\realtime.py

Authenticated WebSocket endpoint for clinician queue updates.
"""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import text

from backend.app.core.auth import CLINICIAN_ROLES, decode_access_token
from backend.app.db.models_v3 import User
from backend.app.db.session import SessionLocal

router = APIRouter(tags=["Realtime"])


def _verify_clinician_token(token: str) -> bool:
    """Validate bearer token and confirm active clinician role against PostgreSQL."""
    if not token:
        return False
    try:
        user_id = decode_access_token(token)
    except Exception:
        return False
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
        if not user:
            return False
        return (user.role or "").strip().lower() in CLINICIAN_ROLES
    finally:
        db.close()


def _fetch_queue_snapshot() -> dict:
    db = SessionLocal()
    try:
        row = db.execute(
            text("""
                SELECT
                    COUNT(*)                                               AS total_pending,
                    SUM(CASE WHEN is_high_priority THEN 1 ELSE 0 END)     AS high_priority,
                    SUM(CASE WHEN is_red_flag_override THEN 1 ELSE 0 END) AS red_flag_overrides,
                    MAX(updated_at)                                        AS last_updated_at
                FROM consultations
                WHERE thread_status = 'awaiting_doctor' AND is_eval = FALSE
            """)
        ).fetchone()
        return {
            "type": "queue_snapshot",
            "total_pending": int(row.total_pending or 0) if row else 0,
            "high_priority": int(row.high_priority or 0) if row else 0,
            "red_flag_overrides": int(row.red_flag_overrides or 0) if row else 0,
            "last_updated_at": str(row.last_updated_at) if row and row.last_updated_at else None,
        }
    finally:
        db.close()


@router.websocket("/ws/queue")
async def queue_websocket(
    websocket: WebSocket,
    token: str = Query(default=""),
):
    """Push queue snapshot updates to authenticated clinicians."""
    if not _verify_clinician_token(token):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    last_payload: str | None = None
    try:
        while True:
            snapshot = _fetch_queue_snapshot()
            encoded = json.dumps(snapshot, sort_keys=True)
            if encoded != last_payload:
                await websocket.send_text(encoded)
                last_payload = encoded
            await asyncio.sleep(3)
    except WebSocketDisconnect:
        return
