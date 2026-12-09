"""
PHI / PII Scrubbing Filter & Helpers for Application Logging (Priority 2).

Masks emails, SSNs, phone numbers, DOBs, bearer/JWT secrets, and sensitive
query/body parameters across Python stdlib, FastAPI, Uvicorn, and worker logs.
"""
from __future__ import annotations

import logging
import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-_.=]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\b")
_SENSITIVE_KV_RE = re.compile(
    r"(?i)\b(query_text|password|current_password|new_password|secret|token|access_token|"
    r"refresh_token|authorization|ssn|birth_date|dob|patient_name|full_name|first_name|last_name)"
    r"\s*([=:])\s*([^\s,&\"']+|\"[^\"]*\"|'[^']*')"
)

SENSITIVE_FIELD_KEYS = frozenset({
    "query_text",
    "final_response",
    "extracted_text",
    "password",
    "current_password",
    "new_password",
    "password_hash",
    "access_token",
    "refresh_token",
    "secret",
    "email",
    "phone",
    "ssn",
    "birth_date",
    "dob",
    "first_name",
    "last_name",
    "full_name",
    "patient_name",
    "address",
})


def scrub_phi_text(value: str) -> str:
    """Redact common PII/PHI patterns and sensitive secrets from free-form log strings."""
    if not value:
        return value
    out = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", value)
    out = _JWT_RE.sub("[REDACTED_JWT]", out)
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = _SSN_RE.sub("[REDACTED_SSN]", out)
    out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    out = _SENSITIVE_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", out)
    return out


def scrub_phi_value(obj: Any) -> Any:
    """Recursively mask sensitive fields in dicts/lists/strings prior to structured logging."""
    if isinstance(obj, str):
        return scrub_phi_text(obj)
    if isinstance(obj, dict):
        cleaned: dict[Any, Any] = {}
        for k, v in obj.items():
            if str(k).strip().lower() in SENSITIVE_FIELD_KEYS:
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = scrub_phi_value(v)
        return cleaned
    if isinstance(obj, list):
        return [scrub_phi_value(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(scrub_phi_value(item) for item in obj)
    return obj


class PhiScrubbingFilter(logging.Filter):
    """Logging filter that scrubs PII/PHI from LogRecord message and args in-place."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            scrubbed = scrub_phi_text(rendered)
            if scrubbed != rendered:
                # Replace formatted message safely so `%s` args don't re-inject PHI
                record.msg = scrubbed.replace("%", "%%")
                record.args = ()
            elif isinstance(record.msg, str):
                record.msg = scrub_phi_text(record.msg)
        except Exception:
            # Fallback: never drop a log record or raise inside logging
            if isinstance(record.msg, str):
                record.msg = scrub_phi_text(record.msg)
        return True


def configure_phi_safe_logging() -> None:
    """Attach PhiScrubbingFilter idempotently to root and ASGI/worker loggers."""
    from backend.app.core.settings import settings

    if not getattr(settings, "phi_log_scrubbing_enabled", True):
        return

    logger_names = ("", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi", "carepilot", "carepilot.worker")
    for name in logger_names:
        lg = logging.getLogger(name)
        if not any(isinstance(f, PhiScrubbingFilter) for f in lg.filters):
            lg.addFilter(PhiScrubbingFilter())
        for handler in lg.handlers:
            if not any(isinstance(f, PhiScrubbingFilter) for f in handler.filters):
                handler.addFilter(PhiScrubbingFilter())
