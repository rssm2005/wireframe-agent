"""
SAC-Style Calculated Measures & Safe Formula Engine.

Provides:
- `CalculatedMeasureDefinition`: Structured metadata for derived/calculated measures.
- `FormulaExecutionResult`: Explicit result with division-by-zero, null/missing-data, and warning status.
- `FormulaEngine`: AST-safe formula validator and evaluator (never uses `eval()`),
  supporting weighted ratios, contribution %, YoY growth, average transaction value,
  null/missing value skipping, negative values, and strict currency vs percentage disambiguation.
- `derive_calculated_measures`: Dynamic metadata-driven formula derivation for any CDS model.
"""

from __future__ import annotations

import ast
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

from agents.classifier import Additivity, ClassifiedField, ClassifiedModel, DimensionCategory


ALLOWED_AGG_FUNCTIONS = {"SUM", "AVG", "MIN", "MAX", "COUNT", "COUNT_DISTINCT"}
RATIO_UNITS = {"%", "PCT", "PERCENT", "PERCENTAGE", "BP", "BPS"}
CURRENCY_NAME_HINTS = ("ineur", "inusd", "ingbp", "ininr", "amount", "revenue", "sales", "cost", "price", "value", "margin")


class DivisionByZeroError(ZeroDivisionError):
    """Raised internally by safe AST evaluator when a denominator evaluates to zero."""


class CalculatedMeasureDefinition(BaseModel):
    """SAC-style calculated measure specification."""

    name: str
    business_description: str = ""
    formula: str
    required_source_fields: List[str] = Field(default_factory=list)
    output_data_type: str = "number"  # currency | percentage | quantity | number
    output_unit_or_currency: Optional[str] = None
    aggregation_behavior: str = "FORMULA"  # SUM | AVG | MIN | MAX | COUNT | COUNT_DISTINCT | FORMULA
    calculation_level: str = "post_aggregation"  # post_aggregation | row_level | period_comparison
    null_zero_handling: str = "ignore_nulls_guard_zero_denominator"
    validation_status: str = "valid"  # valid | warning | invalid | unverified
    validation_notes: List[str] = Field(default_factory=list)
    is_percentage: bool = False
    is_currency: bool = False
    primary_measure: Optional[str] = None
    secondary_measure: Optional[str] = None
    # Phase A standardized validation & compatibility fields
    validationStatus: str = "valid"
    validationErrors: List[str] = Field(default_factory=list)
    validationWarnings: List[str] = Field(default_factory=list)
    inputFields: List[str] = Field(default_factory=list)
    outputCurrency: Optional[str] = None
    outputUnit: Optional[str] = None
    formulaType: str = "arithmetic"
    aggregationLevel: str = "post_aggregation"


class FormulaExecutionResult(BaseModel):
    """Explicit outcome of evaluating a formula or aggregation on records."""

    value: Optional[float] = None
    status: str = "ok"  # ok | division_by_zero | missing_data | invalid_formula
    null_count: int = 0
    record_count: int = 0
    warning: Optional[str] = None


def is_currency_field_metadata(field: ClassifiedField) -> bool:
    """Return True if metadata indicates a monetary/currency measure."""
    sem_l = (field.semantic_type or "").lower()
    if sem_l in ("ratio", "percentage", "percent", "quantity", "duration", "count"):
        return False
    unit_u = (field.unit or "").strip().upper()
    if unit_u in RATIO_UNITS:
        return False
    if sem_l == "currency":
        return True
    if field.currency_field:
        return True
    anns = field.annotations or {}
    if str(anns.get("sap:semantics", "")).lower() == "amount":
        return True
    if anns.get("Semantics.amount.currencyCode"):
        return True
    if unit_u in {"EUR", "USD", "GBP", "INR", "JPY", "CHF", "AUD", "CAD"}:
        return True
    name_l = field.technical_name.lower()
    if any(name_l.endswith(suf) for suf in ("ineur", "inusd", "ingbp", "ininr", "incompanycodecurrency", "intransactioncurrency")):
        return True
    return False


def is_percentage_field_metadata(field: ClassifiedField, formula: Optional[str] = None) -> bool:
    """
    Determine whether a measure or formula truly represents a percentage.

    Never classifies a field as percentage merely because its name contains
    'Margin', 'Rate', 'Share', or 'Growth'. Currency-bound fields like
    `GrossMarginInEUR` return False unless paired with an explicit percentage formula.
    """
    if formula:
        f_clean = formula.replace(" ", "")
        if "*100" in f_clean or "/100" in f_clean or "%" in f_clean:
            return True
    if is_currency_field_metadata(field):
        return False
    unit_u = (field.unit or "").strip().upper()
    if unit_u in RATIO_UNITS:
        return True
    return False


def safe_eval_ast(expr: str, env: Dict[str, float]) -> float:
    """
    Safely evaluate an arithmetic expression over pre-aggregated variables.
    Uses Python's AST (never `eval()`). Raises `DivisionByZeroError` if any
    denominator evaluates to zero.
    """
    tree = ast.parse(expr, mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise ValueError(f"Unknown symbol '{node.id}' in formula.")
            return float(env[node.id])
        if isinstance(node, ast.UnaryOp):
            operand = _eval(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise ValueError("Unsupported unary operator.")
        if isinstance(node, ast.BinOp):
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0.0:
                    raise DivisionByZeroError("Division by zero in formula.")
                return left / right
            raise ValueError("Unsupported binary operator.")
        raise ValueError(f"Unsupported AST expression node: {type(node).__name__}")

    return _eval(tree)


class FormulaEngine:
    """Centralized, AST-safe SAC formula validation and execution engine."""

    AGG_PATTERN = re.compile(
        r"\b(SUM|AVG|MIN|MAX|COUNT|COUNT_DISTINCT)\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)",
        re.IGNORECASE,
    )
    IDENT_PATTERN = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")

    @staticmethod
    def to_float(value: Any) -> Optional[float]:
        """Convert raw cell value to float, returning None for nulls/empty/NaN."""
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            fval = float(value)
            return None if math.isnan(fval) or math.isinf(fval) else fval
        s = str(value).strip().replace(",", "")
        if not s or s.lower() in {"null", "none", "nan", "n/a", "-"}:
            return None
        try:
            fval = float(s)
            return None if math.isnan(fval) or math.isinf(fval) else fval
        except ValueError:
            return None

    @classmethod
    def aggregate_field(
        cls,
        records: List[Dict[str, Any]],
        field_name: str,
        aggregation: str = "SUM",
    ) -> Tuple[Optional[float], int]:
        """
        Aggregate a single field across records, ignoring null/missing values.
        Returns `(aggregated_value, null_count)`. Returns `(None, null_count)`
        if no valid values exist for numeric aggregations.
        """
        agg_u = (aggregation or "SUM").upper()
        if agg_u == "COUNT":
            non_null = [r.get(field_name) for r in records if r.get(field_name) not in (None, "", "null")]
            return float(len(non_null)), len(records) - len(non_null)
        if agg_u == "COUNT_DISTINCT":
            distinct = {
                str(r.get(field_name)).strip()
                for r in records
                if r.get(field_name) not in (None, "", "null")
            }
            non_null_count = sum(1 for r in records if r.get(field_name) not in (None, "", "null"))
            return float(len(distinct)), len(records) - non_null_count

        vals: List[float] = []
        null_count = 0
        for r in records:
            num = cls.to_float(r.get(field_name))
            if num is None:
                null_count += 1
            else:
                vals.append(num)

        if not vals:
            return None, null_count
        if agg_u == "AVG":
            return sum(vals) / len(vals), null_count
        if agg_u == "MIN":
            return min(vals), null_count
        if agg_u == "MAX":
            return max(vals), null_count
        return sum(vals), null_count

    @classmethod
    def extract_identifiers(cls, formula: str) -> List[str]:
        """Return unique field identifiers referenced in a formula (excluding agg keywords)."""
        seen: List[str] = []
        for tok in cls.IDENT_PATTERN.findall(formula or ""):
            if tok.upper() in ALLOWED_AGG_FUNCTIONS:
                continue
            if tok not in seen:
                seen.append(tok)
        return seen

    @classmethod
    def evaluate_formula(
        cls,
        records: List[Dict[str, Any]],
        primary_measure: str,
        aggregation: str = "SUM",
        formula: Optional[str] = None,
        secondary_measure: Optional[str] = None,
        additional_measures: Optional[List[str]] = None,
    ) -> FormulaExecutionResult:
        """
        Evaluate a direct aggregation or arithmetic formula over `records`.

        - Performs post-aggregation evaluation (e.g. `SUM(A) / SUM(B) * 100`) so
          ratios are weighted rather than unweighted averages of row-level ratios.
        - Guards division by zero: returns `value=None, status='division_by_zero'`.
        - Ignores null/missing values cleanly; returns `status='missing_data'` if
          any required operand has zero non-null values.
        """
        if not records:
            return FormulaExecutionResult(value=None, status="missing_data", record_count=0, warning="No records available.")

        if not formula or not formula.strip():
            val, nulls = cls.aggregate_field(records, primary_measure, aggregation)
            if val is None:
                return FormulaExecutionResult(
                    value=None,
                    status="missing_data",
                    null_count=nulls,
                    record_count=len(records),
                    warning=f"All values missing for '{primary_measure}'.",
                )
            return FormulaExecutionResult(
                value=round(val, 4),
                status="ok",
                null_count=nulls,
                record_count=len(records),
            )

        expr = formula.strip()
        env: Dict[str, float] = {}
        total_nulls = 0
        missing_fields: List[str] = []

        def _replace_agg(match: re.Match) -> str:
            nonlocal total_nulls
            fn = match.group(1).upper()
            fld = match.group(2)
            var_name = f"__agg_{fn}_{fld}"
            val, nulls = cls.aggregate_field(records, fld, fn)
            total_nulls += nulls
            if val is None:
                missing_fields.append(fld)
            else:
                env[var_name] = val
            return var_name

        normalized_expr = cls.AGG_PATTERN.sub(_replace_agg, expr)

        for ident in cls.extract_identifiers(normalized_expr):
            if ident not in env and not ident.startswith("__agg_"):
                val, nulls = cls.aggregate_field(records, ident, aggregation)
                total_nulls += nulls
                if val is None:
                    missing_fields.append(ident)
                else:
                    env[ident] = val

        if missing_fields:
            return FormulaExecutionResult(
                value=None,
                status="missing_data",
                null_count=total_nulls,
                record_count=len(records),
                warning=f"Missing/null data for field(s): {', '.join(sorted(set(missing_fields)))}.",
            )

        try:
            result = safe_eval_ast(normalized_expr, env)
            return FormulaExecutionResult(
                value=round(result, 4),
                status="ok",
                null_count=total_nulls,
                record_count=len(records),
            )
        except DivisionByZeroError:
            return FormulaExecutionResult(
                value=None,
                status="division_by_zero",
                null_count=total_nulls,
                record_count=len(records),
                warning="Division by zero encountered while evaluating formula.",
            )
        except Exception as exc:
            return FormulaExecutionResult(
                value=None,
                status="invalid_formula",
                null_count=total_nulls,
                record_count=len(records),
                warning=str(exc),
            )

    @classmethod
    def compute_weighted_ratio_pct(
        cls,
        records: List[Dict[str, Any]],
        numerator_field: str,
        denominator_field: str,
    ) -> FormulaExecutionResult:
        """Compute weighted percentage `(SUM(numerator) / SUM(denominator)) * 100`."""
        return cls.evaluate_formula(
            records=records,
            primary_measure=numerator_field,
            aggregation="FORMULA",
            formula=f"(SUM({numerator_field}) / SUM({denominator_field})) * 100",
            secondary_measure=denominator_field,
        )

    @classmethod
    def compute_contribution_pct(
        cls,
        slice_records: List[Dict[str, Any]],
        total_records: List[Dict[str, Any]],
        measure_field: str,
    ) -> FormulaExecutionResult:
        """Compute `(SUM(slice_measure) / SUM(total_measure)) * 100` safely."""
        if not slice_records or not total_records:
            return FormulaExecutionResult(value=None, status="missing_data", warning="Empty slice or total records.")
        num, num_nulls = cls.aggregate_field(slice_records, measure_field, "SUM")
        den, den_nulls = cls.aggregate_field(total_records, measure_field, "SUM")
        if num is None or den is None:
            return FormulaExecutionResult(
                value=None,
                status="missing_data",
                null_count=num_nulls + den_nulls,
                record_count=len(slice_records),
                warning=f"Missing values for '{measure_field}'.",
            )
        if den == 0.0:
            return FormulaExecutionResult(
                value=None,
                status="division_by_zero",
                null_count=num_nulls + den_nulls,
                record_count=len(slice_records),
                warning="Total denominator is zero; contribution percentage undefined.",
            )
        return FormulaExecutionResult(
            value=round((num / den) * 100.0, 4),
            status="ok",
            null_count=num_nulls + den_nulls,
            record_count=len(slice_records),
        )

    @classmethod
    def compute_yoy_growth_pct(
        cls,
        current_value: Optional[float],
        previous_value: Optional[float],
    ) -> FormulaExecutionResult:
        """Compute `((CY - PY) / ABS(PY)) * 100` with explicit zero/null guards."""
        if current_value is None or previous_value is None:
            return FormulaExecutionResult(value=None, status="missing_data", warning="Current or previous period value is missing.")
        if previous_value == 0.0:
            return FormulaExecutionResult(value=None, status="division_by_zero", warning="Previous period value is zero; YoY growth undefined.")
        growth = ((current_value - previous_value) / abs(previous_value)) * 100.0
        return FormulaExecutionResult(value=round(growth, 4), status="ok")

    @classmethod
    def validate_measure_compatibility(
        cls,
        formula: str,
        model: ClassifiedModel,
    ) -> Dict[str, Any]:
        """
        Validate formula field existence, currency compatibility, and unit compatibility
        against `ClassifiedModel` metadata. Preserves useful KPIs with explicit warnings
        or `unverified` status when metadata is incomplete rather than discarding them.
        """
        errors: List[str] = []
        warnings: List[str] = []
        field_map = {f.technical_name: f for f in model.fields if not f.is_hidden}
        idents = cls.extract_identifiers(formula)
        missing = [i for i in idents if i not in field_map]
        if missing:
            errors.append(f"Formula references missing or hidden field(s): {', '.join(missing)}.")

        present_fields = [field_map[i] for i in idents if i in field_map]
        currency_fields = [f for f in present_fields if is_currency_field_metadata(f)]
        quantity_fields = [f for f in present_fields if f.semantic_type == "quantity"]
        has_add_sub = any(op in formula for op in ("+", "-"))
        has_div = "/" in formula
        is_pct = "*100" in formula.replace(" ", "") or "/100" in formula.replace(" ", "")

        output_currency: Optional[str] = None
        output_unit: Optional[str] = "%" if is_pct else None
        status = "valid"

        if currency_fields:
            fixed_currencies: Set[str] = set()
            var_currency_fields: Set[str] = set()
            unknown_curr_fields: List[str] = []

            for f in currency_fields:
                c_ref = (f.currency_field or "").strip().upper()
                u_ref = (f.unit or "").strip().upper()
                if u_ref in {"EUR", "USD", "GBP", "INR", "JPY", "CHF", "AUD", "CAD"}:
                    fixed_currencies.add(u_ref)
                elif c_ref:
                    var_currency_fields.add(c_ref)
                else:
                    unknown_curr_fields.append(f.technical_name)

            distinct_curr_domains = fixed_currencies | var_currency_fields
            if len(distinct_curr_domains) > 1 or (distinct_curr_domains and unknown_curr_fields):
                desc = ", ".join(sorted(distinct_curr_domains) + [f"unknown({x})" for x in unknown_curr_fields])
                msg = (
                    f"Incompatible currency references in formula ({desc}); "
                    "cannot mix fixed/unknown currency with document/transaction currency without FX conversion."
                )
                if has_add_sub or has_div:
                    errors.append(msg)
                else:
                    warnings.append(msg)
            elif var_currency_fields:
                warnings.append(
                    f"Monetary calculation aggregates variable currency reference ({', '.join(sorted(var_currency_fields))}); "
                    "ensure single-currency filter or FX conversion is applied."
                )
                if status == "valid":
                    status = "warning"
            elif unknown_curr_fields:
                if is_pct and has_div:
                    warnings.append(
                        f"Percentage ratio uses monetary operand(s) ({', '.join(unknown_curr_fields)}) without verified currency metadata; "
                        "confirm operands share a common currency before calculation."
                    )
                else:
                    warnings.append(
                        f"Currency reference is unknown for {', '.join(unknown_curr_fields)}; verify common currency before aggregation."
                    )
                if status == "valid":
                    status = "unverified"
            elif fixed_currencies:
                if not is_pct:
                    output_currency = next(iter(fixed_currencies))

        if quantity_fields:
            unit_tokens = {
                (f.unit_field or f.unit or "unknown").strip().upper()
                for f in quantity_fields
            }
            known_units = {u for u in unit_tokens if u and u != "UNKNOWN"}
            if len(known_units) > 1:
                msg = f"Incompatible quantity units in formula ({', '.join(sorted(known_units))})."
                if has_add_sub:
                    errors.append(msg)
                else:
                    warnings.append(msg)
            elif not known_units:
                warnings.append("Quantity unit reference is unknown in CDS metadata.")
                if status == "valid":
                    status = "unverified"
            else:
                if not is_pct:
                    output_unit = next(iter(known_units))

        if errors:
            status = "invalid"
        elif warnings and status == "valid":
            status = "warning"

        formula_type = "ratio" if (has_div and is_pct) else ("average" if has_div else "arithmetic")
        return {
            "validationStatus": status,
            "validationErrors": errors,
            "validationWarnings": warnings,
            "inputFields": idents,
            "outputCurrency": output_currency,
            "outputUnit": output_unit,
            "formulaType": formula_type,
            "aggregationLevel": "post_aggregation",
        }


def _find_measure_by_keywords(
    measures: Iterable[ClassifiedField],
    include: Tuple[str, ...],
    exclude: Tuple[str, ...] = (),
    require_currency: Optional[bool] = None,
    require_quantity: Optional[bool] = None,
) -> Optional[ClassifiedField]:
    for m in measures:
        if m.is_hidden:
            continue
        hay = f"{m.technical_name} {m.label} {m.description}".lower()
        if not any(k in hay for k in include):
            continue
        if exclude and any(k in hay for k in exclude):
            continue
        if require_currency is True and not is_currency_field_metadata(m):
            continue
        if require_quantity is True and m.semantic_type != "quantity":
            continue
        return m
    return None


def derive_calculated_measures(model: ClassifiedModel) -> List[CalculatedMeasureDefinition]:
    """
    Dynamically derive valid SAC-style calculated measures from a ClassifiedModel.
    Only generates formulas when all required fields, units, and semantics exist.
    """
    measures = [m for m in model.measures if not m.is_hidden]
    if not measures:
        return []

    derived: List[CalculatedMeasureDefinition] = []
    seen_names: Set[str] = set()

    # Identify common business measures dynamically from metadata
    revenue_m = _find_measure_by_keywords(
        measures,
        include=("netamount", "net amount", "revenue", "netsales", "salesamount", "grossamount"),
        exclude=("margin", "return", "cost", "discount", "tax"),
        require_currency=True,
    )
    margin_m = _find_measure_by_keywords(
        measures,
        include=("grossmargin", "gross margin", "profit", "contributionmargin"),
        exclude=("pct", "percent", "ratio", "%"),
        require_currency=True,
    )
    return_amt_m = _find_measure_by_keywords(
        measures,
        include=("returnamount", "returnsamount", "creditmemo", "returnvalue"),
        require_currency=True,
    )
    sold_qty_m = _find_measure_by_keywords(
        measures,
        include=("billedquantity", "soldquantity", "salesquantity", "orderquantity", "quantity"),
        exclude=("return",),
        require_quantity=True,
    )
    return_qty_m = _find_measure_by_keywords(
        measures,
        include=("returnquantity", "returnsquantity", "returnedquantity"),
        require_quantity=True,
    )

    cost_m = _find_measure_by_keywords(
        measures,
        include=("costamount", "cost amount", "costofgoods", "cost of goods", "cogs", "costofsales", "cost of sales"),
        exclude=("center", "margin", "freight"),
        require_currency=True,
    )

    # 0. Margin from revenue less cost when the view carries no margin measure
    if not margin_m and revenue_m and cost_m and revenue_m.currency_field == cost_m.currency_field:
        for name, formula, is_pct in (
            ("Gross Margin %", f"((SUM({revenue_m.technical_name}) - SUM({cost_m.technical_name})) / SUM({revenue_m.technical_name})) * 100", True),
            ("Gross Margin", f"SUM({revenue_m.technical_name}) - SUM({cost_m.technical_name})", False),
        ):
            seen_names.add(name.lower())
            derived.append(
                CalculatedMeasureDefinition(
                    name=name,
                    business_description=(
                        f"{revenue_m.label} less {cost_m.label}" + (f", as a share of {revenue_m.label}." if is_pct else ".")
                    ),
                    formula=formula,
                    required_source_fields=[revenue_m.technical_name, cost_m.technical_name],
                    output_data_type="percentage" if is_pct else "currency",
                    output_unit_or_currency="%" if is_pct else (revenue_m.unit or revenue_m.currency_field),
                    aggregation_behavior="FORMULA",
                    calculation_level="post_aggregation",
                    validation_status="valid",
                    is_percentage=is_pct,
                    is_currency=not is_pct,
                    primary_measure=revenue_m.technical_name,
                    secondary_measure=cost_m.technical_name,
                )
            )

    # 1. Gross Margin % (weighted) when both monetary margin and revenue exist with matching currency semantics
    if margin_m and revenue_m and margin_m.technical_name != revenue_m.technical_name:
        same_currency = (
            not margin_m.currency_field
            or not revenue_m.currency_field
            or margin_m.currency_field == revenue_m.currency_field
        )
        if same_currency:
            name = "Gross Margin %"
            seen_names.add(name.lower())
            derived.append(
                CalculatedMeasureDefinition(
                    name=name,
                    business_description=f"Weighted gross margin percentage computed as SUM({margin_m.label}) / SUM({revenue_m.label}) * 100.",
                    formula=f"(SUM({margin_m.technical_name}) / SUM({revenue_m.technical_name})) * 100",
                    required_source_fields=[margin_m.technical_name, revenue_m.technical_name],
                    output_data_type="percentage",
                    output_unit_or_currency="%",
                    aggregation_behavior="FORMULA",
                    calculation_level="post_aggregation",
                    validation_status="valid",
                    is_percentage=True,
                    is_currency=False,
                    primary_measure=margin_m.technical_name,
                    secondary_measure=revenue_m.technical_name,
                )
            )

    # 2. Return Rate % (quantity-based preferred, else amount-based)
    if return_qty_m and sold_qty_m and return_qty_m.technical_name != sold_qty_m.technical_name:
        name = "Return Rate %"
        seen_names.add(name.lower())
        derived.append(
            CalculatedMeasureDefinition(
                name=name,
                business_description=f"Weighted return rate percentage computed as SUM({return_qty_m.label}) / SUM({sold_qty_m.label}) * 100.",
                formula=f"(SUM({return_qty_m.technical_name}) / SUM({sold_qty_m.technical_name})) * 100",
                required_source_fields=[return_qty_m.technical_name, sold_qty_m.technical_name],
                output_data_type="percentage",
                output_unit_or_currency="%",
                aggregation_behavior="FORMULA",
                calculation_level="post_aggregation",
                validation_status="valid",
                is_percentage=True,
                is_currency=False,
                primary_measure=return_qty_m.technical_name,
                secondary_measure=sold_qty_m.technical_name,
            )
        )
    elif return_amt_m and revenue_m and return_amt_m.technical_name != revenue_m.technical_name:
        name = "Return Rate %"
        seen_names.add(name.lower())
        derived.append(
            CalculatedMeasureDefinition(
                name=name,
                business_description=f"Weighted return value rate computed as SUM({return_amt_m.label}) / SUM({revenue_m.label}) * 100.",
                formula=f"(SUM({return_amt_m.technical_name}) / SUM({revenue_m.technical_name})) * 100",
                required_source_fields=[return_amt_m.technical_name, revenue_m.technical_name],
                output_data_type="percentage",
                output_unit_or_currency="%",
                aggregation_behavior="FORMULA",
                calculation_level="post_aggregation",
                validation_status="valid",
                is_percentage=True,
                is_currency=False,
                primary_measure=return_amt_m.technical_name,
                secondary_measure=revenue_m.technical_name,
            )
        )

    # 3. Average Transaction Value when a document/transaction ID dimension exists alongside revenue
    doc_dim = next(
        (
            d
            for d in model.dimensions
            if not d.is_hidden
            and d.dimension_category == DimensionCategory.DOCUMENT
            and any(k in d.technical_name.lower() for k in ("document", "order", "invoice", "transaction", "billing"))
        ),
        None,
    )
    if revenue_m and doc_dim:
        name = "Average Transaction Value"
        if name.lower() not in seen_names:
            seen_names.add(name.lower())
            derived.append(
                CalculatedMeasureDefinition(
                    name=name,
                    business_description=f"Average revenue per distinct {doc_dim.label}: SUM({revenue_m.label}) / COUNT_DISTINCT({doc_dim.label}).",
                    formula=f"SUM({revenue_m.technical_name}) / COUNT_DISTINCT({doc_dim.technical_name})",
                    required_source_fields=[revenue_m.technical_name, doc_dim.technical_name],
                    output_data_type="currency",
                    output_unit_or_currency=revenue_m.unit or revenue_m.currency_field,
                    aggregation_behavior="FORMULA",
                    calculation_level="post_aggregation",
                    validation_status="valid",
                    is_percentage=False,
                    is_currency=True,
                    primary_measure=revenue_m.technical_name,
                    secondary_measure=doc_dim.technical_name,
                )
            )

    # 3b. Average Selling Price when revenue and a sold quantity exist
    if revenue_m and sold_qty_m:
        derived.append(
            CalculatedMeasureDefinition(
                name="Average Selling Price",
                business_description=f"{revenue_m.label} per unit sold: SUM({revenue_m.label}) / SUM({sold_qty_m.label}).",
                formula=f"SUM({revenue_m.technical_name}) / SUM({sold_qty_m.technical_name})",
                required_source_fields=[revenue_m.technical_name, sold_qty_m.technical_name],
                output_data_type="currency",
                output_unit_or_currency=revenue_m.unit or revenue_m.currency_field,
                aggregation_behavior="FORMULA",
                calculation_level="post_aggregation",
                validation_status="valid",
                is_percentage=False,
                is_currency=True,
                primary_measure=revenue_m.technical_name,
                secondary_measure=sold_qty_m.technical_name,
            )
        )

    # 4. Generic cross-domain ratio candidates (actual/target, exposure/limit, overdue/open)
    generic_pairs = [
        (
            "Achievement vs Target %",
            ("actual", "collected", "achieved", "billed", "realized"),
            ("target", "plan", "quota", "budget"),
            ("pct", "percent", "ratio", "%"),
        ),
        (
            "Utilisation %",
            ("exposure", "exposed", "used", "utilized", "utilised", "consumed"),
            ("limit", "capacity", "allocated", "available"),
            ("pct", "percent", "ratio", "%"),
        ),
        (
            "Overdue Share %",
            ("overdue", "pastdue", "delinquent"),
            ("openar", "openreceivable", "totalreceivable", "accountsreceivable"),
            ("pct", "percent", "ratio", "%"),
        ),
    ]
    for cand_name, num_kw, den_kw, excl_kw in generic_pairs:
        if cand_name.lower() in seen_names:
            continue
        num_m = _find_measure_by_keywords(measures, include=num_kw, exclude=excl_kw, require_currency=True)
        den_m = _find_measure_by_keywords(measures, include=den_kw, exclude=excl_kw, require_currency=True)
        if num_m and den_m and num_m.technical_name != den_m.technical_name:
            formula = f"(SUM({num_m.technical_name}) / SUM({den_m.technical_name})) * 100"
            compat = FormulaEngine.validate_measure_compatibility(formula, model)
            if compat["validationStatus"] != "invalid":
                seen_names.add(cand_name.lower())
                derived.append(
                    CalculatedMeasureDefinition(
                        name=cand_name,
                        business_description=f"Post-aggregation ratio candidate: SUM({num_m.label}) / SUM({den_m.label}) * 100.",
                        formula=formula,
                        required_source_fields=[num_m.technical_name, den_m.technical_name],
                        output_data_type="percentage",
                        output_unit_or_currency="%",
                        aggregation_behavior="FORMULA",
                        calculation_level="post_aggregation",
                        validation_status=compat["validationStatus"],
                        is_percentage=True,
                        is_currency=False,
                        primary_measure=num_m.technical_name,
                        secondary_measure=den_m.technical_name,
                    )
                )

    for cm in derived:
        compat = FormulaEngine.validate_measure_compatibility(cm.formula, model)
        cm.validation_status = compat["validationStatus"]
        cm.validationStatus = compat["validationStatus"]
        cm.validationErrors = compat["validationErrors"]
        cm.validationWarnings = compat["validationWarnings"]
        cm.validation_notes = compat["validationWarnings"] or compat["validationErrors"]
        cm.inputFields = compat["inputFields"]
        cm.outputCurrency = compat["outputCurrency"]
        cm.outputUnit = compat["outputUnit"]
        cm.formulaType = compat["formulaType"]
        cm.aggregationLevel = compat["aggregationLevel"]

    return derived
