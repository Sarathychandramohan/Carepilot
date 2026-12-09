"""
Safe Patient-Uploaded Document Text Extraction & RAG Retrieval (Priority 1.3).

Extracts bounded, sanitized text from malware-clean uploaded documents
(.pdf, .txt, .csv, and optional Tesseract OCR for .png/.jpg/.jpeg) and exposes
extracted excerpts as EHRChunk citations (`ehr:doc:{doc_id}:chunk{n:04d}`) for
B3.1/B4 drafting and B5 NLI validation.
"""
from __future__ import annotations

import datetime
import io
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from backend.app.core.settings import settings
from backend.app.db.models_v3 import PatientDocument
from backend.app.pipeline.retrieve_ehr import EHRChunk

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class DocumentExtractionResult:
    status: str         # extracted | empty | ocr_unavailable | failed | skipped
    text: str
    engine: str
    page_count: int = 0
    truncated: bool = False
    extracted_at: datetime.datetime | None = None


def _sanitize_extracted_text(raw: str, max_chars: int) -> tuple[str, bool]:
    cleaned = _CONTROL_CHAR_RE.sub("", raw or "")
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    truncated = len(cleaned) > max_chars
    if truncated:
        cleaned = cleaned[:max_chars].rstrip()
    return cleaned, truncated


def _run_tesseract_ocr(raw_bytes: bytes, *, tesseract_cmd: str = "") -> tuple[str, str]:
    """Run local tesseract CLI via stdin->stdout without invoking a shell."""
    from PIL import Image

    # Validate image structure strictly before passing to OCR binary
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img.verify()

    exe = (tesseract_cmd or "").strip() or shutil.which("tesseract") or ""
    if not exe:
        return "", "ocr_unavailable"

    proc = subprocess.run(
        [exe, "stdin", "stdout", "--psm", "6"],
        input=raw_bytes,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0:
        return "", "failed"
    return proc.stdout.decode("utf-8", errors="replace"), "tesseract"


def extract_document_text(
    raw_bytes: bytes,
    ext: str,
    *,
    max_pages: int | None = None,
    max_chars: int | None = None,
    tesseract_cmd: str | None = None,
) -> DocumentExtractionResult:
    """Safely extract text from verified clean document bytes."""
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    norm_ext = (ext or "").strip().lower()
    page_limit = max_pages or int(getattr(settings, "document_extract_max_pages", 20) or 20)
    char_limit = max_chars or int(getattr(settings, "document_extract_max_chars", 12000) or 12000)
    tess_cmd = tesseract_cmd if tesseract_cmd is not None else (getattr(settings, "ocr_tesseract_cmd", "") or "")

    try:
        if norm_ext in (".txt", ".csv"):
            decoded = raw_bytes.decode("utf-8", errors="replace")
            cleaned, truncated = _sanitize_extracted_text(decoded, char_limit)
            return DocumentExtractionResult(
                status="extracted" if cleaned else "empty",
                text=cleaned,
                engine="utf8_text",
                page_count=1 if cleaned else 0,
                truncated=truncated,
                extracted_at=now,
            )

        if norm_ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            pages = reader.pages[:page_limit]
            parts: list[str] = []
            for p in pages:
                txt = p.extract_text() or ""
                if txt.strip():
                    parts.append(txt)
            cleaned, truncated = _sanitize_extracted_text("\n\n".join(parts), char_limit)
            truncated = truncated or (len(reader.pages) > page_limit)
            return DocumentExtractionResult(
                status="extracted" if cleaned else "empty",
                text=cleaned,
                engine="pypdf",
                page_count=len(pages),
                truncated=truncated,
                extracted_at=now,
            )

        if norm_ext in (".png", ".jpg", ".jpeg"):
            ocr_text, status_or_engine = _run_tesseract_ocr(raw_bytes, tesseract_cmd=tess_cmd)
            if status_or_engine in ("ocr_unavailable", "failed"):
                return DocumentExtractionResult(
                    status=status_or_engine,
                    text="",
                    engine="none",
                    page_count=1,
                    truncated=False,
                    extracted_at=now,
                )
            cleaned, truncated = _sanitize_extracted_text(ocr_text, char_limit)
            return DocumentExtractionResult(
                status="extracted" if cleaned else "empty",
                text=cleaned,
                engine=status_or_engine,
                page_count=1,
                truncated=truncated,
                extracted_at=now,
            )

        return DocumentExtractionResult(
            status="skipped",
            text="",
            engine="unsupported",
            page_count=0,
            truncated=False,
            extracted_at=now,
        )
    except Exception:
        return DocumentExtractionResult(
            status="failed",
            text="",
            engine="error",
            page_count=0,
            truncated=False,
            extracted_at=now,
        )


def chunk_document_text(
    text: str,
    *,
    chunk_chars: int = 600,
    overlap_chars: int = 80,
) -> list[str]:
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_chars:
        return [cleaned]
    chunks: list[str] = []
    step = max(120, chunk_chars - overlap_chars)
    for start in range(0, len(cleaned), step):
        piece = cleaned[start : start + chunk_chars].strip()
        if piece:
            chunks.append(piece)
        if start + chunk_chars >= len(cleaned):
            break
    return chunks


def retrieve_patient_document_chunks(
    patient_id: str,
    query_text: str,
    normalized_concepts: list[dict[str, Any]],
    consult_db: Session | None,
    *,
    top_k: int | None = None,
) -> list[EHRChunk]:
    """
    Retrieve clean, text-extracted uploaded patient documents and rank chunks
    by relevance to the patient's query and normalized concepts.
    """
    if consult_db is None or not getattr(settings, "document_rag_enabled", True):
        return []

    k = top_k or int(getattr(settings, "document_rag_top_k", 3) or 3)
    rows = (
        consult_db.query(PatientDocument)
        .filter(
            PatientDocument.patient_id == patient_id,
            PatientDocument.scan_status == "clean",
            PatientDocument.extraction_status == "extracted",
            PatientDocument.extracted_text.isnot(None),
        )
        .order_by(PatientDocument.created_at.desc())
        .limit(10)
        .all()
    )
    if not rows:
        return []

    concept_terms = [
        str(c.get("canonical_label") or "").lower()
        for c in (normalized_concepts or [])
        if isinstance(c, dict) and c.get("canonical_label")
    ]
    q_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", f"{query_text} {' '.join(concept_terms)}".lower())
        if len(tok) >= 3
    }

    scored: list[tuple[float, int, EHRChunk]] = []
    for rec_idx, row in enumerate(rows):
        text_body = (row.extracted_text or "").strip()
        if not text_body:
            continue
        date_str = str(row.created_at)[:10] if row.created_at else "unknown"
        pieces = chunk_document_text(text_body)
        for c_idx, piece in enumerate(pieces):
            chunk_tokens = set(re.findall(r"[a-z0-9]+", f"{row.filename} {row.category} {piece}".lower()))
            overlap = len(q_tokens & chunk_tokens) if q_tokens else 0
            # Include most recent upload excerpt with small baseline if q_tokens is sparse
            score = overlap + (0.25 / (rec_idx + 1)) - (0.01 * c_idx)
            if overlap == 0 and rec_idx > 0:
                continue
            scored.append(
                (
                    score,
                    -rec_idx,
                    EHRChunk(
                        stable_eid=f"ehr:doc:{row.id}:chunk{c_idx:04d}",
                        source_type="patient_document",
                        label=f"Uploaded {row.category}: {row.filename}",
                        display_value=piece,
                        date_str=date_str,
                        is_abnormal=False,
                        is_outlier=False,
                        outlier_annotation=None,
                        raw={
                            "document_id": row.id,
                            "filename": row.filename,
                            "category": row.category,
                            "chunk_index": c_idx,
                        },
                    ),
                )
            )

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:k]]
