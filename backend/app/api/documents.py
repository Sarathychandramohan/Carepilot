"""
D:\\CarePilotAI\\backend\\app\\api\\documents.py

Authorized patient document upload, listing, and download endpoints.
"""
from __future__ import annotations

import logging
import base64
import datetime
import hashlib
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.core.auth import Principal, authorize_patient, get_current_principal
from backend.app.core.malware_scan import (
    MalwareDetectedError,
    MalwareScannerUnavailableError,
    _validate_file_signature,
    scan_document_bytes,
)
from backend.app.core.object_storage import (
    delete_document_object,
    generate_presigned_download_url,
    load_document_bytes,
    store_document_bytes,
)
from backend.app.core.rate_limit import rate_limit
from backend.app.core.settings import settings
from backend.app.db.models_v3 import PatientDocument
from backend.app.db.session import get_db
from backend.app.pipeline.extract_document import extract_document_text

router = APIRouter(prefix="/api/patient", tags=["Patient Documents"])
logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _get_upload_root() -> Path:
    configured = Path(settings.upload_dir) if getattr(settings, "upload_dir", "") else (PROJECT_ROOT / "data" / "uploads")
    if not configured.is_absolute():
        configured = PROJECT_ROOT / configured
    return configured.resolve()
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024  # 10 MB
CANONICAL_MIME_BY_EXT: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".txt": "text/plain",
    ".csv": "text/csv",
}
ALLOWED_EXTENSIONS = frozenset(CANONICAL_MIME_BY_EXT.keys())
ALLOWED_CATEGORIES = frozenset({"lab_report", "prescription", "imaging", "insurance", "other"})


def _canonical_mime_for_filename(filename: str) -> str:
    ext = Path((filename or "").strip()).suffix.lower()
    return CANONICAL_MIME_BY_EXT.get(ext, "application/octet-stream")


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
    storageBackend: str = "local"
    sha256Checksum: str | None = None
    scanStatus: str = "clean"
    extractionStatus: str = "pending"
    hasExtractedText: bool = False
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
        storageBackend=getattr(row, "storage_backend", None) or "local",
        sha256Checksum=getattr(row, "sha256_checksum", None),
        scanStatus=getattr(row, "scan_status", None) or "clean",
        extractionStatus=getattr(row, "extraction_status", None) or "pending",
        hasExtractedText=bool(getattr(row, "extracted_text", None)),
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

    try:
        # Always enforce extension/magic-byte agreement regardless of MALWARE_SCAN_MODE
        _validate_file_signature(raw_bytes, ext)
        scan = scan_document_bytes(raw_bytes, ext)
    except MalwareDetectedError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except MalwareScannerUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    doc_id = str(uuid.uuid4())
    # Derive canonical MIME strictly from validated extension & signature; never store client MIME
    content_type = _canonical_mime_for_filename(safe_name)
    stored = store_document_bytes(
        patient_id=patient_id,
        doc_id=doc_id,
        ext=ext,
        data=raw_bytes,
        content_type=content_type,
        upload_root=_get_upload_root(),
        metadata={
            "patient_id": patient_id,
            "category": category,
            "scan_status": scan.status,
            "scan_engine": scan.engine,
        },
    )

    extraction = extract_document_text(raw_bytes, ext)

    row = PatientDocument(
        id=doc_id,
        patient_id=patient_id,
        uploaded_by_user_id=principal.user_id,
        filename=safe_name,
        content_type=content_type,
        category=category,
        size_bytes=len(raw_bytes),
        storage_backend=stored.storage_backend,
        storage_path=stored.storage_path,
        sha256_checksum=stored.sha256_checksum,
        scan_status=scan.status,
        scan_engine=scan.engine,
        scanned_at=scan.scanned_at,
        extracted_text=extraction.text or None,
        extraction_status=extraction.status,
        extraction_engine=extraction.engine,
        extracted_at=extraction.extracted_at,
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
    presign: bool = Query(default=False, description="Return short-lived signed URL when backed by S3/GCS"),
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

    if (getattr(row, "scan_status", "clean") or "clean") != "clean":
        raise HTTPException(
            status_code=423,
            detail=f"Document download blocked because scan_status='{row.scan_status}'",
        )

    backend = getattr(row, "storage_backend", None) or "local"
    if presign and backend in ("s3", "gcs"):
        signed_url = generate_presigned_download_url(
            storage_backend=backend,
            storage_path=row.storage_path,
            filename=row.filename,
        )
        if signed_url:
            return JSONResponse({"downloadUrl": signed_url, "expiresSeconds": 120})

    try:
        data = load_document_bytes(
            storage_backend=backend,
            storage_path=row.storage_path,
            upload_root=_get_upload_root(),
        )
    except ValueError:
        raise HTTPException(status_code=403, detail="Invalid document storage path")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Document file is missing from storage")

    expected_hash = getattr(row, "sha256_checksum", None)
    if expected_hash and hashlib.sha256(data).hexdigest() != expected_hash:
        raise HTTPException(status_code=409, detail="Stored document failed SHA-256 integrity verification")

    safe_filename = (
        Path(row.filename).name.replace('"', "").replace("\r", "").replace("\n", "")
        or "document"
    )
    canonical_mime = _canonical_mime_for_filename(safe_filename)
    return Response(
        content=data,
        media_type=canonical_mime,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{patient_id}/documents/{document_id}")
def delete_patient_document(
    patient_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> dict:
    authorize_patient(principal, patient_id)
    row = (
        db.query(PatientDocument)
        .filter(PatientDocument.id == document_id, PatientDocument.patient_id == patient_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")

    backend = getattr(row, "storage_backend", None) or "local"
    try:
        delete_document_object(
            storage_backend=backend,
            storage_path=row.storage_path,
            upload_root=_get_upload_root(),
        )
    except Exception as exc:
        logger.warning(
            "Failed to delete stored document object '%s' (%s): %s",
            row.storage_path,
            backend,
            exc,
        )
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": document_id}


@router.get("/{patient_id}/documents/{document_id}/extracted-text")
def get_extracted_document_text(
    patient_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> dict:
    """Return safely extracted text preview and status for RAG-indexed patient uploads."""
    authorize_patient(principal, patient_id)
    row = (
        db.query(PatientDocument)
        .filter(PatientDocument.id == document_id, PatientDocument.patient_id == patient_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")
    if (getattr(row, "scan_status", "clean") or "clean") != "clean":
        raise HTTPException(status_code=423, detail=f"Blocked because scan_status='{row.scan_status}'")
    return {
        "id": row.id,
        "patientId": row.patient_id,
        "filename": row.filename,
        "extractionStatus": getattr(row, "extraction_status", "pending"),
        "extractionEngine": getattr(row, "extraction_engine", None),
        "extractedAt": _iso_utc(getattr(row, "extracted_at", None)) if getattr(row, "extracted_at", None) else None,
        "extractedText": getattr(row, "extracted_text", None) or "",
    }
