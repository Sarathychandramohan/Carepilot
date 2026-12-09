"""Metadata-only integrity checks for approved offline model artifacts.

This module intentionally uses only the Python standard library. It never
imports a model library, deserializes pickle/NumPy data, or opens retrieval
stores. Runtime loaders call these checks before importing model libraries or
deserializing classifier artifacts.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, BinaryIO


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MANIFEST_PATH = PROJECT_ROOT / "data" / "manifests" / "offline_model_artifacts_v1.json"


class ArtifactIntegrityError(RuntimeError):
    """An approved local artifact is absent, inconsistent, or outside policy."""


def load_artifact_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ArtifactIntegrityError("Offline artifact manifest is unavailable or invalid") from exc
    if data.get("manifest_version") != "1.0.0":
        raise ArtifactIntegrityError("Offline artifact manifest version is not approved")
    return data


def sha256_stream(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return sha256_stream(stream)


def _require_absolute_directory(
    configured_path: str,
    approved_path: str,
    label: str,
    *,
    allow_portable: bool = False,
) -> Path:
    candidate = Path(configured_path).expanduser()
    if not candidate.is_absolute():
        raise ArtifactIntegrityError(f"{label} snapshot path must be absolute")
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ArtifactIntegrityError(f"{label} snapshot is unavailable") from exc
    if not resolved.is_dir():
        raise ArtifactIntegrityError(f"{label} snapshot is not a directory")

    if allow_portable:
        return resolved

    approved = Path(approved_path).expanduser()
    if not approved.is_absolute():
        raise ArtifactIntegrityError(f"{label} snapshot path must be absolute")
    try:
        approved_resolved = approved.resolve(strict=True)
    except OSError as exc:
        raise ArtifactIntegrityError(f"{label} snapshot is unavailable") from exc
    if resolved != approved_resolved:
        raise ArtifactIntegrityError(f"{label} snapshot path is not manifest-approved")
    return resolved


def _contained_file(root: Path, relative_path: str, label: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ArtifactIntegrityError(f"{label} manifest contains an unsafe relative path")
    try:
        candidate = (root / relative).resolve(strict=True)
        candidate.relative_to(root)
    except (OSError, ValueError) as exc:
        raise ArtifactIntegrityError(f"{label} required artifact is missing or escapes its root") from exc
    if not candidate.is_file():
        raise ArtifactIntegrityError(f"{label} required artifact is not a regular file")
    return candidate


def _verify_file_hash(path: Path, expected_hash: str, label: str) -> None:
    if sha256_file(path) != expected_hash:
        raise ArtifactIntegrityError(f"{label} SHA-256 mismatch")


def verify_model_snapshot(
    kind: str,
    *,
    configured_path: str,
    configured_identity: str,
    configured_revision: str,
    configured_dimension: int | None = None,
    manifest: dict[str, Any] | None = None,
    allow_portable: bool | None = None,
) -> Path:
    """Verify a pinned embedding or NLI snapshot without loading a model."""
    manifest = manifest or load_artifact_manifest()
    if kind not in {"embedding", "nli"}:
        raise ArtifactIntegrityError("Unsupported offline model kind")
    spec = manifest[kind]
    label = "Embedding" if kind == "embedding" else "NLI"
    if configured_identity != spec["identity"]:
        raise ArtifactIntegrityError(f"{label} model identity is not approved")
    if configured_revision != spec["revision"]:
        raise ArtifactIntegrityError(f"{label} model revision is not approved")
    if configured_dimension is not None and configured_dimension != spec.get("dimension"):
        raise ArtifactIntegrityError(f"{label} configured dimension is not approved")

    if allow_portable is None:
        try:
            from backend.app.core.settings import settings as _app_settings
            allow_portable = bool(getattr(_app_settings, "allow_portable_model_paths", False))
        except Exception:
            allow_portable = False

    root = _require_absolute_directory(
        configured_path,
        spec["approved_path"],
        label,
        allow_portable=bool(allow_portable),
    )
    if root.name != spec["revision"]:
        raise ArtifactIntegrityError(f"{label} snapshot directory does not match its revision")
    for relative_path, expected_hash in spec["files"].items():
        artifact = _contained_file(root, relative_path, label)
        _verify_file_hash(artifact, expected_hash, f"{label} {relative_path}")

    if kind == "embedding":
        try:
            transformer = json.loads((root / "config.json").read_text(encoding="utf-8"))
            pooling = json.loads((root / "1_Pooling" / "config.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArtifactIntegrityError("Embedding dimension metadata is invalid") from exc
        expected_dimension = spec["dimension"]
        if transformer.get("hidden_size") != expected_dimension:
            raise ArtifactIntegrityError("Embedding transformer dimension is incompatible")
        if pooling.get("word_embedding_dimension") != expected_dimension:
            raise ArtifactIntegrityError("Embedding pooling dimension is incompatible")
    else:
        try:
            nli_config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArtifactIntegrityError("NLI label metadata is invalid") from exc
        actual_labels = {str(key): value for key, value in nli_config.get("id2label", {}).items()}
        if actual_labels != spec["labels"]:
            raise ArtifactIntegrityError("NLI label mapping is incompatible")
    return root


def classifier_artifact_paths(manifest: dict[str, Any] | None = None) -> dict[Path, str]:
    manifest = manifest or load_artifact_manifest()
    models_root = (PROJECT_ROOT / "backend" / "models").resolve(strict=True)
    result: dict[Path, str] = {}
    for relative_path, expected_hash in manifest["classifiers"]["files"].items():
        candidate = _contained_file(PROJECT_ROOT, relative_path, "Classifier")
        try:
            candidate.relative_to(models_root)
        except ValueError as exc:
            raise ArtifactIntegrityError("Classifier artifact escapes the approved models directory") from exc
        result[candidate] = expected_hash
    return result


def verify_classifier_artifacts(manifest: dict[str, Any] | None = None) -> dict[Path, str]:
    """Verify every classifier-related artifact before any deserialization/use."""
    paths = classifier_artifact_paths(manifest)
    for path, expected_hash in paths.items():
        _verify_file_hash(path, expected_hash, f"Classifier {path.name}")
    return paths


def load_verified_pickle(path: Path, expected_hash: str) -> Any:
    """Deserialize only the exact byte stream whose hash was just verified."""
    with path.open("rb") as stream:
        actual_hash = sha256_stream(stream)
        if actual_hash != expected_hash:
            raise ArtifactIntegrityError(f"Classifier {path.name} SHA-256 mismatch")
        stream.seek(0)
        import pickle

        return pickle.load(stream)
