"""Focused Phase 7 tests; no real model or protected service is accessed."""
from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.core import offline_artifacts
from backend.app.core.offline_artifacts import ArtifactIntegrityError
from backend.app.pipeline import classify as classify_module
from backend.app.pipeline import validate as validate_module
from backend.scripts import offline_model_preflight


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.fixture
def metadata_fixture(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    embedding_revision = "embedding-revision"
    nli_revision = "nli-revision"
    embedding = root / "approved" / "embedding" / embedding_revision
    nli = root / "approved" / "nli" / nli_revision

    embedding_config = _write(
        embedding / "config.json", json.dumps({"hidden_size": 384}).encode()
    )
    pooling_config = _write(
        embedding / "1_Pooling" / "config.json",
        json.dumps({"word_embedding_dimension": 384}).encode(),
    )
    nli_config = _write(
        nli / "config.json",
        json.dumps(
            {"id2label": {"0": "contradiction", "1": "entailment", "2": "neutral"}}
        ).encode(),
    )

    classifier_files = {}
    for name, content in (
        ("intent_classifier.pkl", b"intent fixture; never deserialized"),
        ("urgency_classifier.pkl", b"urgency fixture; never deserialized"),
        ("corpus_mean_bge_small.npy", b"mean fixture; never loaded"),
    ):
        path = _write(root / "backend" / "models" / name, content)
        classifier_files[f"backend/models/{name}"] = _hash(path)

    manifest = {
        "manifest_version": "1.0.0",
        "embedding": {
            "identity": "fixture/embedding",
            "revision": embedding_revision,
            "dimension": 384,
            "approved_path": str(embedding.resolve()),
            "files": {
                "config.json": _hash(embedding_config),
                "1_Pooling/config.json": _hash(pooling_config),
            },
        },
        "classifiers": {
            "embedding_dimension": 384,
            "intent_classes": ["a", "b"],
            "urgency_classes": ["routine", "soon", "urgent"],
            "files": classifier_files,
        },
        "nli": {
            "identity": "fixture/nli",
            "revision": nli_revision,
            "approved_path": str(nli.resolve()),
            "labels": {"0": "contradiction", "1": "entailment", "2": "neutral"},
            "files": {"config.json": _hash(nli_config)},
        },
    }
    manifest_path = root / "manifest.json"
    _write(manifest_path, json.dumps(manifest).encode())
    settings = SimpleNamespace(
        embedding_model="fixture/embedding",
        embedding_model_revision=embedding_revision,
        embedding_model_path=str(embedding.resolve()),
        embedding_dimension=384,
        nli_model="fixture/nli",
        nli_model_revision=nli_revision,
        nli_model_path=str(nli.resolve()),
        kb_retrieval_enabled=False,
    )
    monkeypatch.setattr(offline_artifacts, "PROJECT_ROOT", root)
    return root, manifest_path, settings


def test_metadata_only_preflight_accepts_complete_static_fixture(metadata_fixture):
    _, manifest_path, settings = metadata_fixture
    assert offline_model_preflight.run_preflight(settings, manifest_path) == []


def test_metadata_only_preflight_fails_on_hash_mismatch(metadata_fixture):
    root, manifest_path, settings = metadata_fixture
    (root / "backend" / "models" / "intent_classifier.pkl").write_bytes(b"tampered")
    errors = offline_model_preflight.run_preflight(settings, manifest_path)
    assert errors
    assert any("SHA-256 mismatch" in error for error in errors)


def test_metadata_only_preflight_fails_on_missing_snapshot_file(metadata_fixture):
    root, manifest_path, settings = metadata_fixture
    (root / "approved" / "nli" / "nli-revision" / "config.json").unlink()
    errors = offline_model_preflight.run_preflight(settings, manifest_path)
    assert errors
    assert any("missing" in error or "unavailable" in error for error in errors)


def test_metadata_only_preflight_fails_if_retrieval_enabled(metadata_fixture):
    _, manifest_path, settings = metadata_fixture
    settings.kb_retrieval_enabled = True
    errors = offline_model_preflight.run_preflight(settings, manifest_path)
    assert "KB retrieval must remain disabled" in errors


@pytest.mark.parametrize(
    ("attribute", "bad_value", "expected_text"),
    [
        ("embedding_model", "wrong/identity", "identity"),
        ("embedding_model_revision", "wrong-revision", "revision"),
        ("embedding_dimension", 768, "dimension"),
        ("nli_model", "wrong/nli", "identity"),
        ("nli_model_revision", "wrong-revision", "revision"),
    ],
)
def test_metadata_only_preflight_rejects_unapproved_configuration(
    metadata_fixture, attribute, bad_value, expected_text
):
    _, manifest_path, settings = metadata_fixture
    setattr(settings, attribute, bad_value)
    errors = offline_model_preflight.run_preflight(settings, manifest_path)
    assert errors
    assert any(expected_text in error for error in errors)


def test_metadata_only_preflight_rejects_unapproved_existing_path(metadata_fixture, tmp_path):
    _, manifest_path, settings = metadata_fixture
    other_snapshot = tmp_path / "other-snapshot"
    other_snapshot.mkdir()
    settings.nli_model_path = str(other_snapshot.resolve())
    errors = offline_model_preflight.run_preflight(settings, manifest_path)
    assert any("not manifest-approved" in error for error in errors)


def test_preflight_cli_returns_nonzero_on_failure(monkeypatch):
    monkeypatch.setattr(offline_model_preflight, "run_preflight", lambda: ["fixture failure"])
    assert offline_model_preflight.main() == 1


def test_classifier_verification_happens_before_pickle_deserialization(monkeypatch, tmp_path):
    target = _write(tmp_path / "intent_classifier.pkl", b"not a pickle")
    calls = []

    def fail_verification():
        calls.append("verify")
        raise ArtifactIntegrityError("hash mismatch")

    monkeypatch.setattr(classify_module, "verify_classifier_artifacts", fail_verification)
    monkeypatch.setattr(
        classify_module,
        "load_verified_pickle",
        lambda *args: pytest.fail("pickle deserialization must not occur"),
    )
    with pytest.raises(ArtifactIntegrityError, match="hash mismatch"):
        classify_module._load_classifier_artifact(target, "intent")
    assert calls == ["verify"]


def test_classifier_metadata_rejects_incompatible_classes(monkeypatch):
    manifest = {
        "classifiers": {
            "embedding_dimension": 384,
            "intent_classes": ["expected_a", "expected_b"],
            "urgency_classes": ["routine", "soon", "urgent"],
        }
    }
    monkeypatch.setattr(classify_module, "load_artifact_manifest", lambda: manifest)
    model = SimpleNamespace(predict_proba=lambda value: value)
    with pytest.raises(ArtifactIntegrityError, match="classes are incompatible"):
        classify_module._validate_classifier_artifact(
            {"model": model, "classes": ["wrong_a", "wrong_b"]}, "intent"
        )


def test_classifier_metadata_rejects_incompatible_dimension(monkeypatch):
    manifest = {
        "classifiers": {
            "embedding_dimension": 384,
            "intent_classes": ["expected_a", "expected_b"],
            "urgency_classes": ["routine", "soon", "urgent"],
        }
    }
    monkeypatch.setattr(classify_module, "load_artifact_manifest", lambda: manifest)
    model = SimpleNamespace(
        predict_proba=lambda value: value,
        classes_=["expected_a", "expected_b"],
        n_features_in_=768,
    )
    with pytest.raises(ArtifactIntegrityError, match="dimension is incompatible"):
        classify_module._validate_classifier_artifact(
            {"model": model, "classes": ["expected_a", "expected_b"]}, "intent"
        )


def test_classifier_embedder_uses_one_local_only_attempt(monkeypatch, tmp_path):
    calls = []

    class FailingSentenceTransformer:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))
            raise OSError("fixture failure")

    monkeypatch.setattr(classify_module, "_EMBEDDER", None)
    monkeypatch.setattr(classify_module, "verify_model_snapshot", lambda *a, **k: tmp_path)
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(SentenceTransformer=FailingSentenceTransformer),
    )
    with pytest.raises(ArtifactIntegrityError, match="could not be loaded"):
        classify_module.get_embedder()
    assert calls == [(str(tmp_path), {"local_files_only": True})]


def test_nli_loader_uses_one_local_only_attempt(monkeypatch, tmp_path):
    calls = []

    class FailingCrossEncoder:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))
            raise OSError("fixture failure")

    monkeypatch.setattr(validate_module, "_NLI_MODEL", None)
    monkeypatch.setattr(validate_module, "verify_model_snapshot", lambda *a, **k: tmp_path)
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(CrossEncoder=FailingCrossEncoder),
    )
    with pytest.raises(ArtifactIntegrityError, match="could not be loaded"):
        validate_module._get_nli_model()
    assert calls == [(str(tmp_path), {"local_files_only": True})]


@pytest.mark.parametrize(
    "relative_path",
    ["backend/app/pipeline/classify.py", "backend/app/pipeline/validate.py"],
)
def test_model_library_imports_are_lazy(relative_path):
    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / relative_path).read_text(encoding="utf-8"))
    top_level_imports = [
        node
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        and (
            (isinstance(node, ast.ImportFrom) and node.module == "sentence_transformers")
            or (
                isinstance(node, ast.Import)
                and any(alias.name == "sentence_transformers" for alias in node.names)
            )
        )
    ]
    assert top_level_imports == []


def test_thresholds_and_required_classes_are_unchanged():
    assert classify_module.DEFAULT_TAU_INTENT == 0.45
    assert classify_module.REQUIRED_URGENCY_CLASSES == {"routine", "soon", "urgent"}
    assert validate_module.COVERAGE_THRESHOLD == 0.80
    assert validate_module.NLI_PASS_THRESHOLD == 0.15
    assert validate_module.NLI_WARN_THRESHOLD == 0.001
    assert validate_module.CONTRADICTION_CEILING == 0.05
