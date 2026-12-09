"""
Clinician-facing HL7 FHIR R4 Status & On-Demand Patient Sync API (Priority 1.4).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.app.core.auth import Principal, require_clinician
from backend.app.core.settings import settings
from backend.app.integrations.fhir_r4 import FhirR4Client, map_fhir_resources_to_ehr_chunks

router = APIRouter(prefix="/api/ehr/fhir", tags=["HL7 FHIR R4 Connector"])


@router.get("/status")
def get_fhir_connector_status(
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Report active EHR data source mode and FHIR R4 endpoint configuration."""
    return {
        "ehr_data_source": settings.ehr_data_source,
        "fhir_configured": bool((settings.fhir_base_url or "").strip()),
        "fhir_auth_mode": settings.fhir_auth_mode,
        "scheduling_webhook_configured": bool((settings.scheduling_webhook_url or "").strip()),
        "notification_webhook_configured": bool((settings.notification_webhook_url or "").strip()),
    }


@router.post("/sync/{patient_id}")
def sync_patient_from_fhir(
    patient_id: str,
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Fetch live HL7 FHIR R4 patient resources and return normalized EHRChunk summary."""
    if not (settings.fhir_base_url or "").strip():
        raise HTTPException(status_code=503, detail="FHIR_BASE_URL is not configured")
    try:
        client = FhirR4Client()
        bundle = client.fetch_patient_bundle(patient_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"FHIR R4 sync failed: {exc}") from exc

    chunks = map_fhir_resources_to_ehr_chunks(bundle["resources"])
    return {
        "patient_id": patient_id,
        "synced_at": bundle["synced_at"],
        "resource_counts": bundle["counts"],
        "mapped_chunks": [c.to_dict() for c in chunks],
    }
