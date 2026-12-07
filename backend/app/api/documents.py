"""
D:\\CarePilotAI\\backend\\app\\api\\documents.py

Authorized patient document upload, listing, and download endpoints.
"""
from __future__ import annotations

import base64
import datetime
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.core.auth import Principal, authorize_patient, get_current_principal
from backend.app.core.rate_limit import rate_limit
from backend.app.db.models_v3 import PatientDocument
from backend.app.db.session import get_db

router = APIRouter(prefix="/api/patient", tags=["Patient Documents"])

PROJECT_ROOT = Path(__file__).resolve().parents[3]
UPLOAD_ROOT = (PROJECT_ROOT / "data" / "uploads").resolve()
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_EXTENSIONS = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".txt", ".csv"})
ALLOWED_CATEGORIES = frozenset({"lab_report", "prescription", "imaging", "insurance", "other"})


class DocumentUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", max_length=120)
    category: str = Field(default="other", max_length=50)
    content_base64: str = Field(..., min_length=1)


class DocumentOut(BaseModel):
    id: str
    patientId: str
    filename: str
    contentType: str
    category: str
    sizeBytes: int
    createdAt: str


def _iso_utc(dt: object) -> str:
    if isinstance(dt, datetime.datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    return str(dt)


def _to_out(row: PatientDocument) -> DocumentOut:
    return DocumentOut(
        id=row.id,
        patientId=row.patient_id,
        filename=row.filename,
        contentType=row.content_type,
        category=row.category,
        sizeBytes=row.size_bytes,
        createdAt=_iso_utc(row.created_at),
    )


@router.get("/{patient_id}/documents", response_model=list[DocumentOut])
def list_patient_documents(
    patient_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> list[DocumentOut]:
    authorize_patient(principal, patient_id)
    rows = (
        db.query(PatientDocument)
        .filter(PatientDocument.patient_id == patient_id)
        .order_by(PatientDocument.created_at.desc())
        .all()
    )
    return [_to_out(r) for r in rows]


@router.post(
    "/{patient_id}/documents",
    response_model=DocumentOut,
    status_code=201,
    dependencies=[Depends(rate_limit("document_upload", 10, 60))],
)
def upload_patient_document(
    patient_id: str,
    req: DocumentUploadRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> DocumentOut:
    authorize_patient(principal, patient_id)

    safe_name = Path(req.filename.strip()).name
    if not safe_name or safe_name in (".", ".."):
        raise HTTPException(status_code=422, detail="Invalid filename")

    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    category = req.category.strip().lower()
    if category not in ALLOWED_CATEGORIES:
        category = "other"

    try:
        raw_bytes = base64.b64decode(req.content_base64, validate=True)
    except Exception:
        raise HTTPException(status_code=422, detail="Invalid base64 document payload")

    if not raw_bytes:
        raise HTTPException(status_code=422, detail="Document cannot be empty")
    if len(raw_bytes) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Document exceeds 10 MB limit")

    doc_id = str(uuid.uuid4())
    patient_dir = (UPLOAD_ROOT / Path(patient_id).name).resolve()
    patient_dir.relative_to(UPLOAD_ROOT)
    patient_dir.mkdir(parents=True, exist_ok=True)

    disk_path = (patient_dir / f"{doc_id}{ext}").resolve()
    disk_path.relative_to(patient_dir)
    disk_path.write_bytes(raw_bytes)

    row = PatientDocument(
        id=doc_id,
        patient_id=patient_id,
        uploaded_by_user_id=principal.user_id,
        filename=safe_name,
        content_type=req.content_type.strip() or "application/octet-stream",
        category=category,
        size_bytes=len(raw_bytes),
        storage_path=str(disk_path),
        created_at=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_out(row)


@router.get("/{patient_id}/documents/{document_id}/download")
def download_patient_document(
    patient_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
):
    authorize_patient(principal, patient_id)
    row = (
        db.query(PatientDocument)
        .filter(PatientDocument.id == document_id, PatientDocument.patient_id == patient_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")

    disk_path = Path(row.storage_path).resolve()
    try:
        disk_path.relative_to(UPLOAD_ROOT)
    except ValueError:
        raise HTTPException(status_code=403, detail="Invalid document storage path")

    if not disk_path.is_file():
        raise HTTPException(status_code=404, detail="Document file is missing from storage")

    return FileResponse(
        path=str(disk_path),
        media_type=row.content_type,
        filename=row.filename,
    )
