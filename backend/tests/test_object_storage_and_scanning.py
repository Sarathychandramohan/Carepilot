"""
Tests for Priority 0.5 Encrypted Object Storage (S3/MinIO/GCS/local)
and Pre-Storage Malware / File-Signature Scanning (`clamd` INSTREAM + magic bytes).
"""
from __future__ import annotations

import base64
import hashlib
import io
import socketserver
import struct
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.core.auth import create_access_token
from backend.app.core.malware_scan import (
    EICAR_SIGNATURE,
    MalwareDetectedError,
    MalwareScannerUnavailableError,
    scan_document_bytes,
)
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Patient, PatientDocument, User
from backend.app.db.session import EhrSessionLocal, SessionLocal
from backend.app.main import app


def test_malware_scan_blocks_eicar_and_spoofed_extensions():
    # Valid samples pass
    clean_pdf = b"%PDF-1.4\n%clinical lab summary\n"
    res = scan_document_bytes(clean_pdf, ".pdf")
    assert res.status == "clean"

    clean_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    assert scan_document_bytes(clean_png, ".png").status == "clean"

    # EICAR blocked cleanly
    with pytest.raises(MalwareDetectedError, match="EICAR"):
        scan_document_bytes(EICAR_SIGNATURE, ".txt")

    # Executable disguised as .pdf blocked cleanly
    with pytest.raises(MalwareDetectedError, match="Executable"):
        scan_document_bytes(b"MZ\x90\x00\x03\x00\x00\x00executable", ".pdf")

    # Non-PDF bytes with .pdf extension blocked cleanly
    with pytest.raises(MalwareDetectedError, match="PDF"):
        scan_document_bytes(b"Not really a PDF file", ".pdf")

    # Non-PNG bytes with .png extension blocked cleanly
    with pytest.raises(MalwareDetectedError, match="PNG"):
        scan_document_bytes(b"GIF89a fake png", ".png")

    # NUL bytes in CSV blocked
    with pytest.raises(MalwareDetectedError, match="Binary null"):
        scan_document_bytes(b"col1,col2\n1,\x00", ".csv")


def test_clamav_instream_protocol_ok_infected_and_fail_closed(monkeypatch):
    responses = {"reply": b"stream: OK\x00"}

    class ClamdHandler(socketserver.BaseRequestHandler):
        def handle(self):
            header = self.request.recv(10)
            assert header == b"zINSTREAM\x00"
            while True:
                raw_len = self.request.recv(4)
                if not raw_len:
                    break
                (chunk_len,) = struct.unpack("!I", raw_len)
                if chunk_len == 0:
                    break
                received = 0
                while received < chunk_len:
                    data = self.request.recv(chunk_len - received)
                    if not data:
                        break
                    received += len(data)
            self.request.sendall(responses["reply"])

    server = socketserver.TCPServer(("127.0.0.1", 0), ClamdHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setattr(settings, "malware_scan_mode", "magic_and_clamav")
        monkeypatch.setattr(settings, "clamav_host", "127.0.0.1")
        monkeypatch.setattr(settings, "clamav_port", port)
        monkeypatch.setattr(settings, "malware_scan_fail_closed", True)

        ok_res = scan_document_bytes(b"%PDF-1.7 clean report", ".pdf")
        assert ok_res.status == "clean"
        assert ok_res.engine == "magic_bytes+clamav"

        responses["reply"] = b"stream: Win.Test.EICAR_HDB-1 FOUND\x00"
        with pytest.raises(MalwareDetectedError, match="ClamAV"):
            scan_document_bytes(b"%PDF-1.7 infected payload", ".pdf")
    finally:
        server.shutdown()
        server.server_close()

    # Unreachable clamd with fail_closed=True raises MalwareScannerUnavailableError
    monkeypatch.setattr(settings, "clamav_host", "127.0.0.1")
    monkeypatch.setattr(settings, "clamav_port", port)
    monkeypatch.setattr(settings, "malware_scan_fail_closed", True)
    with pytest.raises(MalwareScannerUnavailableError):
        scan_document_bytes(b"%PDF-1.7 report", ".pdf")


def test_s3_encrypted_upload_integrity_quarantine_and_delete(monkeypatch):
    fake_s3_store: dict[tuple[str, str], dict] = {}

    class FakeS3Client:
        def put_object(self, **kwargs):
            key = (kwargs["Bucket"], kwargs["Key"])
            fake_s3_store[key] = dict(kwargs)

        def get_object(self, Bucket, Key):
            item = fake_s3_store.get((Bucket, Key))
            if not item:
                raise FileNotFoundError(f"Missing S3 key {(Bucket, Key)}")
            return {"Body": io.BytesIO(item["Body"])}

        def delete_object(self, Bucket, Key):
            fake_s3_store.pop((Bucket, Key), None)

        def generate_presigned_url(self, op, Params, ExpiresIn):
            return f"https://s3.example/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"

    monkeypatch.setattr("backend.app.core.object_storage._get_s3_client", lambda: FakeS3Client())
    monkeypatch.setattr(settings, "object_storage_backend", "s3")
    monkeypatch.setattr(settings, "object_storage_bucket", "carepilot-test-docs")
    monkeypatch.setattr(settings, "object_storage_prefix", "clinic-docs")
    monkeypatch.setattr(settings, "object_storage_sse", "AES256")
    monkeypatch.setattr(settings, "malware_scan_mode", "magic")
    monkeypatch.setattr(settings, "clamav_host", "")

    db = SessionLocal()
    ehr = EhrSessionLocal()
    pat_uid = 99031
    created_doc_ids: list[str] = []
    try:
        patient = ehr.query(Patient).first()
        assert patient is not None
        db.add(
            User(
                id=pat_uid,
                username=f"doc_pat_{uuid.uuid4().hex[:6]}",
                email=f"doc-pat-{uuid.uuid4().hex[:8]}@carepilot.local",
                full_name="S3 Test Patient",
                role="patient",
                patient_id=patient.id,
                is_active=True,
            )
        )
        db.commit()

        client = TestClient(app)
        headers = {"Authorization": f"Bearer {create_access_token(pat_uid)}"}

        # 1. Spoofed malware upload rejected cleanly BEFORE writing to S3 or DB
        bad_up = client.post(
            f"/api/patient/{patient.id}/documents",
            headers=headers,
            json={
                "filename": "fake_lab.pdf",
                "content_type": "application/pdf",
                "category": "lab_report",
                "content_base64": base64.b64encode(b"MZ_NOT_A_PDF").decode(),
            },
        )
        assert bad_up.status_code == 422
        assert len(fake_s3_store) == 0

        # 2. Clean PDF upload encrypts & writes to S3
        pdf_bytes = b"%PDF-1.5\n1 0 obj\n<<>>\nendobj\n"
        good_up = client.post(
            f"/api/patient/{patient.id}/documents",
            headers=headers,
            json={
                "filename": "cbc_panel.pdf",
                "content_type": "application/pdf",
                "category": "lab_report",
                "content_base64": base64.b64encode(pdf_bytes).decode(),
            },
        )
        assert good_up.status_code == 201, good_up.text
        meta = good_up.json()
        doc_id = meta["id"]
        created_doc_ids.append(doc_id)
        assert meta["storageBackend"] == "s3"
        assert meta["scanStatus"] == "clean"
        assert meta["sha256Checksum"] == hashlib.sha256(pdf_bytes).hexdigest()

        assert len(fake_s3_store) == 1
        stored_obj = next(iter(fake_s3_store.values()))
        assert stored_obj["ServerSideEncryption"] == "AES256"
        assert stored_obj["Metadata"]["sha256"] == meta["sha256Checksum"]

        # 3. Proxy download returns bytes + security headers
        dl = client.get(f"/api/patient/{patient.id}/documents/{doc_id}/download", headers=headers)
        assert dl.status_code == 200
        assert dl.content == pdf_bytes
        assert dl.headers.get("x-content-type-options") == "nosniff"
        assert "attachment" in dl.headers.get("content-disposition", "")

        # 4. Presigned URL option works cleanly on S3 backend
        presigned = client.get(
            f"/api/patient/{patient.id}/documents/{doc_id}/download?presign=true",
            headers=headers,
        )
        assert presigned.status_code == 200
        assert presigned.json()["downloadUrl"].startswith("https://s3.example/carepilot-test-docs/")

        # 5. Tampered S3 object bytes fail SHA-256 verification cleanly (409)
        orig_body = stored_obj["Body"]
        stored_obj["Body"] = b"%PDF-1.5 tampered bytes"
        tampered = client.get(f"/api/patient/{patient.id}/documents/{doc_id}/download", headers=headers)
        assert tampered.status_code == 409
        stored_obj["Body"] = orig_body

        # 6. Non-clean scan_status quarantines download (423)
        db.expire_all()
        row = db.query(PatientDocument).filter(PatientDocument.id == doc_id).first()
        row.scan_status = "infected"
        db.commit()
        quarantined = client.get(f"/api/patient/{patient.id}/documents/{doc_id}/download", headers=headers)
        assert quarantined.status_code == 423

        # 7. Delete cleans up both S3 object and DB row
        deleted = client.delete(f"/api/patient/{patient.id}/documents/{doc_id}", headers=headers)
        assert deleted.status_code == 200
        assert len(fake_s3_store) == 0
        created_doc_ids.clear()
    finally:
        for did in created_doc_ids:
            db.query(PatientDocument).filter(PatientDocument.id == did).delete()
        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.close()
        ehr.close()


def test_minio_autocreates_missing_bucket_and_dynamic_upload_dir(monkeypatch, tmp_path):
    from backend.app.api.documents import _get_upload_root
    from backend.app.core.object_storage import store_document_bytes

    class MissingBucketError(Exception):
        def __init__(self):
            super().__init__("NoSuchBucket")
            self.response = {"Error": {"Code": "NoSuchBucket"}}

    buckets: set[str] = set()
    objects: dict[tuple[str, str], bytes] = {}

    class FakeMinioClient:
        def create_bucket(self, **kwargs):
            buckets.add(kwargs["Bucket"])

        def put_object(self, **kwargs):
            if kwargs["Bucket"] not in buckets:
                raise MissingBucketError()
            objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs["Body"]

    monkeypatch.setattr(settings, "object_storage_backend", "s3")
    monkeypatch.setattr(settings, "object_storage_bucket", "carepilot-minio-docs")
    monkeypatch.setattr(settings, "object_storage_endpoint_url", "http://minio:9000")
    monkeypatch.setattr(settings, "object_storage_region", "us-east-1")
    monkeypatch.setattr("backend.app.core.object_storage._get_s3_client", lambda: FakeMinioClient())

    stored = store_document_bytes(
        patient_id="pat-123",
        doc_id="doc-456",
        ext=".pdf",
        data=b"%PDF-1.4\nhello\n",
        content_type="application/pdf",
        upload_root=tmp_path,
    )
    assert "carepilot-minio-docs" in buckets
    assert stored.storage_backend == "s3"
    assert stored.storage_path.startswith("s3://carepilot-minio-docs/")
    assert len(objects) == 1

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "custom_uploads"))
    assert _get_upload_root() == (tmp_path / "custom_uploads").resolve()
