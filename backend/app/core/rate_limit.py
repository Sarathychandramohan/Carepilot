"""
D:\\CarePilotAI\\backend\\app\\core\\rate_limit.py

Thread-safe distributed (Redis-backed when REDIS_URL is configured) or
in-memory sliding-window rate limiter with trusted proxy IP extraction.
"""
from __future__ import annotations

import ipaddress
import logging
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import HTTPException, Request, status

from backend.app.core.settings import settings


_TRUSTED_PROXY_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_trusted_proxy_ip(host: str) -> bool:
    if not host or host in ("unknown", "testclient"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return any(ip in net for net in _TRUSTED_PROXY_NETS)
    except ValueError:
        return False


def extract_client_ip(request: Request) -> str:
    """Resolve client IP safely, respecting proxy headers only from trusted proxies."""
    peer = request.client.host if request.client else "unknown"
    if getattr(settings, "rate_limit_trust_proxy", True) and _is_trusted_proxy_ip(peer):
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            return xff.split(",", 1)[0].strip() or peer
    return peer


class SlidingWindowLimiter:
    """In-memory per-client sliding-window rate limiter (single-process fallback)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please try again shortly.",
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_GLOBAL_LIMITER = SlidingWindowLimiter()
logger = logging.getLogger(__name__)


def _check_redis_limit(key: str, max_requests: int, window_seconds: int) -> bool:
    """Enforce rate limit via Redis across all API workers; returns False if unavailable."""
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if not redis_url:
        return False
    try:
        import redis  # type: ignore[import-not-found]

        client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)
        bucket = int(time.time() // window_seconds)
        rkey = f"carepilot:rl:{key}:{bucket}"
        pipe = client.pipeline()
        pipe.incr(rkey)
        pipe.expire(rkey, window_seconds + 2)
        count, _ = pipe.execute()
        if int(count) > max_requests:
            retry_after = max(1, window_seconds - int(time.time() % window_seconds))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )
        return True
    except HTTPException:
        raise
    except Exception:
        return False


def rate_limit(scope: str, max_requests: int, window_seconds: int = 60) -> Callable:
    """FastAPI dependency enforcing a per-IP distributed/local sliding-window limit."""
    def _dependency(request: Request) -> None:
        client_host = extract_client_ip(request)
        key = f"{scope}:{client_host}"
        if not _check_redis_limit(key, max_requests=max_requests, window_seconds=window_seconds):
            logger.warning(
                "rate_limit using in-memory per-process fallback for scope=%s (REDIS_URL unavailable/unset)",
                scope,
            )
            _GLOBAL_LIMITER.check(key, max_requests=max_requests, window_seconds=window_seconds)

    return _dependency
