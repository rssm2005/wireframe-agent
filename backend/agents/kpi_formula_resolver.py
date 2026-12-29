"""
Metadata-Grounded KPI Formula Resolution Engine (Model-Agnostic).

Resolves, validates, and audits formulas and aggregation contracts for any
recommended KPI across ANY SAP S/4HANA CDS model using ONLY sanitized metadata.

Rules:
- Zero model-specific hardcoding.
- Zero actual or synthetic business records touched or sent to any LLM.
- Never assumes a fixed 90-day reporting period for DSO/DPO/DIO.
- Never averages percentages without established weighting semantics.
- Never fabricates formulas or substitutes incompatible currency/unit measures.
- Preserves unverified/invalid KPIs honestly with exact missing dependencies.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from agents.calculated_measures import (
    FormulaEngine,
    is_currency_field_metadata,
    is_percentage_field_metadata,
    safe_eval_ast,
)
from agents.classifier import Additivity, ClassifiedField, ClassifiedModel


SUPPORTED_METHODS = {
    "direct_sum",
    "direct_avg",
    "direct_count",
    "distinct_count",
    "weighted_average",
    "post_aggregation_ratio",
    "percentage_ratio",
    "variance_percentage",
    "time_dependent_ratio",
    "unresolved",
}


class KPIFormulaResolution(BaseModel):
    """Structured diagnostic and execution contract for a single KPI."""

    kpi_name: str
    technical_field_name: str
    business_description: str = ""
    data_type: str = "unknown"
    classification: str = "unknown"
    aggregation_behavior: str = "UNVERIFIED"
    calculation_method: str = "unresolved"
    formula: Optional[str] = None
    numerator_field: Optional[str] = None
    denominator_field: Optional[str] = None
    weight_field: Optional[str] = None
    period_days_field: Optional[str] = None
    dependencies: List[str] = Field(default_factory=list)
    currency_compatible: bool = True
    unit_compatible: bool = True
    output_currency: Optional[str] = None
    output_unit: Optional[str] = None
    verification_status: str = "unverified"  # verified | warning | unverified | invalid
    rejection_reason: Optional[str] = None
    notes: List[str] = Field(default_factory=list)


def _tokens(text: str) -> str:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or ""))
    return re.sub(r"[^a-z0-9]+", " ", spaced.lower()).strip()


def _is_dso_like(kpi_name: str, field: Optional[ClassifiedField]) -> bool:
    txt = f"{_tokens(kpi_name)} {_tokens(field.technical_name if field else '')} {_tokens(field.label if field else '')}"
    return bool(re.search(r"\b(dso|days sales outstanding|dpo|days payable outstanding|dio|days inventory outstanding)\b", txt))


def _is_pct_or_ratio_intent(kpi_name: str, field: Optional[ClassifiedField], unit: Optional[str], format_hint: Optional[str]) -> bool:
    if (format_hint or "").lower() in ("percent", "ratio"):
        return True
    if (unit or "").strip() == "%":
        return True
    if field and (field.semantic_type == "ratio" or is_percentage_field_metadata(field)):
        return True
    txt = _tokens(kpi_name)
    return bool(re.search(r"\b(pct|percent|percentage|ratio|rate|utilisation|utilization|achievement|effectiveness|index|vs target)\b", txt))


def _extract_ratio_operands(formula: str) -> Tuple[Optional[str], Optional[str]]:
    """Best-effort extraction of primary numerator and denominator field names from a ratio formula."""
    m = re.search(
        r"(?:SUM|AVG|COUNT_DISTINCT|COUNT)?\s*\(?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)?\s*/\s*(?:SUM|AVG|COUNT_DISTINCT|COUNT)?\s*\(?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)?",
        formula or "",
        re.IGNORECASE,
    )
    if m:
        return m.group(1), m.group(2)
    return None, None


def _currency_signature(field: ClassifiedField) -> Tuple[Optional[str], Optional[str]]:
    """Return (fixed_currency_code, currency_ref_field)."""
    u = (field.unit or "").strip().upper()
    if u in {"EUR", "USD", "GBP", "INR", "JPY", "CHF", "AUD", "CAD"}:
        return u, None
    c_ref = (field.currency_field or "").strip().upper() or None
    return None, c_ref


def _are_fields_currency_compatible(a: ClassifiedField, b: ClassifiedField) -> Tuple[bool, Optional[str]]:
    a_is_curr = is_currency_field_metadata(a)
    b_is_curr = is_currency_field_metadata(b)
    if not a_is_curr and not b_is_curr:
        return True, None
    if a_is_curr != b_is_curr:
        return False, f"Incompatible types: '{a.technical_name}' and '{b.technical_name}' mix currency and non-currency measures."
    af, ar = _currency_signature(a)
    bf, br = _currency_signature(b)
    if af and bf and af != bf:
        return False, f"Incompatible currencies: '{a.technical_name}' ({af}) vs '{b.technical_name}' ({bf})."
    if ar and br and ar != br:
        return False, f"Incompatible currency references: '{a.technical_name}' ({ar}) vs '{b.technical_name}' ({br})."
    if (af and not bf and not br) or (bf and not af and not ar):
        return False, f"Missing currency reference on one operand ('{a.technical_name}' vs '{b.technical_name}')."
    if af and br or bf and ar:
        return False, f"Cannot mix fixed currency and variable transaction currency ('{a.technical_name}' vs '{b.technical_name}')."
    return True, None


def _find_period_days_field(model: ClassifiedModel) -> Optional[ClassifiedField]:
    """Search ONLY for an explicit reporting-period days field in CDS metadata (never assume 90 days)."""
    for f in model.fields:
        if f.is_hidden:
            continue
        t = f"{_tokens(f.technical_name)} {_tokens(f.label)}"
        if re.search(r"\b(period days|days in period|reporting days|horizon days|window days)\b", t):
            return f
    return None


def _resolve_dso_formula(
    kpi_name: str,
    field: Optional[ClassifiedField],
    model: ClassifiedModel,
    aggregation: Optional[str],
    reporting_period_days: Optional[int],
) -> KPIFormulaResolution:
    """Resolve DSO/DPO/DIO without ever assuming a fixed 90-day period or blindly summing/averaging."""
    measures = [m for m in model.measures if not m.is_hidden]
    rec_field = next(
        (m for m in measures if re.search(r"\b(receivable|open ar|accounts receivable|ar balance|ending ar)\b", f"{_tokens(m.technical_name)} {_tokens(m.label)}") and is_currency_field_metadata(m)),
        None,
    )
    sales_field = next(
        (m for m in measures if re.search(r"\b(credit sales|net sales|revenue|billed amount|gross sales)\b", f"{_tokens(m.technical_name)} {_tokens(m.label)}") and is_currency_field_metadata(m)),
        None,
    )
    period_field = _find_period_days_field(model)

    base = KPIFormulaResolution(
        kpi_name=kpi_name,
        technical_field_name=field.technical_name if field else "",
        business_description=(field.description or field.label) if field else "",
        data_type=field.data_type if field else "unknown",
        classification=field.role.value if field else "unknown",
        output_unit="days",
    )

    if rec_field and sales_field:
        compat_ok, compat_err = _are_fields_currency_compatible(rec_field, sales_field)
        if not compat_ok:
            base.currency_compatible = False
            base.verification_status = "invalid"
            base.rejection_reason = compat_err
            base.dependencies = [rec_field.technical_name, sales_field.technical_name]
            return base

        if period_field is not None:
            base.numerator_field = rec_field.technical_name
            base.denominator_field = sales_field.technical_name
            base.period_days_field = period_field.technical_name
            base.dependencies = [rec_field.technical_name, sales_field.technical_name, period_field.technical_name]
            base.formula = f"(SUM({rec_field.technical_name}) / SUM({sales_field.technical_name})) * MAX({period_field.technical_name})"
            base.aggregation_behavior = "FORMULA"
            base.calculation_method = "time_dependent_ratio"
            base.verification_status = "verified"
            base.notes.append("Resolved DSO from compatible receivables, credit sales, and explicit period-days metadata.")
            return base

        if reporting_period_days is not None and reporting_period_days > 0:
            base.numerator_field = rec_field.technical_name
            base.denominator_field = sales_field.technical_name
            base.dependencies = [rec_field.technical_name, sales_field.technical_name]
            base.formula = f"(SUM({rec_field.technical_name}) / SUM({sales_field.technical_name})) * {int(reporting_period_days)}"
            base.aggregation_behavior = "FORMULA"
            base.calculation_method = "time_dependent_ratio"
            base.verification_status = "verified"
            base.notes.append(f"Resolved DSO using explicit caller-supplied reporting period of {int(reporting_period_days)} days.")
            return base

        base.numerator_field = rec_field.technical_name
        base.denominator_field = sales_field.technical_name
        base.dependencies = [rec_field.technical_name, sales_field.technical_name]
        base.verification_status = "unverified"
        base.rejection_reason = (
            "Missing explicit reporting period days (CDS metadata has no period-days field and none was specified); "
            "refusing to assume a fixed 90-day period."
        )
        return base

    # Check if CDS model provides a standalone DSO field with explicitly verified semantics
    if field is not None and (aggregation or "").upper() == "AVG" and (field.annotations or {}).get("Aggregation.verified") is True:
        base.dependencies = [field.technical_name]
        base.aggregation_behavior = "AVG"
        base.calculation_method = "direct_avg"
        base.verification_status = "verified"
        base.notes.append("Standalone precomputed DSO field with verified AVG annotation.")
        return base

    missing = []
    if not rec_field:
        missing.append("receivables balance measure")
    if not sales_field:
        missing.append("credit sales/revenue measure")
    if period_field is None and not reporting_period_days:
        missing.append("explicit reporting period days")
    base.verification_status = "unverified"
    base.rejection_reason = (
        f"Cannot verify DSO calculation; missing: {', '.join(missing)}. "
        "Refusing to assume a fixed 90-day period or aggregate DSO via arbitrary SUM/AVG."
    )
    if field is not None:
        base.dependencies = [field.technical_name]
    return base


def _find_compatible_ratio_pair(
    kpi_name: str,
    model: ClassifiedModel,
) -> Tuple[Optional[ClassifiedField], Optional[ClassifiedField], Optional[str]]:
    """
    Generically discover an unambiguous, currency/unit-compatible (numerator, denominator)
    measure pair for common enterprise percentage KPIs without hardcoding CDS model names.
    """
    measures = [m for m in model.measures if not m.is_hidden]
    k_tok = _tokens(kpi_name)

    def _find_by(pattern: str) -> Optional[ClassifiedField]:
        matches = [
            m for m in measures
            if re.search(pattern, f"{_tokens(m.technical_name)} {_tokens(m.label)}")
            and not is_percentage_field_metadata(m)
        ]
        return matches[0] if len(matches) == 1 else None

    if "vs target" in k_tok or "achievement" in k_tok or "attainment" in k_tok:
        actual = _find_by(r"\b(actual|collected|achieved|billed|realized)\b")
        target = _find_by(r"\b(target|plan|quota|budget)\b")
        if actual and target:
            ok, err = _are_fields_currency_compatible(actual, target)
            return (actual, target, None) if ok else (None, None, err)
        return None, None, "Missing unique actual numerator or target/plan denominator measure."

    if "utilisation" in k_tok or "utilization" in k_tok:
        used = _find_by(r"\b(used|exposed|exposure|outstanding|open ar|utilized|utilised)\b")
        limit = _find_by(r"\b(limit|capacity|allocated|maximum|credit limit)\b")
        if used and limit:
            ok, err = _are_fields_currency_compatible(used, limit)
            return (used, limit, None) if ok else (None, None, err)
        return None, None, "Missing unique exposure/used numerator or limit/capacity denominator measure."

    if "effectiveness" in k_tok or "collection rate" in k_tok:
        collected = _find_by(r"\b(actual collected|collected amount|collections|receipts)\b")
        collectible = _find_by(r"\b(total collectible|collectible|due amount|open receivable|beginning ar)\b")
        if collected and collectible:
            ok, err = _are_fields_currency_compatible(collected, collectible)
            return (collected, collectible, None) if ok else (None, None, err)
        return None, None, "Missing required collectible numerator/denominator definitions (e.g., Beginning AR, Credit Sales, Ending AR)."

    return None, None, None


def resolve_kpi_formula(
    kpi_name: str,
    source_measure: str,
    model: ClassifiedModel,
    *,
    aggregation: Optional[str] = None,
    formula: Optional[str] = None,
    weight_field: Optional[str] = None,
    unit: Optional[str] = None,
    format_hint: Optional[str] = None,
    reporting_period_days: Optional[int] = None,
) -> KPIFormulaResolution:
    """Resolve and validate the exact formula contract for any KPI against `ClassifiedModel`."""
    field_map = {f.technical_name: f for f in model.fields if not f.is_hidden}
    field = field_map.get(source_measure)
    agg_u = (aggregation or (field.aggregation if field else None) or "SUM").upper()

    base = KPIFormulaResolution(
        kpi_name=kpi_name,
        technical_field_name=source_measure,
        business_description=(field.description or field.label) if field else "",
        data_type=field.data_type if field else "unknown",
        classification=field.role.value if field else "unknown",
        output_unit=unit or (field.unit if field else None),
    )

    # 1. DSO / DPO / DIO — strict period-grounded resolution (never assume 90 days),
    #    unless the CDS view itself defines the formula.
    own_formula = (field.calculation or {}).get("formula") if field else None
    if _is_dso_like(kpi_name, field) and not (formula and formula == own_formula):
        return _resolve_dso_formula(kpi_name, field, model, agg_u, reporting_period_days)

    # 2. Explicit formula provided -> validate syntax, fields, currency/unit compatibility
    if formula and formula.strip():
        f_str = formula.strip()
        idents = FormulaEngine.extract_identifiers(f_str)
        base.formula = f_str
        base.dependencies = idents
        num, den = _extract_ratio_operands(f_str)
        base.numerator_field = num
        base.denominator_field = den

        try:
            norm = FormulaEngine.AGG_PATTERN.sub(lambda m: m.group(2), f_str)
            safe_eval_ast(norm, {tok: 100.0 for tok in idents})
        except Exception as exc:
            base.verification_status = "invalid"
            base.rejection_reason = f"Invalid formula syntax: {exc}"
            return base

        compat = FormulaEngine.validate_measure_compatibility(f_str, model)
        base.output_currency = compat.get("outputCurrency")
        base.output_unit = compat.get("outputUnit") or base.output_unit
        base.notes.extend(compat.get("validationWarnings") or [])

        c_status = compat.get("validationStatus", "valid")
        if c_status == "invalid":
            base.verification_status = "invalid"
            base.currency_compatible = not any("currenc" in e.lower() for e in compat.get("validationErrors", []))
            base.unit_compatible = not any("unit" in e.lower() for e in compat.get("validationErrors", []))
            base.rejection_reason = "; ".join(compat.get("validationErrors", []))
            return base

        f_nospace = f_str.replace(" ", "")
        base.aggregation_behavior = "FORMULA"
        if "-" in f_nospace and "/" in f_nospace and "*100" in f_nospace:
            base.calculation_method = "variance_percentage"
        elif "/" in f_nospace and "*100" in f_nospace:
            base.calculation_method = "percentage_ratio"
        elif "/" in f_nospace:
            base.calculation_method = "post_aggregation_ratio"
        else:
            base.calculation_method = "post_aggregation_ratio"

        if c_status == "unverified":
            base.verification_status = "unverified"
            base.rejection_reason = "; ".join(compat.get("validationWarnings", [])) or "Currency/unit metadata incomplete."
        elif c_status == "warning":
            base.verification_status = "warning"
        else:
            base.verification_status = "verified"
        return base

    # 3. Missing source field when no formula exists
    if field is None:
        base.verification_status = "invalid"
        base.rejection_reason = f"Source measure '{source_measure}' does not exist in CDS model '{model.model_id}'."
        return base

    # 4. Weighted average when explicit weight_field exists
    if weight_field:
        w_field = field_map.get(weight_field)
        if not w_field:
            base.verification_status = "invalid"
            base.dependencies = [source_measure, weight_field]
            base.rejection_reason = f"Weight field '{weight_field}' does not exist in CDS model '{model.model_id}'."
            return base
        base.weight_field = weight_field
        base.dependencies = [source_measure, weight_field]
        base.formula = f"SUM({source_measure} * {weight_field}) / SUM({weight_field})"
        base.aggregation_behavior = "WEIGHTED_AVG"
        base.calculation_method = "weighted_average"
        base.verification_status = "verified"
        return base

    # 5. Percentage / ratio KPIs without explicit formula
    is_pct_intent = _is_pct_or_ratio_intent(kpi_name, field, unit, format_hint)
    if is_pct_intent or field.additivity == Additivity.NON_ADDITIVE:
        if agg_u == "SUM":
            # Try discovering a genuine, compatible (numerator, denominator) pair from metadata
            num_f, den_f, pair_err = _find_compatible_ratio_pair(kpi_name, model)
            if num_f and den_f:
                base.numerator_field = num_f.technical_name
                base.denominator_field = den_f.technical_name
                base.dependencies = [num_f.technical_name, den_f.technical_name]
                base.formula = f"(SUM({num_f.technical_name}) / SUM({den_f.technical_name})) * 100"
                base.aggregation_behavior = "FORMULA"
                base.calculation_method = "percentage_ratio"
                base.output_unit = "%"
                base.verification_status = "verified"
                base.notes.append("Derived verified post-aggregation ratio from compatible CDS metadata measures.")
                return base
            base.dependencies = [source_measure]
            base.verification_status = "unverified"
            base.rejection_reason = pair_err or (
                f"Non-additive/percentage measure '{source_measure}' cannot use SUM without verified numerator/denominator or weighting field."
            )
            return base

        if agg_u == "AVG" and is_pct_intent:
            # Never silently average percentages without established weighting semantics
            num_f, den_f, pair_err = _find_compatible_ratio_pair(kpi_name, model)
            if num_f and den_f:
                base.numerator_field = num_f.technical_name
                base.denominator_field = den_f.technical_name
                base.dependencies = [num_f.technical_name, den_f.technical_name]
                base.formula = f"(SUM({num_f.technical_name}) / SUM({den_f.technical_name})) * 100"
                base.aggregation_behavior = "FORMULA"
                base.calculation_method = "percentage_ratio"
                base.output_unit = "%"
                base.verification_status = "verified"
                base.notes.append("Upgraded percentage AVG to exact post-aggregation ratio SUM(numerator)/SUM(denominator)*100.")
                return base
            base.dependencies = [source_measure]
            base.verification_status = "unverified"
            base.rejection_reason = pair_err or (
                f"Percentage measure '{source_measure}' lacks established weighting semantics or numerator/denominator dependencies."
            )
            return base

    # 6. Direct verified aggregations
    base.dependencies = [source_measure]
    if agg_u == "COUNT":
        base.aggregation_behavior = "COUNT"
        base.calculation_method = "direct_count"
        base.formula = f"COUNT({source_measure})"
        base.verification_status = "verified"
        return base
    if agg_u == "COUNT_DISTINCT":
        base.aggregation_behavior = "COUNT_DISTINCT"
        base.calculation_method = "distinct_count"
        base.formula = f"COUNT_DISTINCT({source_measure})"
        base.verification_status = "verified"
        return base
    if agg_u == "AVG":
        base.aggregation_behavior = "AVG"
        base.calculation_method = "direct_avg"
        base.formula = f"AVG({source_measure})"
        base.verification_status = "verified"
        return base
    if agg_u == "SUM":
        base.aggregation_behavior = "SUM"
        base.calculation_method = "direct_sum"
        base.formula = f"SUM({source_measure})"
        base.verification_status = "verified"
        return base

    base.verification_status = "unverified"
    base.rejection_reason = f"Unsupported or undocumented aggregation '{agg_u}' for '{source_measure}'."
    return base
