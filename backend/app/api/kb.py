"""
D:\\CarePilotAI\\backend\\app\\api\\kb.py

Clinician-accessible medical knowledge base citation provenance endpoints
backed by PostgreSQL kb_documents & kb_snapshots.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.app.core.auth import Principal, require_clinician
from backend.app.db.models_v3 import KBDocument, KBSnapshot
from backend.app.db.session import get_ehr_db
from backend.app.pipeline.kb_freshness import audit_kb_freshness, load_guidelines_manifest

router = APIRouter(prefix="/api/kb", tags=["Medical Knowledge Base Citations"])


@router.get("/stats", response_model=dict)
def get_kb_stats(
    db: Session = Depends(get_ehr_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Return active KB snapshot metadata and per-source citation counts."""
    snap = db.query(KBSnapshot).order_by(KBSnapshot.created_at.desc()).first()
    source_counts = (
        db.query(KBDocument.source_name, func.count(KBDocument.doc_id))
        .group_by(KBDocument.source_name)
        .order_by(func.count(KBDocument.doc_id).desc())
        .all()
    )
    return {
        "snapshot_id": snap.snapshot_id if snap else "v5",
        "chroma_collection": snap.chroma_collection if snap else "carepilot_kb_v5",
        "embedding_model": snap.embedding_model if snap else "BAAI/bge-small-en-v1.5",
        "frozen": bool(snap.frozen) if snap else True,
        "total_documents": sum(int(c) for _, c in source_counts),
        "total_chunks": int(snap.chunk_count) if snap else 0,
        "by_source": [{"source": s, "count": int(c)} for s, c in source_counts],
    }


@router.get("/documents", response_model=list[dict])
def list_kb_documents(
    search: Optional[str] = Query(None, description="Search title, doc_id, or topic"),
    source: Optional[str] = Query(None, description="Filter by source_name"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_ehr_db),
    _principal: Principal = Depends(require_clinician),
) -> list[dict]:
    """List curated medical KB documents and citation metadata."""
    q = db.query(KBDocument)
    if search:
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                KBDocument.title.ilike(term),
                KBDocument.doc_id.ilike(term),
                KBDocument.topic.ilike(term),
            )
        )
    if source:
        q = q.filter(KBDocument.source_name == source.strip())

    rows = q.order_by(KBDocument.doc_id.asc()).offset(offset).limit(limit).all()
    return [
        {
            "doc_id": r.doc_id,
            "title": r.title,
            "source_name": r.source_name,
            "source_url": r.source_url,
            "license": r.license,
            "commercial_use_restricted": bool(r.commercial_use_restricted),
            "topic": r.topic,
            "snapshot_id": r.snapshot_id,
            "chunk_count": r.chunk_count,
            "sha256": r.sha256,
            "retrieved_at": str(r.retrieved_at),
        }
        for r in rows
    ]


@router.get("/documents/{doc_id}", response_model=dict)
def get_kb_document(
    doc_id: str,
    db: Session = Depends(get_ehr_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Retrieve full provenance for one curated KB document."""
    row = db.query(KBDocument).filter(KBDocument.doc_id == doc_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="KB document not found")
    return {
        "doc_id": row.doc_id,
        "title": row.title,
        "source_name": row.source_name,
        "source_url": row.source_url,
        "license": row.license,
        "commercial_use_restricted": bool(row.commercial_use_restricted),
        "topic": row.topic,
        "snapshot_id": row.snapshot_id,
        "chunk_count": row.chunk_count,
        "sha256": row.sha256,
        "retrieved_at": str(row.retrieved_at),
    }


@router.get("/freshness", response_model=dict)
def get_kb_freshness_report(
    db: Session = Depends(get_ehr_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Return automated corpus freshness SLA report across guidelines and KB documents."""
    return audit_kb_freshness(db)


@router.get("/guidelines", response_model=dict)
def list_clinical_guidelines(
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Return dated clinical practice guidelines manifest (ADA, ACC/AHA, KDIGO)."""
    return load_guidelines_manifest()
