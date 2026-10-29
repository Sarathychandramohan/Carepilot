"""Metadata-only offline artifact preflight.

This utility does not import model libraries, deserialize pickle/BM25, open
Chroma, connect to PostgreSQL/Ollama, or perform network operations.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.app.core.offline_artifacts import (
    ArtifactIntegrityError,
    DEFAULT_MANIFEST_PATH,
    load_artifact_manifest,
    verify_classifier_artifacts,
    verify_model_snapshot,
)
from backend.app.core.settings import settings


def run_preflight(
    settings_obj: Any = settings,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> list[str]:
    """Return all metadata failures; an empty list means pass."""
    errors: list[str] = []
    try:
        manifest = load_artifact_manifest(manifest_path)
    except ArtifactIntegrityError as exc:
        return [str(exc)]

    checks = (
        lambda: verify_model_snapshot(
            "embedding",
            configured_path=settings_obj.embedding_model_path,
            configured_identity=settings_obj.embedding_model,
            configured_revision=settings_obj.embedding_model_revision,
            configured_dimension=settings_obj.embedding_dimension,
            manifest=manifest,
        ),
        lambda: verify_model_snapshot(
            "nli",
            configured_path=settings_obj.nli_model_path,
            configured_identity=settings_obj.nli_model,
            configured_revision=settings_obj.nli_model_revision,
            manifest=manifest,
        ),
        lambda: verify_classifier_artifacts(manifest),
    )
    for check in checks:
        try:
            check()
        except (ArtifactIntegrityError, OSError, ValueError, KeyError) as exc:
            errors.append(str(exc) or type(exc).__name__)
    if settings_obj.kb_retrieval_enabled is not False:
        errors.append("KB retrieval must remain disabled")
    return errors


def main() -> int:
    errors = run_preflight()
    if errors:
        print("OFFLINE MODEL PREFLIGHT: FAIL")
        for error in errors:
            print(f"- {error}")
        return 1
    print("OFFLINE MODEL PREFLIGHT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
