"""
D:\\CarePilotAI\\backend\\app\\core\\settings.py
Central settings loaded from .env — covers Pillar A (Data & Retrieval) and
Pillar B (RAG Generation Pipeline) configuration.

SECURITY NOTE: All secrets (db_password, gemini_api_key) are read exclusively
from the .env file. They are NEVER hardcoded here. The .env file is git-ignored.
"""
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = PROJECT_ROOT / "backend" / ".env"


def _default_hf_hub_dir() -> Path:
    hub = os.environ.get("HF_HUB_CACHE", "").strip()
    if hub:
        return Path(hub).expanduser()
    hf_home = os.environ.get("HF_HOME", "").strip()
    if hf_home:
        return Path(hf_home).expanduser() / "hub"
    model_cache = os.environ.get("MODEL_CACHE_DIR", "").strip()
    if model_cache:
        return Path(model_cache).expanduser()
    return Path.home() / ".cache" / "huggingface" / "hub"


def _default_snapshot_path(repo_folder: str, revision: str) -> str:
    return (_default_hf_hub_dir() / repo_folder / "snapshots" / revision).as_posix()


class Settings(BaseSettings):
    # ── Database ─────────────────────────────────────────────────────────────
    database_url: str = ""       # Read-only Synthea EHR + KB provenance DB (carepilot_v3)
    consult_database_url: str = ""  # Live app consultations/appointments/users DB
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "carepilot_v3"
    consult_db_name: str = "carepilot_consultations"
    db_user: str = "postgres"
    db_password: str = ""       # Must be set in backend/.env — never hardcode


    # ── Synthea ───────────────────────────────────────────────────────────────
    synthea_seed: int = 42
    synthea_patient_count: int = 2000
    synthea_state: str = "Massachusetts"

    # ── Knowledge Base (Pillar A) ─────────────────────────────────────────────
    kb_snapshot_id: str = "v5"
    chroma_collection: str = "carepilot_kb_v5"
    chroma_persist_dir: str = Field(
        default_factory=lambda: (PROJECT_ROOT / "rag_knowledge" / "chroma_db").as_posix()
    )
    bm25_index_path: str = Field(
        default_factory=lambda: (PROJECT_ROOT / "rag_knowledge" / "bm25_index_v5.pkl").as_posix()
    )
    upload_dir: str = Field(
        default_factory=lambda: (PROJECT_ROOT / "data" / "uploads").as_posix()
    )

    # ── Encrypted Object Storage & Malware Scanning (Priority 0.5) ───────────
    object_storage_backend: str = "local"     # local | s3 | gcs ('s3' works for AWS S3 and MinIO)
    object_storage_bucket: str = ""           # required for s3 / gcs
    object_storage_prefix: str = "patient-documents"
    object_storage_endpoint_url: str = ""     # e.g. http://minio:9000 for MinIO
    object_storage_region: str = "us-east-1"
    object_storage_access_key: str = ""
    object_storage_secret_key: str = ""
    object_storage_sse: str = "AES256"        # AES256 | aws:kms | "" (empty disables SSE header)
    object_storage_kms_key_id: str = ""

    malware_scan_mode: str = "magic_and_clamav"  # disabled | magic | clamav | magic_and_clamav
    clamav_host: str = ""                        # e.g. clamav / 127.0.0.1
    clamav_port: int = 3310
    malware_scan_fail_closed: bool = False       # true in strict production to block unscanned files
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_model_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    # Portable local cache path resolved from HF_HUB_CACHE / HF_HOME / MODEL_CACHE_DIR / $HOME.
    embedding_model_path: str = Field(
        default_factory=lambda: _default_snapshot_path(
            "models--BAAI--bge-small-en-v1.5",
            "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        )
    )
    embedding_dimension: int = 384

    # ── NLI — pinned local snapshot (Pillar B B5) ────────────────────────────
    nli_model: str = "cross-encoder/nli-deberta-v3-small"
    nli_model_revision: str = "fa2804872c3b4bd748f38c0185cc85775361e735"
    nli_model_path: str = Field(
        default_factory=lambda: _default_snapshot_path(
            "models--cross-encoder--nli-deberta-v3-small",
            "fa2804872c3b4bd748f38c0185cc85775361e735",
        )
    )
    allow_portable_model_paths: bool = False  # Set true in containers mounting HF snapshots via MODEL_CACHE_DIR

    # ── LLM — Local (Pillar B) ────────────────────────────────────────────────
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:8b"
    llm_local_model_path: str = Field(
        default_factory=lambda: (PROJECT_ROOT / "models" / "qwen-4b-q4.gguf").as_posix()
    )
    llm_local_n_gpu_layers: int = 20
    llm_local_max_tokens: int = 1024

    # ── LLM — Gemini API Fallback (Pillar B) ─────────────────────────────────
    gemini_api_key: str = ""               # Set in backend/.env — never hardcode
    gemini_model: str = "gemini-1.5-flash"

    # ── Retrieval Configuration (Pillar B P5) ────────────────────────────────
    kb_dense_top_k: int = 15              # ChromaDB candidate pool size
    kb_bm25_top_k: int = 15              # BM25 candidate pool size
    kb_rrf_k: int = 60                    # Reciprocal Rank Fusion constant
    kb_final_top_n: int = 8              # Final KB chunks sent to LLM
    kb_rerank_enabled: bool = True        # Second-stage reranking over top-15 fused candidates
    kb_rerank_candidate_k: int = 15
    kb_rerank_backend: str = "auto"       # auto | cross_encoder | hybrid_rescore
    kb_reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    kb_reranker_model_revision: str = ""
    kb_reranker_model_path: str = ""
    kb_guidelines_manifest_path: str = "data/manifests/kb_guidelines_v1.json"
    kb_guidelines_chunks_path: str = "rag_knowledge/guidelines/guideline_chunks.jsonl"
    kb_guideline_max_age_days: int = 180
    kb_patient_ed_max_age_days: int = 365
    ehr_retrieval_k: int = 5             # EHR rows per category (lab, condition, rx)

    # ── Document Text Extraction & RAG (Priority 1.3) ─────────────────────────
    document_rag_enabled: bool = True
    document_extract_max_pages: int = 20
    document_extract_max_chars: int = 12000
    document_rag_top_k: int = 3
    ocr_tesseract_cmd: str = ""

    # ── Live EHR (FHIR R4) & Scheduling Webhooks (Priority 1.4) ──────────────
    ehr_data_source: str = "postgres"     # postgres | fhir_r4 | hybrid
    fhir_base_url: str = ""
    fhir_auth_mode: str = "none"          # none | bearer | client_credentials
    fhir_bearer_token: str = ""
    fhir_token_url: str = ""
    fhir_client_id: str = ""
    fhir_client_secret: str = ""
    fhir_scope: str = "system/*.read"
    fhir_timeout_seconds: float = 10.0
    scheduling_webhook_url: str = ""
    notification_webhook_url: str = ""
    webhook_signing_secret: str = ""
    webhook_timeout_seconds: float = 5.0

    # ── Validation Thresholds & Calibration (Pillar B P7 / Priority 1.1) ─────
    faithfulness_threshold: float = 0.80    # Citation coverage floor (COVERAGE_THRESHOLD)
    nli_pass_threshold: float = 0.15        # Direct entailment threshold for unflagged pass (D-006)
    nli_warn_threshold: float = 0.001       # Entailment noise floor for warning gating (D-006)
    nli_entailment_threshold: float = 0.15  # Alias for backward compatibility (matches nli_pass_threshold)
    contradiction_ceiling: float = 0.05     # Hallucination/contradiction ceiling (D-006)
    nli_calibration_manifest_path: str = "data/manifests/nli_calibration.json"
    nli_calibration_min_kappa: float = 0.70
    nli_calibration_min_samples: int = 30

    # ── Background Worker & Queue (Priority 0.2) ───────────────────────────────
    # 'inline' runs B2->B5 synchronously inside HTTP (default for pytest/CLI);
    # 'async' offloads B2->B5 to Redis worker (or bounded thread pool if REDIS_URL unset).
    pipeline_execution_mode: str = "inline"  # inline | async
    redis_url: str = ""                      # e.g. redis://localhost:6379/0
    redis_queue_key: str = "carepilot:pipeline:jobs"
    redis_events_channel: str = "carepilot:queue:events"
    worker_max_threads: int = 2

    # ── Runtime Environment & Secrets (P0 Security) ──────────────────────────
    app_env: str = "development"            # development | staging | production
    secrets_provider: str = "env"           # env | aws | gcp
    aws_secret_id: str = ""
    aws_region: str = ""
    gcp_secret_resource: str = ""
    enforce_https_headers: bool = True

    # ── Observability & PHI Log Scrubbing (Priority 2) ──────────────────────
    metrics_enabled: bool = True
    metrics_auth_token: str = ""
    rate_limit_trust_proxy: bool = True
    otel_service_name: str = "carepilot-backend"
    otel_exporter_otlp_endpoint: str = ""
    phi_log_scrubbing_enabled: bool = True

    # ── API Server ────────────────────────────────────────────────────────────
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://localhost:8081"

    # ── Production IAM (Auth0 OIDC / JWKS) + Dev Fallback ─────────────────────
    # Set AUTH_MODE=oidc in production; 'hybrid' allows Auth0 RS256 alongside
    # local_dev HS256 outside production so offline tests & local demos work.
    auth_mode: str = "hybrid"               # oidc | local_dev | hybrid
    auth0_domain: str = ""                  # e.g. your-tenant.us.auth0.com
    auth0_audience: str = ""                # e.g. https://api.carepilot.health
    oidc_issuer_url: str = ""               # optional override; defaults to https://{auth0_domain}/
    oidc_jwks_url: str = ""                 # optional override; defaults to {oidc_issuer}.well-known/jwks.json
    oidc_algorithms: str = "RS256"

    # Local dev fallback only (rejected when APP_ENV=production or AUTH_MODE=oidc)
    auth_secret_key: str = ""
    auth_token_ttl_minutes: int = 60
    auth_token_issuer: str = "carepilot-local"

    # Fail closed while the canonical Chroma artifact remains unresolved.
    # Enabling this requires a separately approved, verified artifact.
    kb_retrieval_enabled: bool = False

    @property
    def is_production(self) -> bool:
        return (self.app_env or "").strip().lower() == "production"

    @property
    def oidc_issuer(self) -> str:
        raw = (self.oidc_issuer_url or "").strip()
        if raw:
            return raw if raw.endswith("/") else f"{raw}/"
        domain = (self.auth0_domain or "").strip().removeprefix("https://").removeprefix("http://").strip("/")
        return f"https://{domain}/" if domain else ""

    @property
    def oidc_jwks_uri(self) -> str:
        if (self.oidc_jwks_url or "").strip():
            return self.oidc_jwks_url.strip()
        issuer = self.oidc_issuer
        return f"{issuer}.well-known/jwks.json" if issuer else ""

    @property
    def oidc_configured(self) -> bool:
        return bool(self.oidc_issuer and (self.auth0_audience or "").strip())

    @property
    def oidc_algorithms_list(self) -> list[str]:
        return [a.strip() for a in (self.oidc_algorithms or "RS256").split(",") if a.strip()]

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg2://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def consult_db_url(self) -> str:
        """Separate database URL for live portal consultations, replies, appointments, and users."""
        if self.consult_database_url:
            return self.consult_database_url
        if self.database_url and "/" in self.database_url.rsplit(":", 1)[-1]:
            base, _ = self.database_url.rsplit("/", 1)
            return f"{base}/{self.consult_db_name}"
        return (
            f"postgresql+psycopg2://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.consult_db_name}"
        )


    @property
    def db_url_sync(self) -> str:
        return self.db_url

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        # Wildcard origins are incompatible with authenticated CORS; fail closed
        # rather than silently allowing any origin with credentials.
        return [origin for origin in origins if origin != "*"]

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

from backend.app.core.secrets import apply_runtime_secrets  # noqa: E402

apply_runtime_secrets(settings)
