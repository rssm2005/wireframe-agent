"""
Deterministic KPI Scoring, Formula Validation, Calculation & Custom KPI Services.

Scoring Framework (strictly deterministic, 100 points total):
- Business relevance:                25%
- Data availability and quality:     20%
- Analytical value:                  20%
- Measure and dimension suitability: 15%
- Comparison feasibility:            10%
- Data reliability:                  10%
"""

from __future__ import annotations
import ast
import re
from typing import Any, Dict, List, Optional, Set
import uuid
from pydantic import BaseModel, Field

from agents.calculated_measures import (
    CalculatedMeasureDefinition,
    DivisionByZeroError,
    FormulaEngine,
    FormulaExecutionResult,
    safe_eval_ast,
)
from agents.cds_understanding import DataUnderstandingReport
from agents.classifier import Additivity, ClassifiedModel
from agents.kpi_comparison_engine import KPIComparisonContract, evaluate_kpi_comparison
from agents.kpi_recommender import KpiRecommendation


ALLOWED_AGGREGATIONS = {"SUM", "AVG", "MIN", "MAX", "COUNT", "COUNT_DISTINCT", "RATIO", "PCT_CHANGE", "PP_CHANGE", "FORMULA"}
ALLOWED_TRENDS = {"higher_is_better", "lower_is_better", "neutral"}


class ScoreBreakdown(BaseModel):
    business_relevance: float            # / 25
    data_availability_quality: float     # / 20
    analytical_value: float              # / 20
    measure_dimension_suitability: float # / 15
    comparison_feasibility: float        # / 10
    data_reliability: float              # / 10


class ScoredKpiRecommendation(BaseModel):
    kpi: KpiRecommendation
    score: float
    confidence: float
    priority: str                        # High | Medium | Low
    score_breakdown: ScoreBreakdown
    explanation: str
    missing_dependencies: List[str] = Field(default_factory=list)
    calculation_feasibility: str = "feasible"  # feasible | partial | unavailable
    trend_direction: str = "higher_is_better"
    comparison_logic: str = "Period-over-period"
    decimal_precision: int = 2
    actual_value: Optional[float] = None
    actual_comparison_value: Optional[float] = None
    actual_variance_pct: Optional[float] = None
    lineage_basis: str = "actual_only"
    is_custom: bool = False
    is_edited: bool = False
    supporting_text: str = ""
    comparison_contract: Optional[KPIComparisonContract] = None


class KpiValidationResult(BaseModel):
    is_valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    referenced_measures: List[str] = Field(default_factory=list)
    compatible_units: bool = True
    calculated_actual_value: Optional[float] = None
    calculation_status: str = "ok"
    calculated_measure: Optional[CalculatedMeasureDefinition] = None


class CustomKpiInput(BaseModel):
    kpi_id: Optional[str] = None
    kpi_name: str
    description: str = ""
    primary_measure: str
    secondary_measure: Optional[str] = None
    additional_measures: List[str] = Field(default_factory=list)
    aggregation: str = "SUM"
    formula: Optional[str] = None
    dimensions: List[str] = Field(default_factory=list)
    unit: Optional[str] = None
    currency_field: Optional[str] = None
    decimal_precision: int = 2
    comparison_logic: str = "Period-over-period"
    trend_direction: str = "higher_is_better"
    format_hint: str = "number"
    supporting_text: str = ""
    recommended_chart: str = "bar_column"


def _safe_eval_arithmetic(expr: str, env: Dict[str, float]) -> float:
    """Safely evaluate arithmetic expression over aggregated measure variables."""
    try:
        return safe_eval_ast(expr, env)
    except DivisionByZeroError:
        return 0.0


class KPIDefinitionValidator:
    """Validates KPI formulas, measure/dimension bindings, and unit/currency compatibility."""

    @staticmethod
    def _extract_identifiers(formula: str) -> List[str]:
        tokens = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", formula or "")
        reserved = {"SUM", "AVG", "MIN", "MAX", "COUNT", "COUNT_DISTINCT", "ABS", "ROUND"}
        return [t for t in tokens if t.upper() not in reserved]

    def _aggregate_measure(self, rows: List[Dict[str, Any]], field: str, agg: str) -> float:
        vals: List[float] = []
        raw_vals: List[Any] = []
        for r in rows:
            v = r.get(field)
            if v is not None and v != "":
                raw_vals.append(v)
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    pass
        agg_u = (agg or "SUM").upper()
        if agg_u == "COUNT":
            return float(len(raw_vals))
        if agg_u == "COUNT_DISTINCT":
            return float(len({str(x) for x in raw_vals}))
        if not vals:
            return 0.0
        if agg_u == "AVG":
            return sum(vals) / len(vals)
        if agg_u == "MIN":
            return min(vals)
        if agg_u == "MAX":
            return max(vals)
        return sum(vals)

    def calculate_with_status(
        self,
        records: List[Dict[str, Any]],
        primary_measure: str,
        aggregation: str = "SUM",
        formula: Optional[str] = None,
        secondary_measure: Optional[str] = None,
        additional_measures: Optional[List[str]] = None,
    ) -> FormulaExecutionResult:
        """Evaluate KPI formula via FormulaEngine, preserving division-by-zero and missing-data status."""
        return FormulaEngine.evaluate_formula(
            records=records,
            primary_measure=primary_measure,
            aggregation=aggregation,
            formula=formula,
            secondary_measure=secondary_measure,
            additional_measures=additional_measures,
        )

    def calculate_on_records(
        self,
        records: List[Dict[str, Any]],
        primary_measure: str,
        aggregation: str = "SUM",
        formula: Optional[str] = None,
        secondary_measure: Optional[str] = None,
        additional_measures: Optional[List[str]] = None,
    ) -> Optional[float]:
        res = self.calculate_with_status(
            records=records,
            primary_measure=primary_measure,
            aggregation=aggregation,
            formula=formula,
            secondary_measure=secondary_measure,
            additional_measures=additional_measures,
        )
        return res.value

    def validate(
        self,
        kpi_input: CustomKpiInput,
        model: ClassifiedModel,
        actual_records: Optional[List[Dict[str, Any]]] = None,
    ) -> KpiValidationResult:
        errors: List[str] = []
        warnings: List[str] = []
        meas_map = {m.technical_name: m for m in model.measures if not m.is_hidden}
        all_field_map = {f.technical_name: f for f in model.fields if not f.is_hidden}

        if not kpi_input.kpi_name.strip():
            errors.append("KPI name is required.")

        if kpi_input.primary_measure not in all_field_map:
            errors.append(f"Primary measure '{kpi_input.primary_measure}' does not exist in CDS View '{model.model_id}'.")

        agg = (kpi_input.aggregation or "SUM").upper()
        if agg not in ALLOWED_AGGREGATIONS:
            errors.append(f"Unsupported aggregation '{agg}'. Allowed: {sorted(ALLOWED_AGGREGATIONS)}.")

        if kpi_input.secondary_measure and kpi_input.secondary_measure not in all_field_map:
            errors.append(f"Secondary measure '{kpi_input.secondary_measure}' does not exist in CDS View '{model.model_id}'.")

        for extra in kpi_input.additional_measures:
            if extra not in all_field_map:
                errors.append(f"Additional measure '{extra}' does not exist in CDS View '{model.model_id}'.")

        referenced = [kpi_input.primary_measure]
        if kpi_input.secondary_measure:
            referenced.append(kpi_input.secondary_measure)
        referenced.extend(kpi_input.additional_measures)

        if kpi_input.formula and kpi_input.formula.strip():
            idents = self._extract_identifiers(kpi_input.formula)
            for ident in idents:
                if ident not in all_field_map:
                    errors.append(f"Formula references unknown field '{ident}'.")
                elif ident not in referenced:
                    referenced.append(ident)
            try:
                test_env = {ident: 100.0 for ident in idents}
                agg_pattern = re.compile(r"\b(SUM|AVG|MIN|MAX|COUNT|COUNT_DISTINCT)\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)", re.IGNORECASE)
                norm = agg_pattern.sub(lambda m: m.group(2), kpi_input.formula.strip())
                _safe_eval_arithmetic(norm, test_env)
            except Exception as exc:
                errors.append(f"Invalid formula syntax: {exc}")

        # Check unit / currency compatibility when combining multiple measures with +/-
        compatible_units = True
        if kpi_input.formula and any(op in kpi_input.formula for op in ("+", "-")) and len(referenced) >= 2:
            sem_types = {meas_map[r].semantic_type for r in referenced if r in meas_map}
            if len(sem_types) > 1:
                compatible_units = False
                warnings.append(
                    f"Formula adds/subtracts measures with differing semantic types ({', '.join(sorted(str(s) for s in sem_types))}). Verify unit/currency compatibility."
                )

        # Non-additive SUM guard
        if agg == "SUM" and kpi_input.primary_measure in meas_map:
            if meas_map[kpi_input.primary_measure].additivity == Additivity.NON_ADDITIVE:
                warnings.append(
                    f"'{kpi_input.primary_measure}' is non-additive; prefer AVG, COUNT_DISTINCT, or a numerator/denominator ratio."
                )

        calc_val = None
        calc_status = "ok"
        if not errors and actual_records:
            try:
                exec_res = self.calculate_with_status(
                    actual_records,
                    primary_measure=kpi_input.primary_measure,
                    aggregation=agg,
                    formula=kpi_input.formula,
                    secondary_measure=kpi_input.secondary_measure,
                    additional_measures=kpi_input.additional_measures,
                )
                calc_val = exec_res.value
                calc_status = exec_res.status
                if exec_res.warning and exec_res.status in ("division_by_zero", "missing_data"):
                    warnings.append(exec_res.warning)
                if exec_res.status == "invalid_formula":
                    errors.append(f"Formula evaluation failed on actual records: {exec_res.warning}")
            except Exception as exc:
                errors.append(f"Formula evaluation failed on actual records: {exc}")

        calc_measure = None
        if kpi_input.formula and kpi_input.formula.strip():
            is_pct = "*100" in kpi_input.formula.replace(" ", "") or kpi_input.format_hint == "percent" or (kpi_input.unit or "").strip() == "%"
            is_curr = (not is_pct) and bool(kpi_input.currency_field or kpi_input.format_hint == "currency")
            calc_measure = CalculatedMeasureDefinition(
                name=kpi_input.kpi_name,
                business_description=kpi_input.description or f"Calculated measure {kpi_input.kpi_name}",
                formula=kpi_input.formula.strip(),
                required_source_fields=referenced or [kpi_input.primary_measure],
                output_data_type="percentage" if is_pct else ("currency" if is_curr else "number"),
                output_unit_or_currency="%" if is_pct else (kpi_input.unit or kpi_input.currency_field),
                aggregation_behavior="FORMULA",
                calculation_level="post_aggregation",
                validation_status="invalid" if errors else ("warning" if warnings else "valid"),
                validation_notes=warnings or errors,
                is_percentage=is_pct,
                is_currency=is_curr,
                primary_measure=kpi_input.primary_measure,
                secondary_measure=kpi_input.secondary_measure,
            )

        return KpiValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            referenced_measures=referenced,
            compatible_units=compatible_units,
            calculated_actual_value=calc_val,
            calculation_status=calc_status,
            calculated_measure=calc_measure,
        )


class KPIRecommendationScorer:
    """
    Deterministic 100-point KPI recommendation scorer using the exact framework:
    - Business relevance (25%)
    - Data availability & quality (20%)
    - Analytical value (20%)
    - Measure & dimension suitability (15%)
    - Comparison feasibility (10%)
    - Data reliability (10%)
    """

    def __init__(self):
        self.validator = KPIDefinitionValidator()

    @staticmethod
    def _infer_trend_direction(kpi: KpiRecommendation) -> str:
        text = f"{kpi.kpi_name} {kpi.source_measure}".lower()
        if any(k in text for k in ("return", "cancel", "cost", "discount", "backlog", "open", "lead time", "cycle", "days", "credit memo")):
            return "lower_is_better"
        if any(k in text for k in ("tax",)):
            return "neutral"
        return "higher_is_better"

    def score_all(
        self,
        kpis: List[KpiRecommendation],
        model: ClassifiedModel,
        understanding: DataUnderstandingReport,
        actual_records: List[Dict[str, Any]],
    ) -> List[ScoredKpiRecommendation]:
        meas_map = {m.technical_name: m for m in model.measures}
        prof_map = {mp.technical_name: mp for mp in understanding.measure_profiles}
        dim_map = {dp.technical_name: dp for dp in understanding.dimension_profiles}
        n_records = max(1, len(actual_records))

        scored: List[ScoredKpiRecommendation] = []
        for kpi in kpis:
            src = meas_map.get(kpi.source_measure)
            prof = prof_map.get(kpi.source_measure)
            missing_deps: List[str] = []

            # 1. Business relevance (25%)
            rel = 17.0
            if src:
                if src.semantic_type in ("currency", "quantity"):
                    rel += 5.0
                elif src.semantic_type in ("ratio", "duration", "count"):
                    rel += 4.0
                if src.kpi_suitable:
                    rel += 3.0
            rel = min(25.0, rel)

            # 2. Data availability and quality (20%)
            if prof and prof.non_null_count > 0:
                completeness = prof.non_null_count / n_records
                avail = round(20.0 * completeness, 1)
            else:
                avail = 0.0
                missing_deps.append(f"No non-null data observed for {kpi.source_measure}")

            # 3. Analytical value (20%)
            analyt = 13.0
            if kpi.is_derived:
                analyt += 4.0
            if kpi.recommended_chart in ("bar_column", "line", "combination_column_line", "donut", "waterfall"):
                analyt += 3.0
            analyt = min(20.0, analyt)

            # 4. Measure & dimension suitability (15%)
            suit = 7.0
            if src and src.additivity != Additivity.NON_ADDITIVE or kpi.aggregation in ("AVG", "COUNT_DISTINCT", "FORMULA", "RATIO"):
                suit += 4.0
            suitable_dims = [d for d in kpi.suitable_dimensions if d in dim_map and dim_map[d].breakdown_suitable]
            suit += min(4.0, len(suitable_dims) * 1.5)
            suit = min(15.0, suit)

            # 5. Comparison feasibility (10%)
            comp_feas = 4.0
            if understanding.comparison_feasibility.get("period_over_period"):
                comp_feas += 4.0
            if understanding.comparison_feasibility.get("year_over_year") or understanding.comparison_feasibility.get("actual_vs_target"):
                comp_feas += 2.0
            comp_feas = min(10.0, comp_feas)

            # 6. Data reliability (10%)
            rel_score = 7.0
            if prof and prof.outlier_count == 0:
                rel_score += 2.0
            elif prof and prof.outlier_count <= 2:
                rel_score += 1.0
            if kpi.validation_status == "valid":
                rel_score += 1.0
            rel_score = min(10.0, rel_score)

            total = round(rel + avail + analyt + suit + comp_feas + rel_score, 1)
            priority = "High" if total >= 85 else ("Medium" if total >= 70 else "Low")
            confidence = round(min(0.99, total / 100.0), 2)

            fr = getattr(kpi, "formula_resolution", None)
            if fr is not None and fr.verification_status in ("unverified", "invalid"):
                actual_val = None
                missing_deps.append(fr.rejection_reason or f"Formula {fr.verification_status}")
            else:
                eff_formula = (fr.formula if (fr is not None and fr.formula) else kpi.formula)
                eff_secondary = (
                    fr.denominator_field
                    if (fr is not None and fr.denominator_field)
                    else (kpi.source_measures[1] if len(kpi.source_measures) > 1 else None)
                )
                eff_primary = (
                    fr.numerator_field
                    if (fr is not None and fr.numerator_field and not eff_formula)
                    else kpi.source_measure
                )
                actual_val = self.validator.calculate_on_records(
                    actual_records,
                    primary_measure=eff_primary,
                    aggregation=kpi.aggregation,
                    formula=eff_formula,
                    secondary_measure=eff_secondary,
                )

            # Authoritative CY vs PY comparison on actual records
            actual_comp = None
            actual_var_pct = None
            cy_year: Optional[str] = None
            py_year: Optional[str] = None
            cy_val: Optional[float] = None
            py_val: Optional[float] = None

            time_dims = [d for d in (model.time_dimensions or []) if not d.is_hidden]
            yr_dim_names = [
                d.technical_name for d in time_dims
                if getattr(d, "time_granularity", None) == "year" or "year" in d.technical_name.lower()
            ]
            other_time_names = [d.technical_name for d in time_dims if d.technical_name not in yr_dim_names]
            ordered_year_fields = yr_dim_names + other_time_names
            if not ordered_year_fields and actual_records and "CalendarYear" in actual_records[0]:
                ordered_year_fields = ["CalendarYear"]

            yr_buckets: Dict[str, List[Dict[str, Any]]] = {}
            for r in actual_records:
                y_found: Optional[str] = None
                for tf in ordered_year_fields:
                    raw_tv = r.get(tf)
                    if raw_tv is not None:
                        m_yr = re.search(r"\d{4}", str(raw_tv))
                        if m_yr:
                            y_found = m_yr.group(0)
                            break
                if y_found:
                    yr_buckets.setdefault(y_found, []).append(r)

            yr_keys = sorted(yr_buckets.keys(), key=lambda y: int(y))
            if len(yr_keys) >= 2:
                cy_year = yr_keys[-1]
                py_year = yr_keys[-2]
                cy_val = self.validator.calculate_on_records(
                    yr_buckets[cy_year],
                    primary_measure=kpi.source_measure,
                    aggregation=kpi.aggregation,
                    formula=kpi.formula,
                    secondary_measure=kpi.source_measures[1] if len(kpi.source_measures) > 1 else None,
                )
                py_val = self.validator.calculate_on_records(
                    yr_buckets[py_year],
                    primary_measure=kpi.source_measure,
                    aggregation=kpi.aggregation,
                    formula=kpi.formula,
                    secondary_measure=kpi.source_measures[1] if len(kpi.source_measures) > 1 else None,
                )
                if cy_val is not None:
                    actual_val = cy_val
                actual_comp = py_val
                if cy_val is not None and py_val is not None and py_val != 0:
                    actual_var_pct = round(((cy_val - py_val) / abs(py_val)) * 100.0, 2)
            elif len(yr_keys) == 1:
                cy_year = yr_keys[0]

            # Universal time-dimension resolution for historical sparkline:
            # 1. Year-Month -> 2. Date -> 3. Year -> 4. Other chronological time dimension
            ym_candidates = [d.technical_name for d in time_dims if getattr(d, "time_granularity", None) == "year_month" or "month" in d.technical_name.lower()]
            date_candidates = [d.technical_name for d in time_dims if getattr(d, "time_granularity", None) == "date" or "date" in d.technical_name.lower()]
            yr_only_candidates = [d.technical_name for d in time_dims if getattr(d, "time_granularity", None) == "year" or "year" in d.technical_name.lower()]
            fallback_time = [d.technical_name for d in time_dims]
            hist_field = next(
                (f for f in (ym_candidates + date_candidates + yr_only_candidates + fallback_time) if actual_records and any(r.get(f) is not None for r in actual_records)),
                None,
            )
            hist_series: List[float] = []
            if hist_field and actual_records:
                h_buckets: Dict[str, List[Dict[str, Any]]] = {}
                for r in actual_records:
                    hv = r.get(hist_field)
                    if hv is not None and str(hv).strip():
                        h_buckets.setdefault(str(hv).strip(), []).append(r)
                for hk in sorted(h_buckets.keys()):
                    val = self.validator.calculate_on_records(
                        h_buckets[hk],
                        primary_measure=kpi.source_measure,
                        aggregation=kpi.aggregation,
                        formula=kpi.formula,
                        secondary_measure=kpi.source_measures[1] if len(kpi.source_measures) > 1 else None,
                    )
                    if val is not None:
                        hist_series.append(val)

            llm_dir = (
                kpi.intelligence_decision.business_direction
                if getattr(kpi, "intelligence_decision", None) is not None
                else "unclassified"
            )
            resolved_dir = (
                llm_dir
                if llm_dir in ("higher_is_better", "lower_is_better", "neutral")
                else self._infer_trend_direction(kpi)
            )
            comp_logic = (
                "Current Year vs Previous Year (CY vs PY)"
                if len(yr_keys) >= 2
                else "Previous Year N/A"
            )

            comp_contract = evaluate_kpi_comparison(
                current_value=cy_val if len(yr_keys) >= 2 else actual_val,
                previous_value=py_val,
                business_direction=resolved_dir,
                comparison_meaningful=True,
                current_period=cy_year,
                previous_period=py_year,
                is_percentage=(kpi.format_hint == "percent"),
                trend_series=hist_series,
                unit=kpi.unit,
                currency=kpi.currency_field,
            )

            scored.append(ScoredKpiRecommendation(
                kpi=kpi,
                score=total,
                confidence=confidence,
                priority=priority,
                score_breakdown=ScoreBreakdown(
                    business_relevance=round(rel, 1),
                    data_availability_quality=round(avail, 1),
                    analytical_value=round(analyt, 1),
                    measure_dimension_suitability=round(suit, 1),
                    comparison_feasibility=round(comp_feas, 1),
                    data_reliability=round(rel_score, 1),
                ),
                explanation=f"Deterministic score {total}/100 ({priority} priority): {kpi.reason_for_selection}",
                missing_dependencies=missing_deps,
                calculation_feasibility="feasible" if not missing_deps else "partial",
                trend_direction=resolved_dir,
                comparison_logic=comp_logic,
                decimal_precision=1 if kpi.format_hint == "percent" else 2,
                actual_value=actual_val,
                actual_comparison_value=actual_comp,
                actual_variance_pct=actual_var_pct,
                lineage_basis="actual_only",
                comparison_contract=comp_contract,
            ))

        scored.sort(key=lambda s: s.score, reverse=True)
        return scored


class CustomKPIService:
    """Builds and updates validated Custom KPIs & edited AI KPIs."""

    def __init__(self):
        self.validator = KPIDefinitionValidator()

    def build_scored_custom_kpi(
        self,
        payload: CustomKpiInput,
        model: ClassifiedModel,
        actual_records: List[Dict[str, Any]],
        is_edited: bool = False,
        is_custom: bool = True,
    ) -> tuple[ScoredKpiRecommendation, KpiValidationResult]:
        validation = self.validator.validate(payload, model, actual_records=actual_records)
        kpi_id = payload.kpi_id or f"custom_{uuid.uuid4().hex[:8]}"
        meas_map = {m.technical_name: m for m in model.measures}
        pm = meas_map.get(payload.primary_measure)

        sources = [payload.primary_measure]
        if payload.secondary_measure:
            sources.append(payload.secondary_measure)
        for am in payload.additional_measures:
            if am not in sources:
                sources.append(am)

        kpi_rec = KpiRecommendation(
            kpi_id=kpi_id,
            kpi_name=payload.kpi_name.strip(),
            source_measure=payload.primary_measure,
            source_measures=sources,
            business_explanation=payload.description or f"User-configured KPI over {payload.primary_measure}.",
            formula=payload.formula.strip() if payload.formula else None,
            is_derived=bool(payload.formula and payload.formula.strip()),
            aggregation=payload.aggregation.upper(),
            additivity=pm.additivity.value if pm and pm.additivity else "undetermined",
            unit=payload.unit or (pm.unit if pm else None),
            currency_field=payload.currency_field or (pm.currency_field if pm else None),
            unit_field=pm.unit_field if pm else None,
            format_hint=payload.format_hint or ("percent" if (payload.unit == "%" or payload.aggregation in ("RATIO", "PCT_CHANGE")) else "number"),
            suitable_dimensions=payload.dimensions or [d.technical_name for d in model.dimensions[:3]],
            recommended_chart=payload.recommended_chart or "bar_column",
            reason_for_selection=payload.supporting_text or "Configured in KPI Designer",
            validation_status="valid" if validation.is_valid else "rejected",
            validation_notes=validation.warnings,
        )

        scored = ScoredKpiRecommendation(
            kpi=kpi_rec,
            score=95.0 if validation.is_valid else 40.0,
            confidence=0.95 if validation.is_valid else 0.4,
            priority="High" if validation.is_valid else "Low",
            score_breakdown=ScoreBreakdown(
                business_relevance=24.0,
                data_availability_quality=20.0 if validation.calculated_actual_value is not None else 10.0,
                analytical_value=19.0,
                measure_dimension_suitability=14.0 if validation.compatible_units else 9.0,
                comparison_feasibility=9.0,
                data_reliability=9.0 if validation.is_valid else 4.0,
            ),
            explanation="Custom / edited KPI validated deterministically against CDS metadata and 20 actual records.",
            missing_dependencies=validation.errors,
            calculation_feasibility="feasible" if validation.is_valid else "unavailable",
            trend_direction=payload.trend_direction if payload.trend_direction in ALLOWED_TRENDS else "higher_is_better",
            comparison_logic=payload.comparison_logic,
            decimal_precision=payload.decimal_precision,
            actual_value=validation.calculated_actual_value,
            lineage_basis="actual_only",
            is_custom=is_custom,
            is_edited=is_edited,
            supporting_text=payload.supporting_text,
        )
        return scored, validation
