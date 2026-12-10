"""Item 1 (SEC-01) tests: fail-closed Redis guard & memory-fallback warnings."""
from __future__ import annotations

import logging
import pytest
from fastapi.testclient import TestClient


def test_validate_redis_fail_closed_cases():
    from backend.app.core.secrets import validate_redis_fail_closed

    # Fails when WEB_CONCURRENCY=2 and REDIS_URL missing
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        validate_redis_fail_closed({"APP_ENV": "development", "WEB_CONCURRENCY": "2"})

    # Fails when APP_ENV=production or staging without REDIS_URL
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        validate_redis_fail_closed({"APP_ENV": "production", "WEB_CONCURRENCY": "1"})

    with pytest.raises(RuntimeError, match="REDIS_URL"):
        validate_redis_fail_closed({"APP_ENV": "staging"})

    # Passes when REDIS_URL is set even with multiple workers & production
    validate_redis_fail_closed({
        "APP_ENV": "production",
        "WEB_CONCURRENCY": "4",
        "REDIS_URL": "redis://redis:6379/0",
    })

    # Passes for local/dev/test single-worker without Redis
    validate_redis_fail_closed({})
    validate_redis_fail_closed({"APP_ENV": "local", "WEB_CONCURRENCY": "1"})
    validate_redis_fail_closed({"APP_ENV": "test"})

    # Defensive WEB_CONCURRENCY parsing: empty / garbage falls back to 1
    validate_redis_fail_closed({"APP_ENV": "development", "WEB_CONCURRENCY": ""})
    validate_redis_fail_closed({"APP_ENV": "development", "WEB_CONCURRENCY": "abc"})
    validate_redis_fail_closed({"APP_ENV": "development", "WEB_CONCURRENCY": "0"})


def test_app_lifespan_refuses_boot_without_redis_when_multiworker(monkeypatch):
    from backend.app.main import app

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr("backend.app.main.settings.redis_url", "")

    with pytest.raises(RuntimeError, match="REDIS_URL"):
        with TestClient(app):
            pass


def test_rate_limit_and_realtime_log_warnings_on_memory_fallback(monkeypatch, caplog):
    from backend.app.core import rate_limit as rl_mod
    from backend.app.api import realtime as rt_mod
    from starlette.requests import Request

    monkeypatch.setattr(rl_mod.settings, "redis_url", "")
    monkeypatch.setattr(rt_mod.settings, "redis_url", "")
    rl_mod._GLOBAL_LIMITER.reset()

    scope = {"type": "http", "method": "GET", "path": "/api/test", "headers": [], "client": ("127.0.0.1", 1234)}
    req = Request(scope)
    dep = rl_mod.rate_limit("test_sec01", max_requests=5, window_seconds=60)

    with caplog.at_level(logging.WARNING):
        dep(req)
        ticket = rt_mod._issue_ws_ticket(user_id=1001)
        assert ticket

    messages = [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.WARNING]
    assert any("rate_limit" in m.lower() or "in-memory" in m.lower() for m in messages)
    assert any("ws" in m.lower() or "ticket" in m.lower() or "in-memory" in m.lower() for m in messages)
