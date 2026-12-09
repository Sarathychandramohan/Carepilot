"""
Automated Medical KB Freshness Audit CLI (Priority 1.2).

Exit code 0 when all tracked documents are within SLA, or non-zero when --fail-on-stale is set.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.app.db.session import EhrSessionLocal
from backend.app.pipeline.kb_freshness import PROJECT_ROOT, audit_kb_freshness


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit CarePilot medical KB corpus freshness.")
    parser.add_argument(
        "--output",
        default="data/manifests/kb_freshness_report.json",
        help="Output report path",
    )
    parser.add_argument("--fail-on-stale", action="store_true")
    args = parser.parse_args()

    ehr_db = EhrSessionLocal()
    try:
        report = audit_kb_freshness(ehr_db)
    finally:
        ehr_db.close()

    out = Path(args.output)
    if not out.is_absolute():
        out = PROJECT_ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))

    if args.fail_on_stale and report["stale_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
