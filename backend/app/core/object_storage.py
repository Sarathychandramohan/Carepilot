"""
Encrypted Object Storage Abstraction for Patient Documents (Priority 0.5).

Supports:
  - s3    : AWS S3 or MinIO / S3-compatible object storage with SSE-S3 (AES256) or SSE-KMS
  - gcs   : Google Cloud Storage (default Google-managed or CMEK encryption)
  - local : Contained filesystem fallback for local tests/offline dev
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.core.settings import settings


@dataclass(frozen=True)
class StoredObject:
    storage_backend: str   # s3 | gcs | local
    storage_path: str      # s3://bucket/key | gs://bucket/key | /abs/local/path
    sha256_checksum: str


def _safe_key_segment(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", (raw or "").strip())
    return cleaned or "unknown"


def _build_object_key(patient_id: str, doc_id: str, ext: str) -> str:
    prefix = (getattr(settings, "object_storage_prefix", "patient-documents") or "patient-documents").strip("/")
    safe_pid = _safe_key_segment(patient_id)
    safe_ext = ext if ext.startswith(".") else f".{ext}" if ext else ""
    if prefix:
        return f"{prefix}/{safe_pid}/{doc_id}{safe_ext}"
    return f"{safe_pid}/{doc_id}{safe_ext}"


def _get_s3_client():
    import boto3  # type: ignore[import-not-found]
    kwargs: dict[str, Any] = {}
    endpoint = (getattr(settings, "object_storage_endpoint_url", "") or "").strip()
    region = (getattr(settings, "object_storage_region", "") or "").strip()
    ak = (getattr(settings, "object_storage_access_key", "") or "").strip()
    sk = (getattr(settings, "object_storage_secret_key", "") or "").strip()
    if endpoint:
        kwargs["endpoint_url"] = endpoint
    if region:
        kwargs["region_name"] = region
    if ak and sk:
        kwargs["aws_access_key_id"] = ak
        kwargs["aws_secret_access_key"] = sk
    return boto3.client("s3", **kwargs)


def _get_gcs_client():
    from google.cloud import storage  # type: ignore[import-not-found]
    return storage.Client()


def _parse_uri(uri: str, expected_scheme: str) -> tuple[str, str]:
    prefix = f"{expected_scheme}://"
    if not uri.startswith(prefix):
        raise ValueError(f"Expected {prefix} URI, got '{uri}'")
    rest = uri[len(prefix) :]
    if "/" not in rest:
        raise ValueError(f"Invalid {expected_scheme} URI '{uri}'")
    bucket, key = rest.split("/", 1)
    if not bucket or not key:
        raise ValueError(f"Invalid {expected_scheme} URI '{uri}'")
    return bucket, key


def _ensure_bucket_on_custom_endpoint(client: Any, bucket: str) -> None:
    """Create missing bucket on S3-compatible endpoints (e.g. MinIO)."""
    region = (getattr(settings, "object_storage_region", "") or "").strip()
    create_kwargs: dict[str, Any] = {"Bucket": bucket}
    if region and region != "us-east-1":
        create_kwargs["CreateBucketConfiguration"] = {"LocationConstraint": region}
    try:
        client.create_bucket(**create_kwargs)
    except Exception as exc:
        code = (getattr(exc, "response", {}) or {}).get("Error", {}).get("Code", "")
        if code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise


def store_document_bytes(
    *,
    patient_id: str,
    doc_id: str,
    ext: str,
    data: bytes,
    content_type: str,
    upload_root: Path,
    metadata: dict[str, str] | None = None,
) -> StoredObject:
    backend = (getattr(settings, "object_storage_backend", "local") or "local").strip().lower()
    checksum = hashlib.sha256(data).hexdigest()

    if backend == "s3":
        bucket = (getattr(settings, "object_storage_bucket", "") or "").strip()
        if not bucket:
            raise RuntimeError("OBJECT_STORAGE_BUCKET is required when OBJECT_STORAGE_BACKEND=s3")
        key = _build_object_key(patient_id, doc_id, ext)
        client = _get_s3_client()
        put_kwargs: dict[str, Any] = {
            "Bucket": bucket,
            "Key": key,
            "Body": data,
            "ContentType": content_type,
            "Metadata": {
                **(metadata or {}),
                "sha256": checksum,
            },
        }
        sse = (getattr(settings, "object_storage_sse", "AES256") or "").strip()
        kms_id = (getattr(settings, "object_storage_kms_key_id", "") or "").strip()
        if sse:
            put_kwargs["ServerSideEncryption"] = sse
            if sse == "aws:kms" and kms_id:
                put_kwargs["SSEKMSKeyId"] = kms_id
        try:
            client.put_object(**put_kwargs)
        except Exception as exc:
            endpoint = (getattr(settings, "object_storage_endpoint_url", "") or "").strip()
            code = (getattr(exc, "response", {}) or {}).get("Error", {}).get("Code", "")
            if endpoint and code == "NoSuchBucket":
                _ensure_bucket_on_custom_endpoint(client, bucket)
                client.put_object(**put_kwargs)
            else:
                raise
        return StoredObject(
            storage_backend="s3",
            storage_path=f"s3://{bucket}/{key}",
            sha256_checksum=checksum,
        )

    if backend == "gcs":
        bucket_name = (getattr(settings, "object_storage_bucket", "") or "").strip()
        if not bucket_name:
            raise RuntimeError("OBJECT_STORAGE_BUCKET is required when OBJECT_STORAGE_BACKEND=gcs")
        key = _build_object_key(patient_id, doc_id, ext)
        client = _get_gcs_client()
        bucket = client.bucket(bucket_name)
        kms_key = (getattr(settings, "object_storage_kms_key_id", "") or "").strip()
        blob = bucket.blob(key, kms_key_name=kms_key or None)
        blob.metadata = {**(metadata or {}), "sha256": checksum}
        blob.upload_from_string(data, content_type=content_type)
        return StoredObject(
            storage_backend="gcs",
            storage_path=f"gs://{bucket_name}/{key}",
            sha256_checksum=checksum,
        )

    if backend == "local":
        root_resolved = upload_root.resolve()
        patient_dir = (root_resolved / _safe_key_segment(patient_id)).resolve()
        patient_dir.relative_to(root_resolved)
        patient_dir.mkdir(parents=True, exist_ok=True)
        disk_path = (patient_dir / f"{doc_id}{ext}").resolve()
        disk_path.relative_to(patient_dir)
        disk_path.write_bytes(data)
        return StoredObject(
            storage_backend="local",
            storage_path=str(disk_path),
            sha256_checksum=checksum,
        )

    raise RuntimeError(f"Unsupported OBJECT_STORAGE_BACKEND '{backend}'")


def load_document_bytes(
    *,
    storage_backend: str,
    storage_path: str,
    upload_root: Path,
) -> bytes:
    backend = (storage_backend or "local").strip().lower()
    if backend == "s3":
        bucket, key = _parse_uri(storage_path, "s3")
        client = _get_s3_client()
        resp = client.get_object(Bucket=bucket, Key=key)
        return resp["Body"].read()

    if backend == "gcs":
        bucket_name, key = _parse_uri(storage_path, "gs")
        client = _get_gcs_client()
        blob = client.bucket(bucket_name).blob(key)
        return blob.download_as_bytes()

    if backend == "local":
        root_resolved = upload_root.resolve()
        disk_path = Path(storage_path).resolve()
        disk_path.relative_to(root_resolved)
        if not disk_path.is_file():
            raise FileNotFoundError("Document file missing from local storage")
        return disk_path.read_bytes()

    raise RuntimeError(f"Unsupported storage_backend '{backend}'")


def delete_document_object(
    *,
    storage_backend: str,
    storage_path: str,
    upload_root: Path,
) -> None:
    backend = (storage_backend or "local").strip().lower()
    if backend == "s3":
        bucket, key = _parse_uri(storage_path, "s3")
        _get_s3_client().delete_object(Bucket=bucket, Key=key)
        return

    if backend == "gcs":
        bucket_name, key = _parse_uri(storage_path, "gs")
        _get_gcs_client().bucket(bucket_name).blob(key).delete()
        return

    if backend == "local":
        root_resolved = upload_root.resolve()
        disk_path = Path(storage_path).resolve()
        disk_path.relative_to(root_resolved)
        disk_path.unlink(missing_ok=True)
        return

    raise RuntimeError(f"Unsupported storage_backend '{backend}'")


def generate_presigned_download_url(
    *,
    storage_backend: str,
    storage_path: str,
    filename: str,
    expires_seconds: int = 120,
) -> str | None:
    backend = (storage_backend or "local").strip().lower()
    safe_filename = Path(filename).name or "document"
    if backend == "s3":
        bucket, key = _parse_uri(storage_path, "s3")
        return _get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{safe_filename}"',
            },
            ExpiresIn=expires_seconds,
        )
    if backend == "gcs":
        import datetime
        bucket_name, key = _parse_uri(storage_path, "gs")
        blob = _get_gcs_client().bucket(bucket_name).blob(key)
        return blob.generate_signed_url(
            version="v4",
            expiration=datetime.timedelta(seconds=expires_seconds),
            method="GET",
            response_disposition=f'attachment; filename="{safe_filename}"',
        )
    return None
