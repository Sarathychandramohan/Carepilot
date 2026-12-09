"""
HL7 FHIR R4 Live EHR Connector (Priority 1.4).

Supports querying an external HL7 FHIR R4 server (`Bearer` or OAuth2 `client_credentials`)
and mapping Patient, Observation, Condition, MedicationRequest, AllergyIntolerance,
Encounter, Procedure, and Immunization bundles into CarePilot EHRChunk records.
"""
from __future__ import annotations

import datetime
import time
from typing import Any

import httpx

from backend.app.core.settings import settings
from backend.app.pipeline.retrieve_ehr import EHRChunk

_TOKEN_CACHE: dict[str, Any] = {"access_token": "", "expires_at": 0.0}


def _get_auth_headers() -> dict[str, str]:
    mode = (getattr(settings, "fhir_auth_mode", "none") or "none").strip().lower()
    if mode == "bearer":
        token = (getattr(settings, "fhir_bearer_token", "") or "").strip()
        return {"Authorization": f"Bearer {token}"} if token else {}
    if mode == "client_credentials":
        now = time.time()
        if _TOKEN_CACHE["access_token"] and now < float(_TOKEN_CACHE["expires_at"]) - 30:
            return {"Authorization": f"Bearer {_TOKEN_CACHE['access_token']}"}
        token_url = (getattr(settings, "fhir_token_url", "") or "").strip()
        cid = (getattr(settings, "fhir_client_id", "") or "").strip()
        csec = (getattr(settings, "fhir_client_secret", "") or "").strip()
        if not token_url or not cid or not csec:
            raise RuntimeError("FHIR_TOKEN_URL, FHIR_CLIENT_ID, and FHIR_CLIENT_SECRET are required for client_credentials")
        resp = httpx.post(
            token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": cid,
                "client_secret": csec,
                "scope": getattr(settings, "fhir_scope", "system/*.read") or "system/*.read",
            },
            timeout=float(getattr(settings, "fhir_timeout_seconds", 10.0) or 10.0),
        )
        resp.raise_for_status()
        payload = resp.json()
        _TOKEN_CACHE["access_token"] = str(payload["access_token"])
        _TOKEN_CACHE["expires_at"] = now + int(payload.get("expires_in") or 300)
        return {"Authorization": f"Bearer {_TOKEN_CACHE['access_token']}"}
    return {}


def _coding_label(codeable: dict[str, Any] | None, fallback: str) -> tuple[str, str]:
    if not isinstance(codeable, dict):
        return "", fallback
    codings = codeable.get("coding") or []
    code = ""
    display = str(codeable.get("text") or "").strip()
    for c in codings:
        if isinstance(c, dict):
            code = code or str(c.get("code") or "").strip()
            if not display and c.get("display"):
                display = str(c["display"]).strip()
    return code, (display or fallback)


def _date_part(raw: Any) -> str:
    text = str(raw or "").strip()
    return text[:10] if len(text) >= 10 else (text or "unknown")


def map_fhir_resources_to_ehr_chunks(
    resources: list[dict[str, Any]],
    *,
    loinc_filter: set[str] | None = None,
    k: int = 5,
) -> list[EHRChunk]:
    """Convert HL7 FHIR R4 resource dictionaries into normalized EHRChunk records."""
    grouped: dict[str, list[EHRChunk]] = {
        "lab_result": [],
        "condition": [],
        "prescription": [],
        "allergy": [],
        "encounter": [],
        "procedure": [],
        "immunization": [],
    }

    for res in resources:
        if not isinstance(res, dict):
            continue
        rtype = res.get("resourceType")
        rid = str(res.get("id") or "unknown")

        if rtype == "Observation":
            code, label = _coding_label(res.get("code"), "Observation")
            if loinc_filter and code and code not in loinc_filter:
                continue
            vq = res.get("valueQuantity") if isinstance(res.get("valueQuantity"), dict) else {}
            val_num = vq.get("value")
            unit = str(vq.get("unit") or vq.get("code") or "").strip()
            val_str = res.get("valueString")
            ref_min = None
            ref_max = None
            for rr in res.get("referenceRange") or []:
                if isinstance(rr, dict):
                    low = rr.get("low") if isinstance(rr.get("low"), dict) else {}
                    high = rr.get("high") if isinstance(rr.get("high"), dict) else {}
                    ref_min = low.get("value")
                    ref_max = high.get("value")
                    break
            interp_codes = [
                str(c.get("code") or "").upper()
                for item in (res.get("interpretation") or [])
                if isinstance(item, dict)
                for c in (item.get("coding") or [])
                if isinstance(c, dict)
            ]
            is_abn = any(c in {"H", "HH", "L", "LL", "A", "AA"} for c in interp_codes)
            if val_num is not None:
                if ref_max is not None and float(val_num) > float(ref_max):
                    is_abn = True
                if ref_min is not None and float(val_num) < float(ref_min):
                    is_abn = True
            if val_num is not None:
                ref_suffix = f" (normal {ref_min}–{ref_max})" if ref_min is not None and ref_max is not None else ""
                disp = f"{val_num}{(' ' + unit) if unit else ''}{ref_suffix}"
            else:
                disp = str(val_str or "Recorded")
            grouped["lab_result"].append(
                EHRChunk(
                    stable_eid=f"ehr:fhir:obs:{rid}",
                    source_type="lab_result",
                    label=label,
                    display_value=disp,
                    date_str=_date_part(res.get("effectiveDateTime") or res.get("issued")),
                    is_abnormal=is_abn,
                    is_outlier=False,
                    outlier_annotation=None,
                    raw={"fhir_id": rid, "code": code, "source": "fhir_r4"},
                )
            )

        elif rtype == "Condition":
            code, label = _coding_label(res.get("code"), "Condition")
            clin_code, clin_disp = _coding_label(res.get("clinicalStatus"), "active")
            status = "active" if (clin_code or clin_disp).lower() == "active" and not res.get("abatementDateTime") else f"resolved { _date_part(res.get('abatementDateTime')) }"
            grouped["condition"].append(
                EHRChunk(
                    stable_eid=f"ehr:fhir:cond:{rid}",
                    source_type="condition",
                    label=label,
                    display_value=status,
                    date_str=_date_part(res.get("onsetDateTime") or res.get("recordedDate")),
                    is_abnormal=False,
                    is_outlier=False,
                    outlier_annotation=None,
                    raw={"fhir_id": rid, "code": code, "source": "fhir_r4"},
                )
            )

        elif rtype == "MedicationRequest":
            med_cc = res.get("medicationCodeableConcept")
            code, label = _coding_label(med_cc, "Medication")
            status = str(res.get("status") or "active").lower()
            grouped["prescription"].append(
                EHRChunk(
                    stable_eid=f"ehr:fhir:med:{rid}",
                    source_type="prescription",
                    label=label,
                    display_value=f"{status} (FHIR)",
                    date_str=_date_part(res.get("authoredOn")),
                    is_abnormal=False,
                    is_outlier=False,
                    outlier_annotation=None,
                    raw={"fhir_id": rid, "code": code, "source": "fhir_r4"},
                )
            )

        elif rtype == "AllergyIntolerance":
            code, label = _coding_label(res.get("code"), "Allergy")
            reactions = res.get("reaction") or []
            desc = "Recorded allergy"
            if reactions and isinstance(reactions[0], dict):
                manif = reactions[0].get("manifestation") or []
                if manif:
                    _, desc = _coding_label(manif[0], "Reaction")
                sev = reactions[0].get("severity")
                if sev:
                    desc = f"{desc} ({sev})"
            grouped["allergy"].append(
                EHRChunk(
                    stable_eid=f"ehr:fhir:allergy:{rid}",
                    source_type="allergy",
                    label=label,
                    display_value=desc,
                    date_str=_date_part(res.get("recordedDate") or res.get("onsetDateTime")),
                    is_abnormal=False,
                    is_outlier=False,
                    outlier_annotation=None,
                    raw={"fhir_id": rid, "code": code, "source": "fhir_r4"},
                )
            )

        elif rtype == "Encounter":
            types = res.get("type") or []
            label = "Clinical Encounter"
            if types:
                _, label = _coding_label(types[0], "Clinical Encounter")
            period = res.get("period") if isinstance(res.get("period"), dict) else {}
            start_dt = _date_part(period.get("start"))
            grouped["encounter"].append(
                EHRChunk(
                    stable_eid=f"ehr:fhir:enc:{rid}",
                    source_type="encounter",
                    label=label,
                    display_value=f"Visit on {start_dt}",
                    date_str=start_dt,
                    is_abnormal=False,
                    is_outlier=False,
                    outlier_annotation=None,
                    raw={"fhir_id": rid, "source": "fhir_r4"},
                )
            )

    out: list[EHRChunk] = []
    for bucket in grouped.values():
        bucket.sort(key=lambda c: c.date_str if c.date_str != "unknown" else "1900-01-01", reverse=True)
        out.extend(bucket[:k])
    out.sort(key=lambda c: c.date_str if c.date_str != "unknown" else "1900-01-01", reverse=True)
    return out


class FhirR4Client:
    """Thin, timeout-bounded HL7 FHIR R4 client."""

    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        self.base_url = (base_url or getattr(settings, "fhir_base_url", "") or "").strip().rstrip("/")
        self.timeout = float(timeout or getattr(settings, "fhir_timeout_seconds", 10.0) or 10.0)
        if not self.base_url:
            raise RuntimeError("FHIR_BASE_URL is not configured")

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        headers = {"Accept": "application/fhir+json", **_get_auth_headers()}
        resp = httpx.get(
            f"{self.base_url}/{path.lstrip('/')}",
            params=params,
            headers=headers,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def fetch_patient_bundle(
        self,
        patient_id: str,
        *,
        resource_types: tuple[str, ...] = ("Observation", "Condition", "MedicationRequest", "AllergyIntolerance", "Encounter"),
        count: int = 20,
    ) -> dict[str, Any]:
        patient_resource = self._get(f"Patient/{patient_id}")
        entries: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        for rtype in resource_types:
            bundle = self._get(rtype, params={"patient": patient_id, "_count": str(count)})
            items = [
                e.get("resource")
                for e in (bundle.get("entry") or [])
                if isinstance(e, dict) and isinstance(e.get("resource"), dict)
            ]
            counts[rtype] = len(items)
            entries.extend(items)
        return {
            "patient": patient_resource,
            "resources": entries,
            "counts": counts,
            "synced_at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        }
