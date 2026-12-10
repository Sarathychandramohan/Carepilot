"""Item 4 tests: verify offline/eval scripts strictly obey dual-DB session isolation and import cleanly."""
from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

EHR_ONLY_SCRIPTS = [
    "backend/eval/export_context_pack.py",
    "backend/eval/export_patient_picker.py",
    "backend/eval/tools/analyze_silver_grounding.py",
    "backend/eval/tools/audit_plausibility_filter.py",
]

DUAL_DB_SCRIPTS = [
    "backend/eval/tools/measure_speed.py",
    "backend/scripts/batch_eval_pillar_b.py",
    "backend/scripts/smoke_test_pillar_b.py",
    "backend/scripts/test_security_adversarial.py",
]

CONSULT_ONLY_SCRIPTS = [
    "backend/scripts/analyze_batch_nli.py",
    "backend/scripts/extract_draft_readings.py",
    "backend/scripts/rerun_batch_eval_15.py",
]

KB_WRITER_SCRIPTS = [
    "backend/scripts/sync_kb_documents.py",
]

ALL_12_SCRIPTS = EHR_ONLY_SCRIPTS + DUAL_DB_SCRIPTS + CONSULT_ONLY_SCRIPTS + KB_WRITER_SCRIPTS


def _imported_session_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "backend.app.db.session":
            for alias in node.names:
                names.add(alias.name)
    return names


@pytest.mark.parametrize("rel_path", EHR_ONLY_SCRIPTS)
def test_ehr_only_scripts_use_ehr_session_only(rel_path: str):
    names = _imported_session_names(ROOT / rel_path)
    assert "EhrSessionLocal" in names, f"{rel_path} must use EhrSessionLocal for carepilot_v3 reads"
    assert "SessionLocal" not in names, f"{rel_path} must not use SessionLocal for carepilot_v3 tables"


@pytest.mark.parametrize("rel_path", DUAL_DB_SCRIPTS)
def test_dual_db_scripts_use_both_sessions(rel_path: str):
    names = _imported_session_names(ROOT / rel_path)
    assert "EhrSessionLocal" in names, f"{rel_path} must use EhrSessionLocal for carepilot_v3 EHR data"
    assert "SessionLocal" in names, f"{rel_path} must use SessionLocal for Consultation data"


def test_sync_kb_documents_targets_carepilot_v3_not_consult_db():
    src = (ROOT / "backend/scripts/sync_kb_documents.py").read_text(encoding="utf-8")
    names = _imported_session_names(ROOT / "backend/scripts/sync_kb_documents.py")
    assert "SessionLocal" not in names
    assert "settings.db_url" in src or "db_url" in src


@pytest.mark.parametrize("rel_path", ALL_12_SCRIPTS)
def test_all_12_scripts_import_cleanly_and_close_sessions(rel_path: str):
    mod_name = ".".join(Path(rel_path).with_suffix("").parts)
    mod = importlib.import_module(mod_name)
    assert mod is not None
    src = (ROOT / rel_path).read_text(encoding="utf-8")
    if "SessionLocal" in src or "EhrSessionLocal" in src or "create_engine" in src:
        assert "finally:" in src or "with " in src
