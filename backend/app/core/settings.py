"""
D:\\CarePilotAI\\backend\\app\\core\\settings.py
Central settings loaded from .env — covers Pillar A (Data & Retrieval) and
Pillar B (RAG Generation Pipeline) configuration.

SECURITY NOTE: All secrets (db_password, gemini_api_key) are read exclusively
from the .env file. They are NEVER hardcoded here. The .env file is git-ignored.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[3] / "backend" / ".env"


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
    bm25_index_path: str = "D:/CarePilotAI/rag_knowledge/bm25_index_v5.pkl"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_model_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    # Phase 7 approved absolute local snapshot. Environment overrides must point
    # to the same manifest-approved snapshot or metadata preflight fails closed.
    embedding_model_path: str = (
        "C:/Users/SARATHY/.cache/huggingface/hub/"
        "models--BAAI--bge-small-en-v1.5/snapshots/"
        "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    )
    embedding_dimension: int = 384

    # ── NLI — pinned local snapshot (Pillar B B5) ────────────────────────────
    nli_model: str = "cross-encoder/nli-deberta-v3-small"
    nli_model_revision: str = "fa2804872c3b4bd748f38c0185cc85775361e735"
    nli_model_path: str = (
        "C:/Users/SARATHY/.cache/huggingface/hub/"
        "models--cross-encoder--nli-deberta-v3-small/snapshots/"
        "fa2804872c3b4bd748f38c0185cc85775361e735"
    )

    # ── LLM — Local (Pillar B) ────────────────────────────────────────────────
    llm_local_model_path: str = "D:/CarePilotAI/models/qwen-4b-q4.gguf"
    llm_local_n_gpu_layers: int = 20        # Layers offloaded to RTX 2050
    llm_local_max_tokens: int = 1024

    # ── LLM — Gemini API Fallback (Pillar B) ─────────────────────────────────
    gemini_api_key: str = ""               # Set in backend/.env — never hardcode
    gemini_model: str = "gemini-1.5-flash"

    # ── Retrieval Configuration (Pillar B P5) ────────────────────────────────
    kb_dense_top_k: int = 15              # ChromaDB candidate pool size
    kb_bm25_top_k: int = 15              # BM25 candidate pool size
    kb_rrf_k: int = 60                    # Reciprocal Rank Fusion constant
    kb_final_top_n: int = 8              # Final KB chunks sent to LLM
    ehr_retrieval_k: int = 5             # EHR rows per category (lab, condition, rx)

    # ── Validation Thresholds (Pillar B P7 / Decision D-006) ──────────────────
    faithfulness_threshold: float = 0.80    # Citation coverage floor (COVERAGE_THRESHOLD)
    nli_pass_threshold: float = 0.15        # Direct entailment threshold for unflagged pass (D-006)
    nli_warn_threshold: float = 0.001       # Entailment noise floor for warning gating (D-006)
    nli_entailment_threshold: float = 0.15  # Alias for backward compatibility (matches nli_pass_threshold)
    contradiction_ceiling: float = 0.05     # Hallucination/contradiction ceiling (D-006)

    # ── API Server ────────────────────────────────────────────────────────────
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://localhost:8081"

    # ── Local demo authentication ────────────────────────────────────────────
    # Configure a random value of at least 32 characters in backend/.env.
    # This is intentionally a local research-prototype identity mechanism, not
    # a replacement for production IAM.
    auth_secret_key: str = ""
    auth_token_ttl_minutes: int = 60
    auth_token_issuer: str = "carepilot-local"

    # Fail closed while the canonical Chroma artifact remains unresolved.
    # Enabling this requires a separately approved, verified artifact.
    kb_retrieval_enabled: bool = False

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
