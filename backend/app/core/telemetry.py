"""
OpenTelemetry Tracing & Prometheus Metrics for CarePilot AI (Priority 2).

Tracks:
  - HTTP request rate & latency (`carepilot_http_requests_total`, `carepilot_http_request_duration_seconds`)
  - LLM generation latency (`carepilot_llm_latency_seconds`)
  - NLI validation status rates (`carepilot_nli_validation_total`: passed/warning/outlier/manual_required)
  - Red-flag trigger counts (`carepilot_redflag_hits_total`)
  - Pipeline run totals & failure reasons (`carepilot_pipeline_runs_total`, `carepilot_pipeline_failures_total`)
  - Live worker queue depth (`carepilot_worker_queue_depth`)

Never places raw patient names, emails, or query text in metric labels or trace attributes.
"""
from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    REGISTRY,
    generate_latest,
)
from sqlalchemy import text

from backend.app.core.settings import settings

logger = logging.getLogger("carepilot.telemetry")

HTTP_REQUESTS_TOTAL = Counter(
    "carepilot_http_requests_total",
    "Total HTTP requests handled by CarePilot AI API",
    ["method", "path_template", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "carepilot_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path_template"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 60.0),
)

LLM_LATENCY_SECONDS = Histogram(
    "carepilot_llm_latency_seconds",
    "Local LLM draft generation latency in seconds",
    ["model", "ablation_arm"],
    buckets=(0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 40.0, 60.0, 120.0),
)

NLI_VALIDATION_TOTAL = Counter(
    "carepilot_nli_validation_total",
    "Count of pipeline validation outcomes by status",
    ["validation_status"],
)

REDFLAG_HITS_TOTAL = Counter(
    "carepilot_redflag_hits_total",
    "Count of deterministic red-flag evaluations by hit type",
    ["hit_type"],
)

PIPELINE_RUNS_TOTAL = Counter(
    "carepilot_pipeline_runs_total",
    "Count of clinical pipeline executions by ablation arm and outcome",
    ["ablation_arm", "validation_status", "is_red_flag_override"],
)

PIPELINE_FAILURES_TOTAL = Counter(
    "carepilot_pipeline_failures_total",
    "Count of pipeline fail-closed manual_required reasons",
    ["reason"],
)

WORKER_QUEUE_DEPTH = Gauge(
    "carepilot_worker_queue_depth",
    "Current pending pipeline job count in Redis or processing consultations in PostgreSQL",
)

_OTEL_TRACER = None
_OTEL_INITIALIZED = False


def get_tracer():
    """Return initialized OpenTelemetry tracer (no-op tracer when OTLP endpoint unset)."""
    global _OTEL_TRACER, _OTEL_INITIALIZED
    if _OTEL_INITIALIZED:
        return _OTEL_TRACER
    _OTEL_INITIALIZED = True
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        provider = trace.get_tracer_provider()
        if not isinstance(provider, TracerProvider):
            resource = Resource.create({"service.name": settings.otel_service_name or "carepilot-backend"})
            provider = TracerProvider(resource=resource)
            endpoint = (getattr(settings, "otel_exporter_otlp_endpoint", "") or "").strip()
            if endpoint:
                try:
                    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
                    from opentelemetry.sdk.trace.export import BatchSpanProcessor

                    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
                except Exception as exc:
                    logger.warning("Failed to configure OTLP exporter (%s); continuing with local TracerProvider", exc)
            trace.set_tracer_provider(provider)
        _OTEL_TRACER = trace.get_tracer("carepilot.pipeline")
    except Exception:
        _OTEL_TRACER = None
    return _OTEL_TRACER


def start_span(name: str, attributes: dict[str, Any] | None = None):
    tracer = get_tracer()
    if tracer is None:
        return nullcontext()
    return tracer.start_as_current_span(name, attributes=attributes or {})


def record_redflag(hit_type: str | None) -> None:
    REDFLAG_HITS_TOTAL.labels(hit_type=(hit_type or "none")).inc()


def record_llm_latency(model: str | None, ablation_arm: str | None, latency_ms: int | float | None) -> None:
    if latency_ms is None:
        return
    LLM_LATENCY_SECONDS.labels(
        model=(model or "unknown"),
        ablation_arm=(ablation_arm or "full"),
    ).observe(max(0.0, float(latency_ms) / 1000.0))


def record_pipeline_outcome(
    *,
    ablation_arm: str | None,
    validation_status: str | None,
    is_red_flag_override: bool,
    skip_reason: str | None = None,
) -> None:
    v_status = validation_status or "unknown"
    NLI_VALIDATION_TOTAL.labels(validation_status=v_status).inc()
    PIPELINE_RUNS_TOTAL.labels(
        ablation_arm=(ablation_arm or "full"),
        validation_status=v_status,
        is_red_flag_override="true" if is_red_flag_override else "false",
    ).inc()
    if skip_reason:
        PIPELINE_FAILURES_TOTAL.labels(reason=skip_reason).inc()


def refresh_worker_queue_depth(db_session=None) -> float:
    """Measure live queue depth from Redis list length or processing consultations in Postgres."""
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if redis_url:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=1.0)
            depth = float(client.llen(settings.redis_queue_key))
            WORKER_QUEUE_DEPTH.set(depth)
            return depth
        except Exception:
            pass

    if db_session is not None:
        try:
            cnt = db_session.execute(
                text("SELECT COUNT(*) FROM consultations WHERE thread_status = 'processing'")
            ).scalar()
            depth = float(cnt or 0)
            WORKER_QUEUE_DEPTH.set(depth)
            return depth
        except Exception:
            pass
    return 0.0


def render_prometheus_metrics(db_session=None) -> tuple[bytes, str]:
    refresh_worker_queue_depth(db_session)
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
