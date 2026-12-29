"""
CDS Data Preview, Privacy Masking & Synthetic Data Generation Services.

Maintains strict separation of data lineage:
- 20 actual records (retrieved live from S/4HANA when connected, or
  explicitly tagged local CDS reference records when S/4HANA is disconnected)
- 80 synthetic records generated from those 20 (see `agents/synthetic_data.py`)
- 100 total exploratory records (`__lineage`: "actual" | "synthetic")

Actual records never leave the backend for an LLM. The synthetic records do, after
`build_synthetic_llm_sample` has replaced business values with neutral codes.

Includes an administrator-controlled `LlmDataSharingPolicy` that masks sensitive
customer/employee/document identifiers and excludes sensitive fields by default.
"""

from __future__ import annotations
import hashlib
from typing import Any, Dict, List, Optional
import requests
from pydantic import BaseModel, Field, field_validator

import config
from adapters.s4hana_cds_adapter import CDSConsumptionViewAdapter
from agents.classifier import ClassifiedModel, DimensionCategory
from agents.synthetic_data import SYNTHETIC_RECORD_COUNT, SyntheticBusinessDataGenerator

__all__ = [
    "CDSDataPreviewService", "DataLineageSummary", "LlmDataSharingPolicy",
    "SYNTHETIC_RECORD_COUNT", "SyntheticBusinessDataGenerator",
]


class LlmDataSharingPolicy(BaseModel):
    """Admin-controlled privacy policy governing what may reach an external LLM."""
    mask_customer_ids: bool = True
    mask_employee_ids: bool = True
    mask_document_ids: bool = True
    exclude_sensitive_fields: bool = True
    allow_llm_statistical_profile: bool = True
    allow_raw_rows_to_llm: bool = False
    admin_approved_for_llm: bool = False

    @field_validator("allow_raw_rows_to_llm", "admin_approved_for_llm", mode="before")
    @classmethod
    def _enforce_never_share_raw_rows(cls, _value: Any) -> bool:
        """Unconditionally enforce zero raw SAP business rows sent to external LLMs."""
        return False


class DataLineageSummary(BaseModel):
    actual_count: int = 20
    synthetic_count: int = SYNTHETIC_RECORD_COUNT
    total_exploratory_count: int = 20 + SYNTHETIC_RECORD_COUNT
    data_origin: str = "local_cds_reference"
    is_live_sap: bool = False
    seed: int = 42
    actual_disclaimer: str = ""
    synthetic_disclaimer: str = (
        "Synthetic records generated from the actual records for layout and chart design. "
        "NEVER present synthetic rows as actual SAP business results."
    )


class CDSDataPreviewService:
    """Retrieves 20 actual CDS records and enforces LLM privacy masking."""

    def __init__(self, adapter: Optional[CDSConsumptionViewAdapter] = None):
        self.adapter = adapter or CDSConsumptionViewAdapter()

    def retrieve_actual_records(
        self,
        classified_model: ClassifiedModel,
        limit: int = 20,
        seed: int = 42,
    ) -> tuple[List[Dict[str, Any]], str, bool]:
        """
        Returns (records, data_origin, is_live_sap).
        Each record carries `__lineage = "actual"`.
        """
        if self.adapter.is_live_configured():
            base = config.S4HANA_BASE_URL.rstrip("/")
            entity = classified_model.model_id
            url = f"{base}/sap/opu/odata/sap/{entity}/{entity}?$top={limit}&$format=json&sap-client={config.S4HANA_CLIENT}"
            resp = requests.get(
                url,
                headers=self.adapter._get_live_auth_headers(),
                auth=self.adapter._live_basic_auth(),
                timeout=20,
            )
            resp.raise_for_status()
            results = resp.json().get("d", {}).get("results", [])[:limit]
            cleaned = []
            for r in results:
                row = {k: v for k, v in r.items() if k != "__metadata"}
                row["__lineage"] = "actual"
                cleaned.append(row)
            return cleaned, "live_s4hana_odata", True

        raise RuntimeError(
            "Local mock/sample data is disabled. Use live SAP ADT retrieval via _retrieve_live_actuals."
        )

    @staticmethod
    def _mask_token(val: Any, prefix: str) -> str:
        digest = hashlib.sha256(str(val).encode("utf-8")).hexdigest()[:6].upper()
        return f"{prefix}_{digest}"

    def apply_privacy_policy(
        self,
        rows: List[Dict[str, Any]],
        classified_model: ClassifiedModel,
        policy: LlmDataSharingPolicy,
    ) -> Dict[str, Any]:
        """
        Applies admin-controlled masking & exclusion to produce a sanitized
        statistical profile (and optionally masked sample rows if explicitly approved).
        """
        field_map = {f.technical_name: f for f in classified_model.fields}
        masked_fields: List[str] = []
        excluded_fields: List[str] = []

        for f in classified_model.fields:
            if f.is_hidden:
                continue
            cat = f.dimension_category
            lbl = (f.label or f.technical_name).lower()
            is_emp = any(k in lbl for k in ("employee", "sales_rep", "person", "user", "created_by"))
            if policy.exclude_sensitive_fields and any(k in lbl for k in ("email", "phone", "iban", "ssn", "tax_id", "password")):
                excluded_fields.append(f.technical_name)
            elif policy.mask_customer_ids and cat == DimensionCategory.PARTNER and not is_emp:
                masked_fields.append(f.technical_name)
            elif policy.mask_employee_ids and is_emp:
                masked_fields.append(f.technical_name)
            elif policy.mask_document_ids and cat == DimensionCategory.DOCUMENT and f.is_key:
                masked_fields.append(f.technical_name)

        sanitized_rows: List[Dict[str, Any]] = []
        for r in rows:
            out = {}
            for k, v in r.items():
                if k.startswith("__") or k in excluded_fields:
                    continue
                if k in masked_fields and v is not None:
                    f_meta = field_map.get(k)
                    pref = "CUST" if f_meta and f_meta.dimension_category == DimensionCategory.PARTNER else "DOC"
                    out[k] = self._mask_token(v, pref)
                else:
                    out[k] = v
            sanitized_rows.append(out)

        # Hard security invariant: raw/actual SAP rows are NEVER permitted to leave the backend for an LLM,
        # regardless of caller-supplied policy flags.
        enforced_policy = policy.model_copy(
            update={"allow_raw_rows_to_llm": False, "admin_approved_for_llm": False}
        )

        return {
            "policy": enforced_policy.model_dump(),
            "masked_fields": masked_fields,
            "excluded_fields": excluded_fields,
            "llm_rows_exposed": 0,
            "sanitized_rows_preview": [],
            "statistical_profile_allowed": enforced_policy.allow_llm_statistical_profile,
        }
