"""
Universal KPI Comparison Engine.

Separates numerical direction ('increase' | 'decrease' | 'unchanged' | 'unavailable')
from business performance ('favourable' | 'unfavourable' | 'neutral' | 'unclassified')
and produces a standardized `KPIComparisonContract` for backend scoring, blueprints,
and frontend rendering.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, computed_field


DEFAULT_COLORS = {
    "favourable": "#16865B",
    "unfavourable": "#D14352",
    "neutral": "#64748B",
    "unclassified": "#64748B",
    "unavailable": "#64748B",
}


class KPIComparisonContract(BaseModel):
    currentPeriod: Optional[str] = None
    previousPeriod: Optional[str] = None
    currentValue: Optional[float] = None
    previousValue: Optional[float] = None
    absoluteVariance: Optional[float] = None
    percentageVariance: Optional[float] = None
    relativePercentageVariance: Optional[float] = None
    percentagePointVariance: Optional[float] = None
    varianceUnit: str = "%"                  # "%" | "pp"
    calculationStatus: str = "valid"         # valid | unverified | unavailable | zero_baseline
    businessDirection: str = "unclassified"  # higher_is_better | lower_is_better | neutral | unclassified
    comparisonMeaningful: bool = True
    comparisonStatus: str = "unavailable"    # available | unavailable | zero_baseline
    numericalDirection: str = "unavailable"  # increase | decrease | unchanged | unavailable
    performanceOutcome: str = "unclassified" # favourable | unfavourable | neutral | unclassified
    semanticColor: str = "#64748B"
    directionalIndicator: str = "none"       # up | down | flat | none
    trendSeries: List[float] = Field(default_factory=list)
    trendDirection: str = "unavailable"
    formatting: Dict[str, Any] = Field(default_factory=dict)
    unit: Optional[str] = None
    currency: Optional[str] = None

    @computed_field
    @property
    def current_value(self) -> Optional[float]:
        return self.currentValue

    @computed_field
    @property
    def previous_value(self) -> Optional[float]:
        return self.previousValue

    @computed_field
    @property
    def absolute_variance(self) -> Optional[float]:
        return self.absoluteVariance

    @computed_field
    @property
    def percentage_variance(self) -> Optional[float]:
        return self.percentageVariance

    @computed_field
    @property
    def numerical_direction(self) -> str:
        return self.numericalDirection

    @computed_field
    @property
    def directional_indicator(self) -> str:
        return self.directionalIndicator

    @computed_field
    @property
    def semantic_color(self) -> str:
        return self.semanticColor

    @computed_field
    @property
    def calculation_status(self) -> str:
        return self.calculationStatus

    @computed_field
    @property
    def comparison_period(self) -> Optional[str]:
        return self.currentPeriod

    @computed_field
    @property
    def previous_period(self) -> Optional[str]:
        return self.previousPeriod


def evaluate_kpi_comparison(
    current_value: Optional[float],
    previous_value: Optional[float],
    business_direction: str = "unclassified",
    comparison_meaningful: bool = True,
    current_period: Optional[str] = None,
    previous_period: Optional[str] = None,
    is_percentage: bool = False,
    semantic_color_rule: Optional[Dict[str, str]] = None,
    trend_series: Optional[List[float]] = None,
    unit: Optional[str] = None,
    currency: Optional[str] = None,
    decimals: int = 1,
    flat_threshold: float = 0.05,
    calculation_status: str = "valid",
) -> KPIComparisonContract:
    """Evaluate CY vs PY comparison using exact unrounded values."""
    b_dir = business_direction if business_direction in ("higher_is_better", "lower_is_better", "neutral", "unclassified") else "unclassified"
    series = list(trend_series or [])
    var_unit = "pp" if is_percentage else "%"
    fmt = {"numberFormat": "percent" if is_percentage else ("currency" if currency else "number"), "decimals": decimals}

    if calculation_status == "unverified":
        return KPIComparisonContract(
            currentPeriod=current_period,
            previousPeriod=previous_period,
            currentValue=None,
            previousValue=None,
            varianceUnit=var_unit,
            calculationStatus="unverified",
            businessDirection=b_dir,
            comparisonMeaningful=False,
            comparisonStatus="unavailable",
            numericalDirection="unavailable",
            performanceOutcome="unclassified",
            semanticColor=DEFAULT_COLORS["unclassified"],
            directionalIndicator="none",
            trendSeries=series,
            formatting=fmt,
            unit=unit,
            currency=currency,
        )

    if not comparison_meaningful or current_value is None or previous_value is None:
        return KPIComparisonContract(
            currentPeriod=current_period,
            previousPeriod=previous_period,
            currentValue=current_value,
            previousValue=previous_value,
            varianceUnit=var_unit,
            calculationStatus="unavailable",
            businessDirection=b_dir,
            comparisonMeaningful=comparison_meaningful,
            comparisonStatus="unavailable",
            numericalDirection="unavailable",
            performanceOutcome="unclassified" if b_dir == "unclassified" else "neutral",
            semanticColor=DEFAULT_COLORS["neutral"],
            directionalIndicator="none",
            trendSeries=series,
            formatting=fmt,
            unit=unit,
            currency=currency,
        )

    if previous_value == 0.0:
        return KPIComparisonContract(
            currentPeriod=current_period,
            previousPeriod=previous_period,
            currentValue=current_value,
            previousValue=previous_value,
            absoluteVariance=round(current_value - previous_value, 4),
            percentageVariance=None,
            relativePercentageVariance=None,
            percentagePointVariance=None,
            varianceUnit="%",
            calculationStatus="zero_baseline",
            businessDirection=b_dir,
            comparisonMeaningful=comparison_meaningful,
            comparisonStatus="zero_baseline",
            numericalDirection="unavailable",
            performanceOutcome="neutral",
            semanticColor=DEFAULT_COLORS["neutral"],
            directionalIndicator="none",
            trendSeries=series,
            formatting=fmt,
            unit=unit,
            currency=currency,
        )

    abs_var = round(current_value - previous_value, 4)
    rel_pct_var = round(((current_value - previous_value) / abs(previous_value)) * 100.0, 4)
    pp_var = round(abs_var, 4) if is_percentage else None
    pct_var = rel_pct_var

    # Universal purely numerical comparison rule (never overridden by higher_is_better / lower_is_better)
    if current_value > previous_value:
        num_dir = "increase"
        arrow = "up"
        outcome = "favourable"
        color = DEFAULT_COLORS["favourable"]
    elif current_value < previous_value:
        num_dir = "decrease"
        arrow = "down"
        outcome = "unfavourable"
        color = DEFAULT_COLORS["unfavourable"]
    else:
        num_dir = "unchanged"
        arrow = "flat"
        outcome = "neutral"
        color = DEFAULT_COLORS["neutral"]

    return KPIComparisonContract(
        currentPeriod=current_period,
        previousPeriod=previous_period,
        currentValue=current_value,
        previousValue=previous_value,
        absoluteVariance=abs_var,
        percentageVariance=pct_var,
        relativePercentageVariance=rel_pct_var,
        percentagePointVariance=pp_var,
        varianceUnit="%",
        calculationStatus="valid",
        businessDirection=b_dir,
        comparisonMeaningful=comparison_meaningful,
        comparisonStatus="available",
        numericalDirection=num_dir,
        performanceOutcome=outcome,
        semanticColor=color,
        directionalIndicator=arrow,
        trendSeries=series,
        trendDirection=num_dir,
        formatting=fmt,
        unit=unit,
        currency=currency,
    )
