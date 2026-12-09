"""
Background pipeline job queue & real-time WebSocket event broadcaster (Priority 0.2).

Supports:
  - Redis list queue (`RPUSH` / `BRPOP`) + Redis Pub/Sub (`carepilot:queue:events`)
    when `REDIS_URL` is configured (recommended for production).
  - Bounded `ThreadPoolExecutor` + in-process asyncio event broadcast fallback
    when `PIPELINE_EXECUTION_MODE=async` without external Redis.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from backend.app.core.settings import settings

logger = logging.getLogger(__name__)

_EXECUTOR: ThreadPoolExecutor | None = None
_EXECUTOR_LOCK = threading.Lock()

# In-process WebSocket subscriber registry: (asyncio.AbstractEventLoop, asyncio.Queue)
_WS_SUBSCRIBERS: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
_WS_SUBSCRIBERS_LOCK = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            workers = max(1, int(getattr(settings, "worker_max_threads", 2) or 2))
            _EXECUTOR = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="carepilot-worker")
        return _EXECUTOR


def register_ws_subscriber(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue) -> None:
    with _WS_SUBSCRIBERS_LOCK:
        _WS_SUBSCRIBERS.add((loop, queue))


def unregister_ws_subscriber(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue) -> None:
    with _WS_SUBSCRIBERS_LOCK:
        _WS_SUBSCRIBERS.discard((loop, queue))


def broadcast_local_event(event: dict[str, Any]) -> None:
    """Deliver a JSON event to all connected WebSocket listeners in this API process."""
    encoded = json.dumps(event, sort_keys=True)
    with _WS_SUBSCRIBERS_LOCK:
        subscribers = list(_WS_SUBSCRIBERS)
    for loop, queue in subscribers:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, encoded)
        except Exception:
            pass


def publish_queue_event(event: dict[str, Any]) -> None:
    """
    Publish a consultation/queue lifecycle event both locally (for instant
    single-process WebSocket push) and over Redis Pub/Sub when configured.
    """
    payload = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        **event,
    }
    broadcast_local_event(payload)

    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if not redis_url:
        return
    try:
        import redis  # type: ignore[import-not-found]
        client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
        client.publish(settings.redis_events_channel, json.dumps(payload, sort_keys=True))
    except Exception:
        logger.debug("Redis pub/sub publish skipped or failed", exc_info=True)


def process_pipeline_job(payload: dict[str, Any]) -> str | None:
    """
    Execute B2->B5 clinical RAG + NLI validation stages for a queued consultation.
    Runs safely inside either the dedicated Redis worker process or local executor.
    Always leaves Consultation in a valid terminal triage state ('awaiting_doctor')
    even on unexpected errors.
    """
    from backend.app.db.models_v3 import Consultation
    from backend.app.db.session import EhrSessionLocal, SessionLocal
    from backend.app.pipeline.orchestrator import _finalize_manual_required, _run_clinical_stages

    consultation_id = str(payload.get("consultation_id") or "").strip()
    if not consultation_id:
        logger.warning("Ignoring malformed pipeline job without consultation_id")
        return None

    job_type = str(payload.get("job_type") or "initial").strip().lower()
    db = SessionLocal()
    ehr_db = EhrSessionLocal()
    try:
        row = (
            db.query(Consultation)
            .filter(Consultation.id == consultation_id)
            .with_for_update()
            .first()
        )
        if not row:
            logger.warning("Pipeline job skipped: consultation %s not found", consultation_id)
            return None

        if row.is_red_flag_override:
            if row.thread_status == "processing":
                row.thread_status = "awaiting_doctor"
                db.commit()
            publish_queue_event({
                "type": "consultation_updated",
                "consultation_id": row.id,
                "thread_status": row.thread_status,
                "validation_status": row.validation_status,
                "is_high_priority": bool(row.is_high_priority),
                "is_red_flag_override": True,
            })
            return row.validation_status

        if job_type == "followup":
            qtext = str(payload.get("followup_text") or row.query_text)
            history = payload.get("history")
            if not isinstance(history, list):
                history = None
        else:
            qtext = row.query_text
            history = None

        updated = _run_clinical_stages(
            row,
            patient_id=row.patient_id,
            query_text=qtext,
            db=db,
            ehr_db=ehr_db,
            ablation_config=row.ablation_arm or "full",
            edit_memory=bool(getattr(row, "edit_memory_used", False)),
            conversation_history=history,
        )

        publish_queue_event({
            "type": "consultation_updated",
            "consultation_id": updated.id,
            "thread_status": updated.thread_status,
            "validation_status": updated.validation_status,
            "is_high_priority": bool(updated.is_high_priority),
            "is_red_flag_override": bool(updated.is_red_flag_override),
            "has_draft": updated.ai_draft_json is not None,
        })
        return updated.validation_status
    except Exception:
        logger.exception("Background pipeline job failed for consultation %s", consultation_id)
        try:
            db.rollback()
            row = db.query(Consultation).filter(Consultation.id == consultation_id).first()
            if row and row.thread_status == "processing":
                row.ai_draft_json = None
                _finalize_manual_required(row, "worker_execution_failed", db)
                publish_queue_event({
                    "type": "consultation_updated",
                    "consultation_id": row.id,
                    "thread_status": row.thread_status,
                    "validation_status": row.validation_status,
                    "has_draft": False,
                })
        except Exception:
            logger.exception("Failed fallback manual_required finalization for %s", consultation_id)
        return "manual_required"
    finally:
        db.close()
        ehr_db.close()


def enqueue_pipeline_job(payload: dict[str, Any]) -> str:
    """
    Dispatch a consultation pipeline job to Redis if REDIS_URL is set, otherwise
    to the bounded in-process ThreadPoolExecutor.
    Returns backend identifier ('redis' or 'local_thread').
    """
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if redis_url:
        import redis  # type: ignore[import-not-found]
        client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=3)
        client.rpush(settings.redis_queue_key, json.dumps(payload, sort_keys=True))
        return "redis"

    _get_executor().submit(process_pipeline_job, dict(payload))
    return "local_thread"
