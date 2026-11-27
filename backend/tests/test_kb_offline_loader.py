"""Focused offline KB-loader governance tests.

These tests never initialize Chroma, deserialize BM25, connect to PostgreSQL,
load a real embedding model, or perform network access.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.core.settings import settings
from backend.app.pipeline import retrieve_kb as retrieve_module


@pytest.fixture(autouse=True)
def _reset_embedder(monkeypatch):
    monkeypatch.setattr(retrieve_module, "_EMBEDDER", None)
    monkeypatch.setattr(settings, "embedding_dimension", 384)


def _install_fake_sentence_transformers(monkeypatch, constructor):
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(SentenceTransformer=constructor),
    )


def test_valid_local_snapshot_loads_once_with_local_files_only(monkeypatch, tmp_path):
    calls = []

    class FakeModel:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))

        def get_sentence_embedding_dimension(self):
            return 384

    _install_fake_sentence_transformers(monkeypatch, FakeModel)
    monkeypatch.setattr(settings, "embedding_model_path", str(tmp_path.resolve()))

    first = retrieve_module._get_embedder()
    second = retrieve_module._get_embedder()

    assert first is second
    assert calls == [(str(tmp_path.resolve()), {"local_files_only": True})]


def test_unconfigured_local_snapshot_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "embedding_model_path", "")

    with pytest.raises(RuntimeError, match="snapshot is not configured"):
        retrieve_module._get_embedder()


def test_missing_local_snapshot_fails_before_constructor(monkeypatch, tmp_path):
    calls = []

    def fake_constructor(*args, **kwargs):
        calls.append((args, kwargs))

    _install_fake_sentence_transformers(monkeypatch, fake_constructor)
    missing = tmp_path / "not-present"
    monkeypatch.setattr(settings, "embedding_model_path", str(missing.resolve()))

    with pytest.raises(RuntimeError, match="snapshot is unavailable") as exc:
        retrieve_module._get_embedder()

    assert calls == []
    assert str(missing) not in str(exc.value)


def test_loader_failure_never_retries_without_local_only(monkeypatch, tmp_path):
    calls = []

    def failing_constructor(path, **kwargs):
        calls.append((path, kwargs))
        raise OSError("internal loader detail")

    _install_fake_sentence_transformers(monkeypatch, failing_constructor)
    monkeypatch.setattr(settings, "embedding_model_path", str(tmp_path.resolve()))

    with pytest.raises(RuntimeError, match="could not be loaded") as exc:
        retrieve_module._get_embedder()

    assert calls == [(str(tmp_path.resolve()), {"local_files_only": True})]
    assert exc.value.__cause__ is None


def test_incompatible_embedding_dimension_fails_closed(monkeypatch, tmp_path):
    class WrongDimensionModel:
        def __init__(self, path, **kwargs):
            assert kwargs == {"local_files_only": True}

        def get_sentence_embedding_dimension(self):
            return 768

    _install_fake_sentence_transformers(monkeypatch, WrongDimensionModel)
    monkeypatch.setattr(settings, "embedding_model_path", str(tmp_path.resolve()))

    with pytest.raises(RuntimeError, match="dimension is incompatible"):
        retrieve_module._get_embedder()

    assert retrieve_module._EMBEDDER is None


def test_kb_retrieval_gate_remains_disabled():
    from backend.app.core.settings import Settings
    assert Settings(_env_file=None).kb_retrieval_enabled is False


def test_frozen_kb_evidence_remains_byte_identical():
    root = Path(__file__).resolve().parents[2]
    expected = {
        "data/manifests/kb_snapshot_v5.json": "04227833c5699492261d04a15ac2c5de652f7914a992caf29d2223a92bb31683",
        "docs/eval_manifest.json": "4583f985a899ccf6cd957314ceee717d06561dcac82a9317c697b3853f8db9f4",
        "data/manifests/pillar_a_final_manifest.json": "d77f1d310f960ae32fb1e0e0d28e951be22ee935db69825fe9c298aa2a4dd4ad",
        "docs/PILLAR_C_DECISIONS.md": "b8cab791ca2b039267d2a7504c818f74fce003fc3df2952b9345480a36e5252d",
    }
    for relative_path, expected_hash in expected.items():
        actual = hashlib.sha256((root / relative_path).read_bytes()).hexdigest()
        assert actual == expected_hash, relative_path
