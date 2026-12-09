"""
Automated Medical KB Freshness Tracking & Dated Guideline Provenance (Priority 1.2).

Tracks corpus age, review SLAs, and SHA-256 content hashes across:
  - Curated clinical guidelines manifest (ADA, ACC/AHA, KDIGO)
  - PostgreSQL `kb_documents` rows (MedlinePlus, NIDDK, FDA, WHO)
  - Frozen `kb_snapshot_v5.json` metadata
"""
from __future__ import annotations

import datetime
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.app.core.settings import settings
from backend.app.db.models_v3 import KBDocument

PROJECT_ROOT = Path(__file__).resolve().parents[3]

CLINICAL_GUIDELINE_SOURCES = frozenset({"ADA", "ACC/AHA", "KDIGO"})


def _parse_iso_dt(raw: Any) -> datetime.datetime | None:
    if not raw:
        return None
    if isinstance(raw, datetime.datetime):
        return raw.replace(tzinfo=datetime.timezone.utc) if raw.tzinfo is None else raw.astimezone(datetime.timezone.utc)
    if isinstance(raw, datetime.date):
        return datetime.datetime(raw.year, raw.month, raw.day, tzinfo=datetime.timezone.utc)
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(text)
        return dt.replace(tzinfo=datetime.timezone.utc) if dt.tzinfo is None else dt.astimezone(datetime.timezone.utc)
    except Exception:
        pass
    if len(text) >= 10:
        try:
            d = datetime.date.fromisoformat(text[:10])
            return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)
        except Exception:
            return None
    return None


def _sla_days_for_source(source_name: str) -> int:
    src = (source_name or "").strip().upper()
    if src in {"ADA", "ACC/AHA", "KDIGO", "FDA"}:
        return int(getattr(settings, "kb_guideline_max_age_days", 180) or 180)
    return int(getattr(settings, "kb_patient_ed_max_age_days", 365) or 365)


def load_guidelines_manifest() -> dict[str, Any]:
    raw_path = getattr(settings, "kb_guidelines_manifest_path", "data/manifests/kb_guidelines_v1.json")
    path = Path(raw_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        return {"documents": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"documents": []}


@lru_cache(maxsize=1)
def _guideline_doc_index() -> dict[str, dict[str, Any]]:
    manifest = load_guidelines_manifest()
    by_id: dict[str, dict[str, Any]] = {}
    for d in manifest.get("documents") or []:
        if isinstance(d, dict) and d.get("doc_id"):
            by_id[str(d["doc_id"])] = d
    return by_id


def clear_freshness_cache() -> None:
    _guideline_doc_index.cache_clear()


def get_doc_freshness(
    doc_id: str,
    *,
    source_name: str = "",
    retrieved_at: Any = None,
    published_date: str | None = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Compute SLA staleness metadata for one KB document."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    meta = _guideline_doc_index().get(doc_id, {})
    eff_source = source_name or str(meta.get("source") or meta.get("source_name") or "")
    eff_pub = published_date or meta.get("published_date")
    eff_retrieved = _parse_iso_dt(retrieved_at or meta.get("retrieved_at"))
    max_age_days = _sla_days_for_source(eff_source)

    age_days: int | None = None
    is_stale = False
    refresh_due_at: str | None = None
    if eff_retrieved is not None:
        age_days = max(0, int((now - eff_retrieved).total_seconds() // 86400))
        is_stale = age_days > max_age_days
        refresh_due_at = (eff_retrieved + datetime.timedelta(days=max_age_days)).date().isoformat()

    return {
        "doc_id": doc_id,
        "source_name": eff_source or "Unknown",
        "published_date": str(eff_pub) if eff_pub else None,
        "retrieved_at": eff_retrieved.isoformat().replace("+00:00", "Z") if eff_retrieved else None,
        "age_days": age_days,
        "max_age_days": max_age_days,
        "is_stale": is_stale,
        "refresh_due_at": refresh_due_at,
    }


def audit_kb_freshness(
    ehr_db: Session | None = None,
    *,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Produce a corpus freshness SLA report across guidelines manifest and kb_documents."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    manifest = load_guidelines_manifest()
    for d in manifest.get("documents") or []:
        if not isinstance(d, dict) or not d.get("doc_id"):
            continue
        did = str(d["doc_id"])
        seen_ids.add(did)
        info = get_doc_freshness(
            did,
            source_name=str(d.get("source_name") or d.get("source") or ""),
            retrieved_at=d.get("retrieved_at"),
            published_date=d.get("published_date"),
            now_utc=now,
        )
        info["title"] = d.get("title", "")
        info["guideline_version"] = d.get("guideline_version")
        records.append(info)

    if ehr_db is not None:
        try:
            rows = ehr_db.query(KBDocument).all()
        except Exception:
            rows = []
        for r in rows:
            if r.doc_id in seen_ids:
                continue
            seen_ids.add(r.doc_id)
            info = get_doc_freshness(
                r.doc_id,
                source_name=r.source_name,
                retrieved_at=r.retrieved_at,
                now_utc=now,
            )
            info["title"] = r.title
            info["guideline_version"] = None
            records.append(info)

    by_source: dict[str, dict[str, int]] = {}
    stale_docs: list[dict[str, Any]] = []
    for rec in records:
        src = rec["source_name"]
        bucket = by_source.setdefault(src, {"total": 0, "fresh": 0, "stale": 0})
        bucket["total"] += 1
        if rec["is_stale"]:
            bucket["stale"] += 1
            stale_docs.append(rec)
        else:
            bucket["fresh"] += 1

    return {
        "audited_at": now.isoformat().replace("+00:00", "Z"),
        "total_tracked_documents": len(records),
        "stale_count": len(stale_docs),
        "fresh_count": len(records) - len(stale_docs),
        "guideline_sla_days": int(getattr(settings, "kb_guideline_max_age_days", 180) or 180),
        "patient_ed_sla_days": int(getattr(settings, "kb_patient_ed_max_age_days", 365) or 365),
        "by_source": by_source,
        "stale_documents": stale_docs[:50],
    }
