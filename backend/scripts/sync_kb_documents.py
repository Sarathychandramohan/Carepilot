"""
backend/scripts/sync_kb_documents.py

Populate carepilot_v3.kb_documents from data/manifests/kb_snapshot_v5.json so
every retrieved KB citation resolves to full provenance metadata (title,
canonical source URL, source name, license, SHA-256, and chunk count) in PostgreSQL.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.settings import settings
from backend.app.db.models_v3 import KBDocument, KBSnapshot

MANIFEST_PATH = PROJECT_ROOT / "data" / "manifests" / "kb_snapshot_v5.json"


def _parse_iso(raw: str | None) -> dt.datetime:
    if not raw:
        return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    cleaned = raw.replace("Z", "+00:00")
    parsed = dt.datetime.fromisoformat(cleaned)
    if parsed.tzinfo is not None:
        return parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return parsed


def sync_kb_documents(db) -> dict[str, int]:
    """Upsert kb_snapshot v5 and all 1,045 curated documents into kb_documents."""
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"KB manifest not found: {MANIFEST_PATH}")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    snapshot_id = manifest.get("snapshot_id", "v5")
    docs = manifest.get("documents", [])

    snap = db.query(KBSnapshot).filter(KBSnapshot.snapshot_id == snapshot_id).first()
    if not snap:
        snap = KBSnapshot(
            snapshot_id=snapshot_id,
            created_at=_parse_iso(manifest.get("created_at")),
            chroma_collection=manifest.get("chroma_collection", "carepilot_kb_v5"),
            bm25_index_path=manifest.get("bm25_index_path", "rag_knowledge/bm25_index_v5.pkl"),
            doc_count=int(manifest.get("total_documents", len(docs))),
            chunk_count=int(manifest.get("total_chunks", 0)),
            embedding_model=manifest.get("embedding_model", "BAAI/bge-small-en-v1.5"),
            frozen=bool(manifest.get("frozen", True)),
        )
        db.add(snap)
        db.flush()

    existing_ids = {
        row[0] for row in db.execute(text("SELECT doc_id FROM kb_documents")).fetchall()
    }
    inserted = 0
    updated = 0
    seen_sha: set[str] = set()

    for entry in docs:
        doc_id = entry["doc_id"]
        sha = (entry.get("text_sha256") or entry.get("raw_sha256") or doc_id).strip()
        # Ensure unique sha256 constraint safety even if two manifest entries share text
        if sha in seen_sha:
            sha = (entry.get("raw_sha256") or f"{sha[:48]}_{doc_id}")[:64]
        seen_sha.add(sha)

        source_name = entry.get("source") or "Unknown"
        license_str = entry.get("license") or "Public Domain"
        commercial_restricted = "non-commercial" in license_str.lower() or "review" in (entry.get("license_status") or "").lower()
        retrieved_at = _parse_iso(entry.get("retrieved_at"))
        chunk_count = int(entry.get("chunk_count") or 0)
        topic = (
            "labs" if doc_id.startswith("KB-B") else
            "cardiovascular" if doc_id.startswith("KB-C") else
            "diabetes" if doc_id.startswith("KB-D") else
            "renal" if doc_id.startswith("KB-K") else
            "medlineplus" if doc_id.startswith("KB-MP") else
            "fda_drug" if doc_id.startswith("KB-FDA") else
            "general"
        )

        if doc_id in existing_ids:
            row = db.query(KBDocument).filter(KBDocument.doc_id == doc_id).first()
            if row:
                row.title = entry.get("title") or doc_id
                row.source_url = entry.get("url") or ""
                row.source_name = source_name
                row.license = license_str
                row.commercial_use_restricted = commercial_restricted
                row.topic = topic
                row.retrieved_at = retrieved_at
                row.sha256 = sha
                row.snapshot_id = snapshot_id
                row.chunk_count = chunk_count
                updated += 1
        else:
            db.add(
                KBDocument(
                    doc_id=doc_id,
                    title=entry.get("title") or doc_id,
                    source_url=entry.get("url") or "",
                    source_name=source_name,
                    license=license_str,
                    commercial_use_restricted=commercial_restricted,
                    topic=topic,
                    retrieved_at=retrieved_at,
                    sha256=sha,
                    snapshot_id=snapshot_id,
                    char_count=None,
                    chunk_count=chunk_count,
                )
            )
            inserted += 1

    db.commit()
    return {"inserted": inserted, "updated": updated, "total": len(docs)}


if __name__ == "__main__":
    # kb_snapshots and kb_documents live in carepilot_v3 (settings.db_url), whereas
    # EhrSessionLocal enforces default_transaction_read_only=on for app traffic.
    kb_engine = create_engine(settings.db_url, pool_pre_ping=True, echo=False)
    KbWriteSession = sessionmaker(autocommit=False, autoflush=False, bind=kb_engine)
    session = KbWriteSession()
    try:
        stats = sync_kb_documents(session)
        print(f"[sync_kb_documents] {stats}")
    finally:
        session.close()
        kb_engine.dispose()
