"""Regression tests for Tier-2 bugfixes, DB sequence ownership, Compose hardening, and UI-wired endpoints."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.core.auth import Principal, get_current_principal
from backend.app.db.session import SessionLocal
from backend.app.main import app
from backend.app.pipeline.generate import EDIT_WEIGHTS
from backend.app.pipeline.redflag import REDFLAG_CATEGORIES
from backend.eval.metrics.edit_burden import SPEC_EDIT_WEIGHTS

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_edit_burden_weights_unified_across_runtime_and_eval():
    assert set(SPEC_EDIT_WEIGHTS.keys()) == set(EDIT_WEIGHTS.keys())
    for category, weight in EDIT_WEIGHTS.items():
        assert SPEC_EDIT_WEIGHTS[category] == float(weight)


def test_redflag_category_count_and_manifest_sha256_in_sync():
    redflag_path = PROJECT_ROOT / "backend" / "app" / "pipeline" / "redflag.py"
    manifest_path = PROJECT_ROOT / "data" / "manifests" / "redflag_eval_report.json"

    assert len(REDFLAG_CATEGORIES) == 14
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual_sha = hashlib.sha256(redflag_path.read_bytes()).hexdigest()
    assert manifest["redflag_code_sha256"] == actual_sha
    assert manifest["positive_recall"] == 1.0


def test_docker_compose_has_no_literal_minio_dev_password_fallback():
    compose_text = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "carepilotminio123" not in compose_text
    assert "carepilotminio" not in compose_text


def test_consultations_users_id_has_autoincrement_sequence():
    with SessionLocal() as db:
        default_expr = db.execute(
            text(
                "SELECT column_default FROM information_schema.columns "
                "WHERE table_name='users' AND column_name='id'"
            )
        ).scalar()
        assert default_expr is not None
        assert "nextval" in str(default_expr)


def test_clinician_governance_and_fhir_endpoints_smoke():
    clinician = Principal(
        user_id=1001,
        username="dr_chen",
        role="doctor",
        patient_id=None,
        full_name="Dr. Chen",
    )
    app.dependency_overrides[get_current_principal] = lambda: clinician
    try:
        client = TestClient(app)
        fresh = client.get("/api/kb/freshness")
        assert fresh.status_code == 200
        assert "total_tracked_documents" in fresh.json()

        guides = client.get("/api/kb/guidelines")
        assert guides.status_code == 200
        assert isinstance(guides.json().get("documents"), list)

        cal = client.get("/api/analytics/nli-calibration")
        assert cal.status_code == 200
        assert "active_thresholds" in cal.json()

        fhir = client.get("/api/ehr/fhir/status")
        assert fhir.status_code == 200
        assert "ehr_data_source" in fhir.json()
    finally:
        app.dependency_overrides.clear()
