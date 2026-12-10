"""
Pluggable runtime secrets loader & fail-closed production security validation.

Supports:
  - SECRETS_PROVIDER=env (default: 12-factor / container / Vercel injected env vars)
  - SECRETS_PROVIDER=aws (AWS Secrets Manager JSON bundle via AWS_SECRET_ID)
  - SECRETS_PROVIDER=gcp (Google Cloud Secret Manager via GCP_SECRET_RESOURCE)

Never prints or logs loaded secret values.
"""
from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any, Mapping

if TYPE_CHECKING:
    from backend.app.core.settings import Settings

_PLACEHOLDER_MARKERS = (
    "choose_a_password",
    "your-tenant",
    "your_tenant",
    "your-client-id",
    "replace",
    "changeme",
    "change_me",
    "example_secret",
    "example.com",
)


def _contains_placeholder(value: str) -> bool:
    lowered = (value or "").strip().lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _load_aws_secrets(secret_id: str, region: str) -> dict[str, str]:
    try:
        import boto3  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "SECRETS_PROVIDER=aws requires 'boto3' installed in the Python environment"
        ) from exc
    kwargs: dict[str, Any] = {}
    if region:
        kwargs["region_name"] = region
    client = boto3.client("secretsmanager", **kwargs)
    resp = client.get_secret_value(SecretId=secret_id)
    secret_str = resp.get("SecretString") or ""
    if not secret_str:
        return {}
    parsed = json.loads(secret_str)
    if not isinstance(parsed, dict):
        raise ValueError("AWS secret value must be a JSON object mapping ENV_KEY -> secret")
    return {str(k): str(v) for k, v in parsed.items() if v is not None}


def _load_gcp_secrets(resource_name: str) -> dict[str, str]:
    try:
        from google.cloud import secretmanager  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "SECRETS_PROVIDER=gcp requires 'google-cloud-secret-manager' installed"
        ) from exc
    client = secretmanager.SecretManagerServiceClient()
    resp = client.access_secret_version(request={"name": resource_name})
    payload = resp.payload.data.decode("utf-8")
    parsed = json.loads(payload)
    if not isinstance(parsed, dict):
        raise ValueError("GCP secret payload must be a JSON object mapping ENV_KEY -> secret")
    return {str(k): str(v) for k, v in parsed.items() if v is not None}


def apply_runtime_secrets(cfg: "Settings" | None = None) -> dict[str, str]:
    """
    Fetch secrets from the configured cloud secrets backend when
    SECRETS_PROVIDER != 'env', applying values into os.environ (without overwriting
    explicitly injected container environment variables) and updating the
    in-memory Settings object.
    """
    provider = (
        (cfg.secrets_provider if cfg is not None else os.environ.get("SECRETS_PROVIDER", "env"))
        or "env"
    ).strip().lower()

    if provider == "env":
        return {"provider": "env", "loaded_keys": "0"}

    if provider == "aws":
        secret_id = (cfg.aws_secret_id if cfg is not None else "") or os.environ.get("AWS_SECRET_ID", "")
        region = (cfg.aws_region if cfg is not None else "") or os.environ.get("AWS_REGION", "")
        if not secret_id:
            raise RuntimeError("SECRETS_PROVIDER=aws requires AWS_SECRET_ID")
        values = _load_aws_secrets(secret_id, region)
    elif provider == "gcp":
        resource = (cfg.gcp_secret_resource if cfg is not None else "") or os.environ.get("GCP_SECRET_RESOURCE", "")
        if not resource:
            raise RuntimeError("SECRETS_PROVIDER=gcp requires GCP_SECRET_RESOURCE")
        values = _load_gcp_secrets(resource)
    else:
        raise RuntimeError(f"Unsupported SECRETS_PROVIDER '{provider}'; expected 'env', 'aws', or 'gcp'")

    applied = 0
    for key, val in values.items():
        if key not in os.environ or not os.environ[key]:
            os.environ[key] = val
            applied += 1
        if cfg is not None:
            attr = key.lower()
            if hasattr(cfg, attr) and isinstance(getattr(cfg, attr), str) and not getattr(cfg, attr):
                object.__setattr__(cfg, attr, val)

    return {"provider": provider, "loaded_keys": str(applied)}


_LOCAL_APP_ENVS = frozenset({"local", "dev", "development", "test", "testing"})


def _parse_web_concurrency(raw: str | None) -> int:
    cleaned = (raw or "").strip()
    if not cleaned:
        return 1
    try:
        workers = int(cleaned)
        return workers if workers >= 1 else 1
    except ValueError:
        return 1


def validate_redis_fail_closed(env: Mapping[str, str] | None = None) -> None:
    """
    Fail closed if REDIS_URL is unset while running multi-worker or in a non-local APP_ENV.
    In-memory fallback splits rate limits and WebSocket tickets across workers.
    """
    source = os.environ if env is None else env
    if (source.get("REDIS_URL") or "").strip():
        return
    app_env = (source.get("APP_ENV") or "development").strip().lower() or "development"
    workers = _parse_web_concurrency(source.get("WEB_CONCURRENCY"))
    if workers > 1 or app_env not in _LOCAL_APP_ENVS:
        raise RuntimeError(
            "REDIS_URL must be configured when WEB_CONCURRENCY > 1 or APP_ENV is non-local "
            f"(found APP_ENV='{app_env}', WEB_CONCURRENCY={workers}); refusing to start with "
            "per-process in-memory rate-limit/WebSocket fallback."
        )


def validate_production_security(cfg: "Settings") -> list[str]:
    """
    Fail-closed validation executed at startup when APP_ENV=production.
    Returns an empty list outside production; raises RuntimeError on any
    insecure production configuration.
    """
    if not cfg.is_production:
        return []

    errors: list[str] = []

    if cfg.auth_mode != "oidc":
        errors.append(
            f"Production deployment requires AUTH_MODE='oidc' (found '{cfg.auth_mode}'). "
            "Local password / HS256 prototype auth cannot be enabled in production."
        )

    if not cfg.oidc_configured:
        errors.append(
            "Production OIDC requires AUTH0_DOMAIN (or OIDC_ISSUER_URL) and AUTH0_AUDIENCE."
        )
    else:
        if _contains_placeholder(cfg.oidc_issuer) or _contains_placeholder(cfg.auth0_audience):
            errors.append("OIDC issuer/audience contains placeholder text.")
        if not cfg.oidc_issuer.startswith("https://"):
            errors.append("Production OIDC issuer must use HTTPS.")

    origins = cfg.cors_origins_list
    if not origins:
        errors.append("Production requires at least one explicit HTTPS origin in CORS_ORIGINS.")
    else:
        for origin in origins:
            if not origin.startswith("https://"):
                errors.append(f"Production CORS origin must use https:// (found '{origin}').")
            if "localhost" in origin.lower() or "127.0.0.1" in origin:
                errors.append(f"Production CORS origin must not target localhost ('{origin}').")

    for label, url_val in (("DATABASE_URL", cfg.db_url), ("CONSULT_DATABASE_URL", cfg.consult_db_url)):
        if not url_val or _contains_placeholder(url_val):
            errors.append(f"Production {label} is missing or uses a placeholder credential.")

    if (cfg.pipeline_execution_mode or "").strip().lower() != "async" or not (cfg.redis_url or "").strip():
        errors.append(
            "Production deployment requires PIPELINE_EXECUTION_MODE='async' and a configured REDIS_URL "
            "for background worker execution."
        )

    storage_backend = (getattr(cfg, "object_storage_backend", "local") or "local").strip().lower()
    storage_bucket = (getattr(cfg, "object_storage_bucket", "") or "").strip()
    if storage_backend not in ("s3", "gcs") or not storage_bucket:
        errors.append(
            "Production deployment requires durable encrypted object storage "
            "(OBJECT_STORAGE_BACKEND='s3' or 'gcs' with OBJECT_STORAGE_BUCKET configured)."
        )
    elif storage_backend == "s3" and not (getattr(cfg, "object_storage_sse", "") or "").strip():
        errors.append("Production S3 object storage requires server-side encryption (OBJECT_STORAGE_SSE).")

    if errors:
        raise RuntimeError("Production security check failed:\n- " + "\n- ".join(errors))

    return errors
