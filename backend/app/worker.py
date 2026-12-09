"""
Dedicated CarePilot AI Background Worker (`python -m backend.app.worker`).

Consumes clinical RAG + NLI jobs (`B2 -> B5`) from Redis (`BRPOP`) outside
the FastAPI HTTP request lifecycle and publishes queue updates to Redis Pub/Sub.
"""
from __future__ import annotations

import json
import logging
import signal
import sys
import time

from backend.app.core.job_queue import process_pipeline_job
from backend.app.core.phi_logging import configure_phi_safe_logging
from backend.app.core.secrets import apply_runtime_secrets, validate_production_security
from backend.app.core.settings import settings
from backend.app.core.telemetry import get_tracer, refresh_worker_queue_depth

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
configure_phi_safe_logging()
logger = logging.getLogger("carepilot.worker")

_RUNNING = True


def _handle_signal(signum, _frame) -> None:
    global _RUNNING
    logger.info("Received signal %s; shutting down worker cleanly after current job...", signum)
    _RUNNING = False


def run_worker() -> int:
    apply_runtime_secrets(settings)
    validate_production_security(settings)
    configure_phi_safe_logging()
    get_tracer()

    redis_url = (settings.redis_url or "").strip()
    if not redis_url:
        logger.error("REDIS_URL is not configured; worker cannot connect.")
        return 2

    import redis  # type: ignore[import-not-found]

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    client = redis.Redis.from_url(redis_url, decode_responses=True)
    client.ping()
    logger.info(
        "CarePilot AI worker started (queue=%s, events=%s)",
        settings.redis_queue_key,
        settings.redis_events_channel,
    )

    while _RUNNING:
        try:
            item = client.brpop(settings.redis_queue_key, timeout=5)
            if item is None:
                continue
            _key, raw = item
            payload = json.loads(raw)
            cid = payload.get("consultation_id")
            logger.info("Processing pipeline job for consultation %s (type=%s)", cid, payload.get("job_type"))
            status = process_pipeline_job(payload)
            refresh_worker_queue_depth()
            logger.info("Finished pipeline job for consultation %s -> %s", cid, status)
        except KeyboardInterrupt:
            break
        except Exception:
            logger.exception("Worker loop error; retrying in 2s")
            time.sleep(2)

    logger.info("CarePilot AI worker stopped cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(run_worker())
