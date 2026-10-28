"""
D:\\CarePilotAI\\backend\\scripts\\export_annotation_template.py

Exports 150 candidate queries to a clean CSV template for human annotation.
Two independent human annotators will each fill out a separate copy of this template.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HISTORICAL_ARCHIVE_PATH = (
    PROJECT_ROOT / "data" / "queries" / "archive" / "gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"
)
EXPECTED_HISTORICAL_SHA256 = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"


def get_verified_historical_candidate_path(archive_path: Path = HISTORICAL_ARCHIVE_PATH) -> Path:
    """Fail-closed loader verifying the historical unadjudicated candidate archive exists and matches its expected SHA-256."""
    if not archive_path.exists():
        raise FileNotFoundError(f"Required historical candidate archive not found: {archive_path}")
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if digest != EXPECTED_HISTORICAL_SHA256:
        raise ValueError(
            f"Historical archive digest mismatch: expected {EXPECTED_HISTORICAL_SHA256}, got {digest}"
        )
    return archive_path


OUTPUT_CSV_PATH = PROJECT_ROOT / "data" / "queries" / "annotation_template_150.csv"


def export_template(count: int = 150):
    OUTPUT_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)

    archive_file = get_verified_historical_candidate_path()
    queries = []
    with open(archive_file, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                queries.append(json.loads(line))

    # Take first `count` queries
    selected = queries[:count] if len(queries) >= count else queries

    fieldnames = [
        "query_id",
        "query_text",
        "annotator_id",
        "intent_label",
        "urgency_label",
        "needs_patient_ehr",
        "is_in_scope",
        "comments",
    ]

    with open(OUTPUT_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for q in selected:
            writer.writerow({
                "query_id": q["query_id"],
                "query_text": q["query_text"],
                "annotator_id": "",
                "intent_label": "",          # Choices: symptom_report, medication_query, lab_result_query, followup_appointment, general_health_info, unsupported
                "urgency_label": "",         # Choices: routine, soon, urgent
                "needs_patient_ehr": "",     # Choices: true, false
                "is_in_scope": "",           # Choices: true, false
                "comments": "",
            })

    print(f"[OK] Exported {len(selected)} query annotation templates to: {OUTPUT_CSV_PATH}")
    print("  Instructions: Copy this file for Annotator A and Annotator B to independently fill.")


if __name__ == "__main__":
    export_template(150)
