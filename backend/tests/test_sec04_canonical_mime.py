"""Item 3 (SEC-04) tests: canonical MIME enforcement on document upload & download."""
from __future__ import annotations

import base64
import hashlib
import uuid

from fastapi.testclient import TestClient

from backend.app.core.auth import create_access_token
from backend.app.core.object_storage import store_document_bytes
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Patient, PatientDocument, User
from backend.app.db.session import EhrSessionLocal, SessionLocal
from backend.app.main import app


def test_sec04_canonical_mime_upload_download_and_legacy_row(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "object_storage_backend", "local")
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path.resolve()))
    monkeypatch.setattr(settings, "malware_scan_mode", "magic")
    monkeypatch.setattr(settings, "clamav_host", "")

    db = SessionLocal()
    ehr = EhrSessionLocal()
    pat_uid = 99104
    created_ids: list[str] = []

    try:
        patient = ehr.query(Patient).first()
        assert patient is not None
        pid = patient.id

        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.add(
            User(
                id=pat_uid,
                username=f"sec04_pat_{uuid.uuid4().hex[:6]}",
                email=f"sec04-{uuid.uuid4().hex[:6]}@carepilot.local",
                full_name="SEC04 Patient",
                role="patient",
                patient_id=pid,
                is_active=True,
                token_version=1,
            )
        )
        db.commit()

        token = create_access_token(pat_uid)
        headers = {"Authorization": f"Bearer {token}"}
        client = TestClient(app)

        # 1. PDF uploaded with spoofed Content-Type: text/html must be stored & served as application/pdf
        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"
        up_resp = client.post(
            f"/api/patient/{pid}/documents",
            headers=headers,
            json={
                "filename": 'evil"name.pdf',
                "content_type": "text/html",
                "category": "lab_report",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            },
        )
        assert up_resp.status_code == 201, up_resp.text
        up_data = up_resp.json()
        created_ids.append(up_data["id"])
        assert up_data["contentType"] == "application/pdf"

        dl_resp = client.get(f"/api/patient/{pid}/documents/{up_data['id']}/download", headers=headers)
        assert dl_resp.status_code == 200
        assert dl_resp.headers["content-type"].startswith("application/pdf")
        assert dl_resp.headers.get("x-content-type-options") == "nosniff"
        assert "attachment;" in dl_resp.headers.get("content-disposition", "")
        assert '"' not in dl_resp.headers["content-disposition"].split("filename=")[1].strip('"')

        # 2. Mismatched extension / magic bytes (HTML/PNG bytes uploaded as .pdf) must be rejected (422)
        bad_resp = client.post(
            f"/api/patient/{pid}/documents",
            headers=headers,
            json={
                "filename": "spoofed.pdf",
                "content_type": "application/pdf",
                "category": "other",
                "content_base64": base64.b64encode(b"<html><script>alert(1)</script></html>").decode("ascii"),
            },
        )
        assert bad_resp.status_code == 422

        # 3. Legacy DB row stored with text/html must still be served with canonical image/png
        legacy_id = str(uuid.uuid4())
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        stored = store_document_bytes(
            patient_id=pid,
            doc_id=legacy_id,
            ext=".png",
            data=png_bytes,
            content_type="text/html",
            upload_root=tmp_path.resolve(),
        )
        db.add(
            PatientDocument(
                id=legacy_id,
                patient_id=pid,
                uploaded_by_user_id=pat_uid,
                filename="legacy_scan.png",
                content_type="text/html",
                category="imaging",
                size_bytes=len(png_bytes),
                storage_backend=stored.storage_backend,
                storage_path=stored.storage_path,
                sha256_checksum=hashlib.sha256(png_bytes).hexdigest(),
                scan_status="clean",
            )
        )
        db.commit()
        created_ids.append(legacy_id)

        legacy_dl = client.get(f"/api/patient/{pid}/documents/{legacy_id}/download", headers=headers)
        assert legacy_dl.status_code == 200
        assert legacy_dl.headers["content-type"].startswith("image/png")
        assert legacy_dl.headers.get("x-content-type-options") == "nosniff"
        assert 'attachment; filename="legacy_scan.png"' == legacy_dl.headers.get("content-disposition")
    finally:
        for did in created_ids:
            db.query(PatientDocument).filter(PatientDocument.id == did).delete()
        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.close()
        ehr.close()
