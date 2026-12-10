"""
D:\\CarePilotAI\\backend\\app\\api\\realtime.py

Authenticated WebSocket endpoint for clinician queue updates.
Streams real-time worker/consultation events via in-process broadcast queue
and Redis Pub/Sub (when configured), with periodic heartbeat snapshots.
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import threading
import time

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import text

from backend.app.core.auth import Principal, require_clinician, resolve_principal_from_token
from backend.app.core.job_queue import register_ws_subscriber, unregister_ws_subscriber
from backend.app.core.settings import settings
from backend.app.db.session import SessionLocal

router = APIRouter(tags=["Realtime"])

_WS_TICKET_TTL_SECONDS = 30
_LOCAL_TICKET_LOCK = threading.Lock()
_LOCAL_WS_TICKETS: dict[str, tuple[int, float]] = {}
logger = logging.getLogger(__name__)


def _issue_ws_ticket(user_id: int) -> str:
    ticket = secrets.token_urlsafe(32)
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if redis_url:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=1)
            client.setex(f"carepilot:ws_ticket:{ticket}", _WS_TICKET_TTL_SECONDS, str(user_id))
            return ticket
        except Exception:
            pass
    logger.warning("WS ticket storage using in-memory per-process fallback (REDIS_URL unavailable/unset)")
    now = time.monotonic()
    with _LOCAL_TICKET_LOCK:
        # Prune expired tickets
        expired = [k for k, (_uid, exp) in _LOCAL_WS_TICKETS.items() if exp <= now]
        for k in expired:
            _LOCAL_WS_TICKETS.pop(k, None)
        _LOCAL_WS_TICKETS[ticket] = (user_id, now + _WS_TICKET_TTL_SECONDS)
    return ticket


def _consume_ws_ticket(ticket: str) -> bool:
    if not ticket:
        return False
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    uid: int | None = None
    if redis_url:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=1)
            raw = client.getdel(f"carepilot:ws_ticket:{ticket}")
            if raw is not None:
                uid = int(raw)
        except Exception:
            uid = None
    if uid is None:
        logger.warning("WS ticket consume checking in-memory per-process fallback (REDIS_URL unavailable/unset)")
        now = time.monotonic()
        with _LOCAL_TICKET_LOCK:
            entry = _LOCAL_WS_TICKETS.pop(ticket, None)
            if entry and entry[1] > now:
                uid = entry[0]
    if uid is None:
        return False

    db = SessionLocal()
    try:
        from backend.app.core.auth import CLINICIAN_ROLES
        from backend.app.db.models_v3 import User

        user = db.query(User).filter(User.id == uid, User.is_active.is_(True)).first()
        return bool(user and (user.role or "").strip().lower() in CLINICIAN_ROLES)
    finally:
        db.close()


@router.post("/ws/queue/ticket")
def create_queue_ws_ticket(
    principal: Principal = Depends(require_clinician),
) -> dict:
    """Issue a short-lived single-use WebSocket ticket so JWTs never appear in URLs."""
    return {
        "ticket": _issue_ws_ticket(principal.user_id),
        "expires_in_seconds": _WS_TICKET_TTL_SECONDS,
    }


def _verify_clinician_token(token: str) -> bool:
    """Validate bearer token (OIDC or local dev) and confirm active clinician role against PostgreSQL."""
    if not token:
        return False
    db = SessionLocal()
    try:
        principal = resolve_principal_from_token(token, db)
        return principal.is_clinician
    except Exception:
        return False
    finally:
        db.close()


def _fetch_queue_snapshot() -> dict:
    db = SessionLocal()
    try:
        row = db.execute(
            text("""
                SELECT
                    COUNT(*)                                               AS total_pending,
                    SUM(CASE WHEN thread_status = 'processing' THEN 1 ELSE 0 END) AS processing_count,
                    SUM(CASE WHEN is_high_priority THEN 1 ELSE 0 END)     AS high_priority,
                    SUM(CASE WHEN is_red_flag_override THEN 1 ELSE 0 END) AS red_flag_overrides,
                    MAX(updated_at)                                        AS last_updated_at
                FROM consultations
                WHERE thread_status IN ('awaiting_doctor', 'processing') AND is_eval = FALSE
            """)
        ).fetchone()
        return {
            "type": "queue_snapshot",
            "total_pending": int(row.total_pending or 0) if row else 0,
            "processing_count": int(row.processing_count or 0) if row else 0,
            "high_priority": int(row.high_priority or 0) if row else 0,
            "red_flag_overrides": int(row.red_flag_overrides or 0) if row else 0,
            "last_updated_at": str(row.last_updated_at) if row and row.last_updated_at else None,
        }
    finally:
        db.close()


def _start_redis_listener(
    loop: asyncio.AbstractEventLoop,
    out_queue: asyncio.Queue,
    stop_event: threading.Event,
) -> threading.Thread | None:
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if not redis_url:
        return None

    def _run():
        try:
            import redis  # type: ignore[import-not-found]
            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(settings.redis_events_channel)
            while not stop_event.is_set():
                msg = pubsub.get_message(timeout=1.0)
                if msg and msg.get("type") == "message" and msg.get("data"):
                    try:
                        loop.call_soon_threadsafe(out_queue.put_nowait, str(msg["data"]))
                    except Exception:
                        break
            pubsub.close()
        except Exception:
            return

    thread = threading.Thread(target=_run, daemon=True, name="carepilot-ws-redis")
    thread.start()
    return thread


@router.websocket("/ws/queue")
async def queue_websocket(
    websocket: WebSocket,
    ticket: str = Query(default=""),
    token: str = Query(default=""),
):
    """Push queue snapshot & worker completion events to authenticated clinicians."""
    authorized = False
    if ticket:
        authorized = _consume_ws_ticket(ticket)
    else:
        auth_header = (websocket.headers.get("authorization") or "").strip()
        bearer_tok = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
        if bearer_tok:
            authorized = _verify_clinician_token(bearer_tok)
        elif token and not settings.is_production:
            # Query-string ?token=... accepted in local dev/tests only; production requires single-use ticket or header
            authorized = _verify_clinician_token(token)

    if not authorized:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    loop = asyncio.get_running_loop()
    event_queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    stop_event = threading.Event()
    register_ws_subscriber(loop, event_queue)
    _start_redis_listener(loop, event_queue, stop_event)

    last_snapshot_payload: str | None = None
    try:
        initial = json.dumps(_fetch_queue_snapshot(), sort_keys=True)
        await websocket.send_text(initial)
        last_snapshot_payload = initial

        while True:
            try:
                pushed = await asyncio.wait_for(event_queue.get(), timeout=5.0)
                await websocket.send_text(pushed)
                snapshot_encoded = json.dumps(_fetch_queue_snapshot(), sort_keys=True)
                if snapshot_encoded != last_snapshot_payload:
                    await websocket.send_text(snapshot_encoded)
                    last_snapshot_payload = snapshot_encoded
            except asyncio.TimeoutError:
                snapshot_encoded = json.dumps(_fetch_queue_snapshot(), sort_keys=True)
                if snapshot_encoded != last_snapshot_payload:
                    await websocket.send_text(snapshot_encoded)
                    last_snapshot_payload = snapshot_encoded
    except WebSocketDisconnect:
        return
    finally:
        stop_event.set()
        unregister_ws_subscriber(loop, event_queue)
