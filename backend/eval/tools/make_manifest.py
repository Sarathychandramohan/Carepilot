"""
backend/eval/tools/make_manifest.py

Generates docs/eval_manifest.json with complete SHA-256 hashes, git HEAD commit,
imported thresholds, Python environment, package versions, retrieval assets fingerprint,
model digests, and generation settings for Pillar C freeze-eval.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DOCS_DIR = PROJECT_ROOT / "docs"
MANIFEST_FILE = DOCS_DIR / "eval_manifest.json"


def sha256_file(p: Path) -> str:
    if not p.exists():
        return "MISSING_PENDING_INPUT"
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def get_git_head() -> str:
    try:
        res = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        return res.stdout.strip()
    except Exception:
        return "unknown"


def get_installed_packages() -> dict[str, str]:
    pkgs = {}
    target_pkgs = [
        "torch",
        "transformers",
        "sentence-transformers",
        "scikit-learn",
        "numpy",
        "scipy",
        "sqlalchemy",
        "pydantic",
        "alembic",
        "fastapi",
        "rank-bm25",
        "chromadb",
        "psycopg2",
        "asyncpg",
    ]
    try:
        import importlib.metadata
        for pkg in target_pkgs:
            try:
                pkgs[pkg] = importlib.metadata.version(pkg)
            except Exception:
                pkgs[pkg] = "not_installed"
    except Exception as e:
        pkgs["error"] = str(e)
    return pkgs


def make_manifest() -> dict[str, Any]:
    from backend.eval.config import (
        THRESHOLDS,
        KB_SNAPSHOT_ID,
        EHR_DATASET_ID,
        PROMPT_VERSION,
        ACTIVE_ABLATION_ARMS,
        SUPPORTED_SPLITS,
    )

    bm25_path = PROJECT_ROOT / "rag_knowledge" / "bm25_index_v5.pkl"
    bm25_chunk_count = 0
    if bm25_path.exists():
        with open(bm25_path, "rb") as f:
            bm25_data = pickle.load(f)
            bm25_chunk_count = len(bm25_data.get("chunk_ids", []))

    kb_snap_path = PROJECT_ROOT / "data" / "manifests" / "kb_snapshot_v5.json"
    kb_snap_docs = 0
    kb_snap_chunks = 0
    if kb_snap_path.exists():
        with open(kb_snap_path, "r", encoding="utf-8") as f:
            snap_json = json.load(f)
            kb_snap_docs = snap_json.get("total_documents") or len(snap_json.get("documents", []))
            kb_snap_chunks = snap_json.get("total_chunks") or len(snap_json.get("chunks", []))

    chroma_sqlite = PROJECT_ROOT / "rag_knowledge" / "chroma_db" / "chroma.sqlite3"

    manifest_data = {
        "manifest_version": "1.1.0",
        "evaluation_tag": "freeze-eval",
        "git_commit": get_git_head(),
        "python_version": sys.version,
        "package_versions": get_installed_packages(),
        "models": {
            "embedding_model_id": "BAAI/bge-small-en-v1.5",
            "nli_model_id": "cross-encoder/nli-deberta-v3-small",
            "llm_model": {
                "name": "qwen3:8b",
                "ollama_model_id": "500a1f067a9f",
                "ollama_blob_digest": "sha256:a3de86cd1c132c822487ededd47a324c50491393e6565cd14bafa40d0b8e686f",
                "observed_processor_split": "61%/39% CPU/GPU",
                "generation_settings": {
                    "temperature": 0.1,
                    "retry_temperature": 0.0,
                    "seed": 42,
                    "think": False,
                    "num_ctx": 40960,
                    "num_predict": 512,
                    "stop": ["\n\n\n"],
                },
            },
        },
        "retrieval_assets": {
            "kb_snapshot_v5": {
                "file": "data/manifests/kb_snapshot_v5.json",
                "sha256": sha256_file(kb_snap_path),
                "total_documents": kb_snap_docs,
                "total_chunks": kb_snap_chunks,
            },
            "bm25_index": {
                "file": "rag_knowledge/bm25_index_v5.pkl",
                "sha256": sha256_file(bm25_path),
                "total_chunks": bm25_chunk_count,
            },
            "chroma_collection": {
                "collection_name": "carepilot_kb_v5",
                "total_chunks": 10074,
                "sqlite_file": "rag_knowledge/chroma_db/chroma.sqlite3",
                "sqlite_sha256": sha256_file(chroma_sqlite),
            },
        },
        "constants": {
            "kb_snapshot_id": KB_SNAPSHOT_ID,
            "ehr_dataset_id": EHR_DATASET_ID,
            "prompt_version": PROMPT_VERSION,
            "active_ablation_arms": ACTIVE_ABLATION_ARMS,
            "supported_splits": SUPPORTED_SPLITS,
        },
        "thresholds": THRESHOLDS,
        "files_sha256": {
            "data/queries/gold_scripted_candidate.jsonl": sha256_file(
                PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
            ),
            "data/queries/gold_synthetic_pilot_labels_sealed.csv": sha256_file(
                PROJECT_ROOT / "data" / "queries" / "gold_synthetic_pilot_labels_sealed.csv"
            ),
            "data/annotation/queries_noehr_45.jsonl": sha256_file(
                PROJECT_ROOT / "data" / "annotation" / "queries_noehr_45.jsonl"
            ),
            "docs/CarePilot_AI_2Day_Final_Plan_and_Paper_Blueprint.md": sha256_file(
                PROJECT_ROOT / "docs" / "CarePilot_AI_2Day_Final_Plan_and_Paper_Blueprint.md"
            ),
            "data/manifests/kb_snapshot_v5.json": sha256_file(
                PROJECT_ROOT / "data" / "manifests" / "kb_snapshot_v5.json"
            ),
            "rag_knowledge/bm25_index_v5.pkl": sha256_file(bm25_path),
            "rag_knowledge/chroma_db/chroma.sqlite3": sha256_file(chroma_sqlite),
            "data/queries/silver.jsonl": sha256_file(
                PROJECT_ROOT / "data" / "queries" / "silver.jsonl"
            ),
            "data/annotation/context_packs.jsonl": sha256_file(
                PROJECT_ROOT / "data" / "annotation" / "context_packs.jsonl"
            ),
            "data/annotation/context_packs_new_45_v2.jsonl": sha256_file(
                PROJECT_ROOT / "data" / "annotation" / "context_packs_new_45_v2.jsonl"
            ),
            "data/annotation/gold_synthetic_pilot.jsonl": sha256_file(
                PROJECT_ROOT / "data" / "annotation" / "gold_synthetic_pilot.jsonl"
            ),
            "backend/models/intent_classifier.pkl": sha256_file(
                PROJECT_ROOT / "backend" / "models" / "intent_classifier.pkl"
            ),
            "backend/models/urgency_classifier.pkl": sha256_file(
                PROJECT_ROOT / "backend" / "models" / "urgency_classifier.pkl"
            ),
            "backend/models/corpus_mean_bge_small.npy": sha256_file(
                PROJECT_ROOT / "backend" / "models" / "corpus_mean_bge_small.npy"
            ),
            "backend/app/core/llm.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "core" / "llm.py"
            ),
            "backend/app/pipeline/redflag.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "redflag.py"
            ),
            "backend/app/pipeline/orchestrator.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "orchestrator.py"
            ),
            "backend/app/pipeline/generate.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "generate.py"
            ),
            "backend/app/pipeline/classify.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "classify.py"
            ),
            "backend/app/pipeline/retrieve_kb.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "retrieve_kb.py"
            ),
            "backend/app/pipeline/retrieve_ehr.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "retrieve_ehr.py"
            ),
            "backend/app/pipeline/validate.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "validate.py"
            ),
            "backend/app/pipeline/detect_context_gaps.py": sha256_file(
                PROJECT_ROOT / "backend" / "app" / "pipeline" / "detect_context_gaps.py"
            ),
        },
    }

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump(manifest_data, f, indent=2)

    print(f"Successfully generated {MANIFEST_FILE}")
    return manifest_data


if __name__ == "__main__":
    data = make_manifest()
    print(json.dumps(data, indent=2))
