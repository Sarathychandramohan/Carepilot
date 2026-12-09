"""
Tests for Priority 0.4 Environment-Portable Model/Index/Upload Paths and Container Config.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from backend.app.core import offline_artifacts
from backend.app.core.offline_artifacts import ArtifactIntegrityError, verify_model_snapshot
from backend.app.core.settings import Settings


def test_settings_have_no_hardcoded_user_home_or_drive_paths():
    settings_src = (Path(__file__).resolve().parents[1] / "app" / "core" / "settings.py").read_text(encoding="utf-8")
    assert "SARATHY" not in settings_src
    assert "D:/CarePilotAI" not in settings_src
    assert "C:/Users/" not in settings_src


def test_model_cache_dir_env_overrides_snapshot_locations(monkeypatch, tmp_path):
    cache_dir = tmp_path / "container_hf_cache"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache_dir))
    cfg = Settings(_env_file=None)
    assert cache_dir.as_posix() in cfg.embedding_model_path
    assert cache_dir.as_posix() in cfg.nli_model_path
    assert cfg.embedding_model_path.endswith(cfg.embedding_model_revision)
    assert cfg.nli_model_path.endswith(cfg.nli_model_revision)


def test_portable_model_snapshot_still_enforces_sha256_hashes(tmp_path):
    snapshot_rev = "portable-rev-123"
    mounted_dir = tmp_path / "mounted" / snapshot_rev
    mounted_dir.mkdir(parents=True)
    cfg_bytes = json.dumps({"hidden_size": 384}).encode("utf-8")
    pool_dir = mounted_dir / "1_Pooling"
    pool_dir.mkdir()
    pool_bytes = json.dumps({"word_embedding_dimension": 384}).encode("utf-8")
    (mounted_dir / "config.json").write_bytes(cfg_bytes)
    (pool_dir / "config.json").write_bytes(pool_bytes)

    manifest = {
        "manifest_version": "1.0.0",
        "embedding": {
            "identity": "BAAI/bge-small-en-v1.5",
            "revision": snapshot_rev,
            "dimension": 384,
            "approved_path": "C:/Users/OTHER_HOST/.cache/hub/models--BAAI--bge-small-en-v1.5/snapshots/" + snapshot_rev,
            "files": {
                "config.json": hashlib.sha256(cfg_bytes).hexdigest(),
                "1_Pooling/config.json": hashlib.sha256(pool_bytes).hexdigest(),
            },
        },
    }

    # Without allow_portable, mismatched host approved_path fails closed
    with pytest.raises(ArtifactIntegrityError):
        verify_model_snapshot(
            "embedding",
            configured_path=str(mounted_dir),
            configured_identity="BAAI/bge-small-en-v1.5",
            configured_revision=snapshot_rev,
            configured_dimension=384,
            manifest=manifest,
            allow_portable=False,
        )

    # With allow_portable=True, mounted path passes ONLY if revision & all SHA-256 hashes match
    resolved = verify_model_snapshot(
        "embedding",
        configured_path=str(mounted_dir),
        configured_identity="BAAI/bge-small-en-v1.5",
        configured_revision=snapshot_rev,
        configured_dimension=384,
        manifest=manifest,
        allow_portable=True,
    )
    assert resolved == mounted_dir.resolve()

    # Tampered file inside portable container mount still fails closed
    (mounted_dir / "config.json").write_bytes(b'{"hidden_size": 999}')
    with pytest.raises(ArtifactIntegrityError, match="SHA-256 mismatch"):
        verify_model_snapshot(
            "embedding",
            configured_path=str(mounted_dir),
            configured_identity="BAAI/bge-small-en-v1.5",
            configured_revision=snapshot_rev,
            configured_dimension=384,
            manifest=manifest,
            allow_portable=True,
        )


def test_container_files_exist_and_reference_expected_entrypoints():
    root = Path(__file__).resolve().parents[2]
    assert (root / "Dockerfile.backend").is_file()
    assert (root / "docker-compose.yml").is_file()
    assert (root / ".dockerignore").is_file()
    assert (root / "doctor-dashboard" / "Dockerfile").is_file()
    assert (root / "doctor-dashboard" / "nginx.conf").is_file()
    assert (root / "patient-app" / "Dockerfile").is_file()
    assert (root / "patient-app" / "nginx.conf").is_file()

    compose_text = (root / "docker-compose.yml").read_text(encoding="utf-8")
    for expected in ("alembic", "backend.app.worker", "redis:", "postgres:", "doctor-dashboard:", "patient-app:"):
        assert expected in compose_text
