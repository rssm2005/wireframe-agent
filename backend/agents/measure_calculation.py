"""
How each measure is combined over several records: added up, averaged, or calculated from
other measures. Decided once from CDS metadata, stored on the field, and used by the chart
and KPI recommendations as well as by the dashboard, so no chart is recommended that the
dashboard cannot calculate.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from agents.calculated_measures import FormulaEngine, safe_eval_ast
from agents.classifier import Additivity, ClassifiedField, ClassifiedModel

# Names that describe a ratio, an average or a duration. The dashboard has the same list
# (isNonAdditiveMetric in kpiEvaluation.js).
_NOT_SUMMABLE = re.compile(
    r"\b(pct|percent|percentage|rate|ratio|dso|dpo|dio|days|avg|average|utilisation|utilization|score|index|price)\b"
)
# SAP query functions that only guard against errors or drop the unit.
_WRAPPERS = re.compile(r"\b(NDIV0|NOERR|NODIM|SUM)\s*\(", re.IGNORECASE)


def _words(text: Optional[str]) -> str:
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or "")).lower()


def _is_summable(f: ClassifiedField) -> bool:
    if f.additivity == Additivity.NON_ADDITIVE or f.semantic_type in ("ratio", "duration", "percent", "average"):
        return False
    if (f.unit or "").strip() == "%":
        return False
    if f.additivity == Additivity.ADDITIVE and (f.semantic_type == "currency" or f.currency_field):
        return True
    return not _NOT_SUMMABLE.search(f"{_words(f.technical_name)} {_words(f.label)}")


def _declared_formula(f: ClassifiedField, model: ClassifiedModel) -> Optional[str]:
    """The view's own formula, rewritten over summed measures: SUM(A) / SUM(B) * 100."""
    raw = str((f.annotations or {}).get("AnalyticsDetails.query.formula") or "").strip().strip("'\"")
    if not raw:
        return None
    text = _WRAPPERS.sub("(", re.sub(r"\$projection\.|[:@\[\]]", "", raw, flags=re.IGNORECASE))
    by_name = {m.technical_name.lower(): m for m in model.measures if not m.is_hidden and m is not f}
    names = FormulaEngine.extract_identifiers(text)
    if not names or any(n.lower() not in by_name or not _is_summable(by_name[n.lower()]) for n in names):
        return None
    formula = re.sub(r"[A-Za-z_]\w*", lambda m: f"SUM({by_name[m.group(0).lower()].technical_name})", text)
    try:
        safe_eval_ast(FormulaEngine.AGG_PATTERN.sub(lambda m: m.group(2), formula), {
            by_name[n.lower()].technical_name: 100.0 + i for i, n in enumerate(names)
        })
    except ZeroDivisionError:
        pass
    except Exception:
        return None
    return None if FormulaEngine.validate_measure_compatibility(formula, model)["validationStatus"] == "invalid" else formula


def _derived_formula(f: ClassifiedField, model: ClassifiedModel) -> Optional[str]:
    """A ratio whose numerator and denominator can be identified in the metadata without doubt."""
    from agents.kpi_formula_resolver import resolve_kpi_formula

    name = f"{_words(f.technical_name)} {_words(f.label)}"
    res = resolve_kpi_formula(name, f.technical_name, model, aggregation="SUM")
    usable = res.verification_status == "verified" and res.numerator_field and res.denominator_field
    return res.formula if usable else None


def _declares_average(f: ClassifiedField) -> bool:
    a = f.annotations or {}
    declared = str(a.get("Aggregation.default") or a.get("DefaultAggregation") or f.aggregation or "")
    verified = str(a.get("Aggregation.verified", "")).strip().lower() not in ("false", "0", "no")
    return declared.strip().lstrip("#").upper() == "AVG" and verified


def measure_calculation(f: ClassifiedField, model: ClassifiedModel) -> Dict[str, Any]:
    """{"mode": "SUM" | "AVG" | "COUNT_DISTINCT" | "FORMULA" | "NONE", "formula": ...}; NONE = cannot be calculated."""
    formula = _declared_formula(f, model)
    if formula:
        return {"mode": "FORMULA", "formula": formula}
    if (f.aggregation or "").upper() == "COUNT_DISTINCT":
        return {"mode": "COUNT_DISTINCT"}
    if _is_summable(f):
        return {"mode": "SUM"}
    formula = _derived_formula(f, model)
    if formula:
        return {"mode": "FORMULA", "formula": formula}
    return {"mode": "AVG" if _declares_average(f) else "NONE"}


def set_measure_calculations(model: ClassifiedModel) -> None:
    for f in model.measures:
        f.calculation = measure_calculation(f, model)
