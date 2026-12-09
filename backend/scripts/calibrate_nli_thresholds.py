"""
CLI script for Priority 1.1: Formal Calibration of NLI Thresholds.

Usage:
  python -m backend.scripts.calibrate_nli_thresholds --source db
  python -m backend.scripts.calibrate_nli_thresholds --gold-file data/annotation/nli_gold.csv
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.app.core.settings import settings
from backend.app.db.session import SessionLocal
from backend.app.pipeline.calibrate_nli import (
    calibrate_thresholds,
    load_clinician_reviewed_samples_from_db,
    load_gold_samples_from_file,
    write_calibration_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Calibrate NLI validation thresholds.")
    parser.add_argument("--source", choices=["db", "file"], default="db")
    parser.add_argument("--gold-file", default="", help="Double-annotated CSV or JSONL gold dataset")
    parser.add_argument("--output", default=settings.nli_calibration_manifest_path)
    parser.add_argument("--min-samples", type=int, default=settings.nli_calibration_min_samples)
    parser.add_argument("--min-kappa", type=float, default=settings.nli_calibration_min_kappa)
    parser.add_argument("--allow-provisional", action="store_true")
    args = parser.parse_args()

    if args.source == "file" or args.gold_file:
        if not args.gold_file:
            print("Error: --gold-file is required when --source file", file=sys.stderr)
            return 2
        samples = load_gold_samples_from_file(Path(args.gold_file))
    else:
        db = SessionLocal()
        try:
            samples = load_clinician_reviewed_samples_from_db(db)
        finally:
            db.close()

    report = calibrate_thresholds(
        samples,
        coverage_threshold=settings.faithfulness_threshold,
        current_pass=settings.nli_pass_threshold,
        current_warn=settings.nli_warn_threshold,
        current_contradiction_ceiling=settings.contradiction_ceiling,
        min_samples=args.min_samples,
        min_kappa=args.min_kappa,
        allow_provisional=args.allow_provisional,
    )
    out = write_calibration_manifest(report, Path(args.output))
    print(json.dumps({"manifest_path": str(out), **report}, indent=2))
    return 0 if report["gate_passed"] or args.allow_provisional else 1


if __name__ == "__main__":
    raise SystemExit(main())
