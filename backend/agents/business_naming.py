"""
Business-Oriented Chart & KPI Naming + Validation Service.

Converts technical CDS field names/labels into clean, executive-ready business
titles and descriptions while preserving all underlying technical mappings
(`technicalMeasureName`, `technicalDimensionName`).

Strictly metadata-only: zero data rows ever leave the backend.
"""

from __future__ import annotations
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from agents.classifier import ClassifiedField, ClassifiedModel, DimensionCategory
from clients.llm_client import AIExecutionTraceEntry, generate_recommendation_with_meta

logger = logging.getLogger("business_naming")

GENERIC_BAD_TITLES = {"chart 1", "chart", "analysis chart", "data overview", "untitled", "new chart"}

_ABBREV_MAP = {
    "amt": "Amount",
    "qty": "Quantity",
    "org": "Organization",
    "grp": "Group",
    "doc": "Document",
    "cust": "Customer",
    "mat": "Material",
    "prod": "Product",
    "div": "Division",
    "distr": "Distribution",
    "chan": "Channel",
    "pct": "%",
    "avg": "Average",
    "num": "Number",
    "cnt": "Count",
    "val": "Value",
    "rev": "Revenue",
    "disc": "Discount",
}


def _split_camel_and_underscores(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^(ZI_|I_|C_|Z_|CDS_|ZV_)+", "", s, flags=re.IGNORECASE)
    s = s.replace("_", " ")
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return re.sub(r"\s+", " ", s).strip()


def contains_technical_token(text: str, technical_names: Optional[List[str]] = None) -> bool:
    """Return True if text exposes raw CamelCase/underscore CDS technical identifiers."""
    if not text:
        return True
    s = str(text).strip()
    if s.lower() in GENERIC_BAD_TITLES:
        return True
    if "_" in s or re.search(r"\b(ZI|I|C|Z)_[A-Z0-9_]+\b", s, re.IGNORECASE):
        return True
    # Detect unspaced PascalCase/camelCase technical tokens (e.g., SalesOrganization, NetAmountInEUR)
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9]+", s):
        if re.search(r"[a-z][A-Z]", tok) and len(tok) >= 8:
            return True
    for tn in (technical_names or []):
        if tn and len(tn) >= 6 and ("_" in tn or re.search(r"[a-z][A-Z]", tn)) and tn.lower() in s.lower():
            return True
    return False


def humanize_cds_label(
    raw_label: Optional[str],
    technical_name: str,
    semantic_type: Optional[str] = None,
    role: Optional[str] = None,
) -> str:
    """Convert a CDS label or technical name into a clean business-friendly label."""
    cand = (raw_label or "").strip()
    if not cand or cand.lower() == technical_name.lower() or "_" in cand or re.search(r"[a-z][A-Z]|[A-Z]{2}[a-z]{2}", cand):
        cand = _split_camel_and_underscores(cand or technical_name)

    # Remove technical currency/unit suffixes like "In EUR", "In USD", "In Transaction Currency"
    cand = re.sub(r"\bIn\s+(EUR|USD|GBP|INR|JPY|CHF|CAD|AUD|Transaction\s+Currency|Company\s+Code\s+Currency)\b", "", cand, flags=re.IGNORECASE).strip()
    # "Product Hierarchy L1Name" -> "Product Line"
    cand = re.sub(r"(?<=\d)\s?Name$", "", cand)
    cand = re.sub(r"\bHierarchy L1$", "Line", cand)
    cand = re.sub(r"\s+", " ", cand)

    words = []
    for w in cand.split():
        low = w.lower()
        if low in _ABBREV_MAP:
            words.append(_ABBREV_MAP[low])
        elif len(w) <= 3 and w.isupper():
            words.append(w)
        else:
            words.append(w[0].upper() + w[1:])
    clean = " ".join(words).strip()

    low_clean = clean.lower()
    low_tech = technical_name.lower()

    # Semantic business terminology refinements (only when supported by actual field meaning)
    if role == "measure":
        if ("netamount" in low_tech or "net amount" in low_clean or "netordervalue" in low_tech or "netbilledvalue" in low_tech) and "cost" not in low_clean:
            return "Net Sales Revenue"
        if "grossamount" in low_tech or "gross amount" in low_clean:
            return "Gross Sales Value"
        if "grossmargin" in low_tech or "gross margin" in low_clean:
            return "Gross Margin %" if ("pct" in low_tech or "percentage" in low_tech or semantic_type == "ratio") else "Gross Margin"
        if "return" in low_tech and ("amount" in low_tech or "value" in low_tech):
            return "Returns Value"
        if "billedquantity" in low_tech or "billed quantity" in low_clean:
            return "Sales Volume" if semantic_type == "quantity" else "Billed Quantity"
        if "orderquantity" in low_tech or "order quantity" in low_clean:
            return "Order Volume"
        if "costamount" in low_tech or "cost amount" in low_clean:
            return "Cost of Goods Sold"
        if "discountamount" in low_tech or "discount amount" in low_clean:
            return "Discount Value"
        if "taxamount" in low_tech or "tax amount" in low_clean:
            return "Tax Value"
    else:
        if "soldtoparty" in low_tech or "sold to party" in low_clean:
            return "Customer"
        if "payerparty" in low_tech:
            return "Payer"
        if "shiptoparty" in low_tech:
            return "Ship-To Customer"
        if "billingdocumentdate" in low_tech or "billing document date" in low_clean:
            return "Billing Date"
        if "billingdocumenttype" in low_tech:
            return "Billing Document Type"
        if "billingdocument" in low_tech and "item" not in low_tech and "date" not in low_tech and "type" not in low_tech:
            return "Billing Documents"
        if "sddocumentcategory" in low_tech:
            return "Sales Document Category"
        if "calendaryearmonth" in low_tech or "yearmonth" in low_tech:
            return "Month"
        if "calendaryear" in low_tech:
            return "Year"

    return clean or technical_name


def clean_dashboard_text(value: Any, max_len: int, technical_names: Optional[List[str]] = None) -> Optional[str]:
    """Return LLM text that is fit for a customer-facing dashboard, or None when it is not."""
    text = re.sub(r"\s+", " ", str(value or "")).strip().rstrip(".")
    if len(text) < 4 or len(text) > max_len or contains_technical_token(text, technical_names):
        return None
    return text


def business_model_name(raw: Optional[str], fallback: str = "Business Performance") -> str:
    """
    Turn a CDS description into a topic customers understand:
    "SP: Sales Analysis Flat (reconciliation only)" -> "Sales Analysis".
    """
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(raw or ""))
    text = re.sub(r"^\s*[A-Z0-9]{1,5}\s*[:\-]\s+", "", text)
    if "_" in text:
        return fallback
    text = re.sub(r"\b(CDS|DDIC|flat|view|query|cube|consumption|basic|interface|entity|test|copy|v\d+)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", _split_camel_and_underscores(text)).strip(" -:,")
    return text if len(text) >= 4 else fallback


def _validate_business_title(
    title: str,
    measure: ClassifiedField,
    dimension: Optional[ClassifiedField],
) -> bool:
    """Validate that a generated title is clean, non-technical, and does not fabricate unsupported claims."""
    cleaned_title = title.strip()
    if len(cleaned_title) < 4 or len(cleaned_title) > 60:
        return False
    # Descriptive enterprise titles only — reject conversational questions
    if cleaned_title.endswith("?") or re.match(r"^(which|how|what|where|why|who|when)\b", cleaned_title, re.IGNORECASE):
        return False
    tech_names = [measure.technical_name] + ([dimension.technical_name] if dimension else [])
    if contains_technical_token(title, tech_names):
        return False

    low_title = title.lower()
    m_context = f"{measure.technical_name} {measure.label or ''} {measure.description or ''} {measure.semantic_type or ''}".lower()

    # Prevent unsupported business claims
    if ("profit" in low_title or "margin" in low_title) and not any(k in m_context for k in ("profit", "margin")):
        return False
    if "revenue" in low_title and not any(k in m_context for k in ("revenue", "net", "sales", "billing", "amount", "value")):
        return False
    if "return" in low_title and "return" not in m_context:
        return False

    return True


def build_deterministic_chart_title(
    measure: ClassifiedField,
    dimension: Optional[ClassifiedField],
    chart_type: str,
    aggregation: str = "SUM",
    secondary_measure: Optional[ClassifiedField] = None,
    second_dimension: Optional[ClassifiedField] = None,
) -> Tuple[str, str]:
    """Generate a clean, business-friendly (title, description) pair from CDS metadata."""
    m_name = humanize_cds_label(measure.label, measure.technical_name, measure.semantic_type, role="measure")
    if aggregation == "COUNT_DISTINCT" or measure.semantic_type == "count":
        if not m_name.lower().startswith("number of"):
            m_name = f"{m_name} Count" if not m_name.endswith("s") else m_name

    d_name = humanize_cds_label(dimension.label, dimension.technical_name, dimension.semantic_type, role="dimension") if dimension else ""
    d_low = (dimension.technical_name.lower() if dimension else "")

    is_time = bool(
        dimension and (
            dimension.dimension_category == DimensionCategory.TIME
            or chart_type in ("line", "area")
            or any(t in d_low for t in ("date", "month", "year", "quarter"))
        )
    )

    if second_dimension:
        d2_name = humanize_cds_label(second_dimension.label, second_dimension.technical_name, second_dimension.semantic_type, role="dimension")
        title = f"{m_name} by {d_name} and {d2_name}"
        desc = f"Shows where {m_name.lower()} is high or low by {d_name.lower()} and {d2_name.lower()}."
    elif chart_type == "waterfall" and d_name:
        title = f"Change in {m_name} by {d_name}"
        desc = f"Shows which {d_name.lower()} raised or lowered {m_name.lower()} against the prior year."
    elif is_time:
        prefix = "Quarterly" if "quarter" in d_low else ("Monthly" if any(t in d_low for t in ("month", "date")) else "")
        if secondary_measure:
            sec_name = humanize_cds_label(secondary_measure.label, secondary_measure.technical_name, secondary_measure.semantic_type, role="measure")
            title = f"{prefix} {m_name} & {sec_name} Trend".strip()
            desc = f"Tracks {m_name.lower()} alongside {sec_name.lower()} over time."
        else:
            title = f"{prefix} {m_name} Trend".strip()
            desc = f"Tracks {m_name.lower()} progression across {d_name.lower() or 'time periods'}."
    elif chart_type in ("donut", "pie"):
        title = f"{m_name} Distribution by {d_name}" if d_name else f"{m_name} Composition"
        desc = f"Shows the proportional share of {m_name.lower()} across {d_name.lower() or 'categories'}."
    elif chart_type == "table":
        title = f"{m_name} Breakdown by {d_name}" if d_name else f"{m_name} Detail Summary"
        desc = f"Provides granular {m_name.lower()} figures grouped by {d_name.lower() or 'key dimensions'}."
    else:
        title = f"{m_name} by {d_name}" if d_name else m_name
        desc = f"Compares {aggregation.lower()} {m_name.lower()} across {d_name.lower() or 'categories'}."

    return re.sub(r"\s+", " ", title).strip(), desc


def build_business_kpi_title(
    measure: ClassifiedField,
    aggregation: str = "SUM",
    candidate_title: Optional[str] = None,
) -> str:
    """Return a clean, business-oriented KPI title grounded in measure metadata."""
    if candidate_title and _validate_business_title(candidate_title, measure, None):
        return candidate_title.strip()
    m_name = humanize_cds_label(measure.label, measure.technical_name, measure.semantic_type, role="measure")
    if aggregation == "COUNT_DISTINCT" or measure.semantic_type == "count":
        return m_name if m_name.lower().startswith(("number of", "total")) else f"Total {m_name}"
    if aggregation == "AVG" or measure.semantic_type == "ratio":
        return m_name if m_name.lower().startswith(("average", "avg")) else f"Average {m_name}" if measure.semantic_type != "ratio" else m_name
    if not m_name.lower().startswith("total"):
        return f"Total {m_name}"
    return m_name


def detect_business_domain(model: ClassifiedModel) -> str:
    """Infer business domain (sales, finance, hr, procurement, general) from CDS metadata."""
    blob = " ".join([
        model.model_id or "",
        model.display_name or "",
        model.description or "",
        *(f.technical_name + " " + (f.label or "") for f in model.fields if not f.is_hidden),
    ]).lower()
    if any(k in blob for k in ("purchase", "procurement", "vendor", "supplier", "spend", "po_")):
        return "procurement"
    if any(k in blob for k in ("employee", "headcount", "attrition", "salary", "hr_", "personnel", "orgunit")):
        return "hr"
    if any(k in blob for k in ("glaccount", "generalledger", "balance", "costcenter", "profitcenter", "journal", "fiscal")):
        return "finance"
    if any(k in blob for k in ("sales", "billing", "invoice", "customer", "soldtoparty", "revenue", "order")):
        return "sales"
    return "general"


def build_grounded_chart_insight(
    measure: ClassifiedField,
    dimension: Optional[ClassifiedField],
    understanding: Optional[Any] = None,
) -> str:
    """Generate a data-grounded insight from DataUnderstandingReport without fabricating numbers."""
    if not understanding or not dimension:
        return ""
    m_name = humanize_cds_label(measure.label, measure.technical_name, measure.semantic_type, role="measure")
    d_name = humanize_cds_label(dimension.label, dimension.technical_name, dimension.semantic_type, role="dimension")
    dp = next((d for d in (understanding.dimension_profiles or []) if d.technical_name == dimension.technical_name), None)
    if dp and dp.top_values:
        top_v = dp.top_values[0]
        return f"Top {d_name} segment '{top_v.get('value')}' accounts for {top_v.get('count')} records across {dp.cardinality} distinct {d_name.lower()} categories for {m_name.lower()}."
    return ""


def enrich_chart_titles_with_llm(
    charts: List[Any],
    model: ClassifiedModel,
) -> Optional[AIExecutionTraceEntry]:
    """
    Use the LLM (metadata-only) to refine recommended chart businessTitle & businessDescription,
    validating every title and falling back deterministically if unavailable or invalid.
    """
    if not charts:
        return

    meas_map = {m.technical_name.lower(): m for m in model.measures}
    dim_map = {d.technical_name.lower(): d for d in [*model.time_dimensions, *model.dimensions, *model.fields]}

    # First ensure every chart has a clean deterministic baseline
    payload_items = []
    for ch in charts:
        m_obj = meas_map.get((ch.measure or "").lower())
        d_key = (ch.dimensions or [""])[0].lower()
        d_obj = dim_map.get(d_key)
        sec_obj = meas_map.get((ch.secondary_measure or "").lower()) if ch.secondary_measure else None

        if m_obj:
            det_title, det_desc = build_deterministic_chart_title(
                m_obj, d_obj, ch.chart_type, ch.aggregation, sec_obj
            )
            ch.technicalMeasureName = m_obj.technical_name
            ch.technicalDimensionName = d_obj.technical_name if d_obj else (ch.dimensions[0] if ch.dimensions else None)
            ch.businessTitle = det_title
            ch.businessDescription = det_desc
            ch.title = det_title
            ch.business_purpose = det_desc

            payload_items.append({
                "chart_id": ch.chart_id,
                "chart_type": ch.chart_type,
                "aggregation": ch.aggregation,
                "measure": {
                    "technical_name": m_obj.technical_name,
                    "label": m_obj.label,
                    "description": m_obj.description or m_obj.label,
                    "semantic_type": m_obj.semantic_type,
                },
                "dimension": {
                    "technical_name": d_obj.technical_name,
                    "label": d_obj.label,
                    "description": d_obj.description or d_obj.label,
                    "category": d_obj.dimension_category.value if d_obj.dimension_category else "other",
                } if d_obj else None,
            })

    if not payload_items:
        return None

    system_prompt = (
        "You are an SAP Analytics Cloud BI Architect.\n"
        "Generate concise, descriptive enterprise `businessTitle` (3-8 words, max 60 characters) "
        "and a 1-sentence `businessDescription` for each chart.\n"
        "Rules:\n"
        "1. NEVER use conversational questions (no 'Which...', 'How...', 'What...', or '?').\n"
        "2. Lead with the measure followed by the dimension (e.g., 'Sales Revenue by Region', "
        "'Gross Margin by Product Category', 'Sales Revenue by Customer', 'Monthly Net Sales Performance').\n"
        "3. Use 'Monthly', 'Quarterly', or 'Yearly' for time-based analysis.\n"
        "4. NEVER include raw technical CDS field names, CamelCase tokens, underscores, or generic titles like 'Performance Analysis'.\n"
        "5. Do NOT claim profit, margin, or revenue unless the measure metadata supports it, and do NOT invent conclusions.\n"
        "6. Return ONLY JSON: {\"charts\": [{\"chart_id\": ..., \"businessTitle\": ..., \"businessDescription\": ...}]}."
    )
    user_prompt = f"Charts:\n{json.dumps(payload_items, indent=2)}"
    trace = AIExecutionTraceEntry(component_name="chart_titles", status="fallback")
    try:
        llm_res = generate_recommendation_with_meta(system_prompt, user_prompt)
        trace.latency_ms = llm_res.latency_ms
        trace.attempts = llm_res.attempts
        trace.fallback_used = llm_res.fallback_used
        trace.error_category = llm_res.error_category
        res = json.loads(llm_res.generated_text) if (llm_res.success and llm_res.generated_text) else None
        items = res.get("charts") if isinstance(res, dict) else None
        if not isinstance(items, list):
            return trace
        by_id = {str(it.get("chart_id")): it for it in items if isinstance(it, dict)}
        applied = 0
        for ch in charts:
            it = by_id.get(ch.chart_id)
            if not it:
                continue
            cand_title = str(it.get("businessTitle") or "").strip()
            cand_desc = str(it.get("businessDescription") or "").strip()
            m_obj = meas_map.get((ch.measure or "").lower())
            d_obj = dim_map.get(((ch.dimensions or [""])[0]).lower())
            if m_obj and _validate_business_title(cand_title, m_obj, d_obj):
                ch.businessTitle = cand_title
                ch.title = cand_title
                applied += 1
                if cand_desc and not contains_technical_token(cand_desc):
                    ch.businessDescription = cand_desc
                    ch.business_purpose = cand_desc
        if applied > 0:
            trace.provider = llm_res.provider
            trace.model = llm_res.model
            trace.status = "success"
    except Exception as exc:
        logger.debug("LLM chart title enrichment skipped (%s); using deterministic business titles.", exc)
        trace.error_category = "parse_or_runtime_error"
    return trace
