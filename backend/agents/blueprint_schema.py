"""
Centralized, Strongly Typed SAC Blueprint Data Model (Pydantic v2).

Provides versioned schemas for:
- Dashboard metadata & layout & design system theme
- Centralized Field Registry & DataModelRegistry (derived from ClassifiedModel)
- Calculated Measure specifications
- KPI, Chart, and Table blueprint configurations
- Global Filters & Interaction rules
- Playwright Execution Plan & Step models
- Blueprint Validation Result & Readiness levels
- Backward-compatible `SACBlueprint` supporting v2.0.0 and v3.0.0 payloads
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agents.classifier import ClassifiedField, ClassifiedModel, ClassifiedRole


HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ValidationSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    UNVERIFIED = "unverified"


class MeasureValidationStatus(str, Enum):
    VALID = "valid"
    WARNING = "warning"
    INVALID = "invalid"
    UNVERIFIED = "unverified"


class SACCompatibilityState(str, Enum):
    VERIFIED_NATIVE = "verified_native"
    VERIFIED_LIMITED = "verified_limited"
    REQUIRES_MANUAL_CONFIGURATION = "requires_manual_configuration"
    UNSUPPORTED = "unsupported"
    UNVERIFIED = "unverified"
    # Legacy aliases preserved for backward compatibility
    NATIVE = "native"
    LIMITED = "limited"
    MANUAL = "manual"


class ExecutionStepState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    REQUIRES_HUMAN_APPROVAL = "requires_human_approval"
    UNVERIFIED = "unverified"


class BlueprintReadinessLevel(str, Enum):
    DRAFT = "draft"
    VALIDATED = "validated"
    PARTIALLY_EXECUTABLE = "partially_executable"
    EXECUTION_READY = "execution_ready"


class FieldSemanticCategory(str, Enum):
    CURRENCY = "currency"
    QUANTITY = "quantity"
    DATE = "date"
    TIMESTAMP = "timestamp"
    PERCENTAGE = "percentage"
    INTEGER = "integer"
    DECIMAL = "decimal"
    IDENTIFIER = "identifier"
    TEXT = "text"
    BOOLEAN = "boolean"
    UNKNOWN = "unknown"


class WidgetPosition(BaseModel):
    model_config = ConfigDict(extra="allow")

    x: int = Field(default=0, ge=0)
    y: int = Field(default=0, ge=0)
    width: int = Field(default=320, gt=0)
    height: int = Field(default=240, gt=0)
    minWidth: int = Field(default=160, gt=0)
    minHeight: int = Field(default=80, gt=0)
    zIndex: int = Field(default=2, ge=0)
    gridColumn: Optional[int] = Field(default=None, ge=1)
    gridRow: Optional[int] = Field(default=None, ge=1)
    responsiveColSpan: int = Field(default=4, ge=1, le=12)


class DashboardMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    blueprintVersion: str = "2.0.0"
    dashboardId: str
    dashboardName: str
    description: str = ""
    businessObjective: Optional[str] = None
    businessDomain: Optional[str] = None
    sourceCdsView: str = ""
    sourceTechnicalName: str = ""
    sourceModels: List[str] = Field(default_factory=list)
    sourceSapSystemId: str = "unknown"
    createdAt: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    canvasWidth: int = Field(default=1440, gt=0)
    canvasHeight: int = Field(default=900, gt=0)
    theme: str = "Royal Blue Enterprise"
    layoutConfiguration: Dict[str, Any] = Field(default_factory=dict)
    pageNavigation: List[Dict[str, Any]] = Field(default_factory=list)
    globalFilters: List[Any] = Field(default_factory=list)
    widgetCount: int = Field(default=0, ge=0)

    @field_validator("dashboardId", "dashboardName")
    @classmethod
    def _non_empty_id_and_name(cls, v: str) -> str:
        if not str(v or "").strip():
            raise ValueError("dashboardId and dashboardName must be non-empty.")
        return str(v).strip()


class FieldRegistryEntry(BaseModel):
    model_config = ConfigDict(extra="allow")

    technicalFieldName: str
    displayLabel: str = ""
    description: str = ""
    sourceCDSView: str
    dataType: str = "unknown"
    semanticType: FieldSemanticCategory = FieldSemanticCategory.UNKNOWN
    role: str = "dimension"  # dimension | measure | time | hierarchy
    aggregationBehavior: str = "unknown"
    currencyReference: Optional[str] = None
    unitReference: Optional[str] = None
    nullable: Optional[bool] = None
    filterEligible: bool = True
    sortEligible: bool = True
    isCalculated: bool = False
    sourceMetadata: Dict[str, Any] = Field(default_factory=dict)


class DataModelRegistry(BaseModel):
    model_config = ConfigDict(extra="allow")

    sourceModels: List[str] = Field(default_factory=list)
    fieldRegistry: Dict[str, FieldRegistryEntry] = Field(default_factory=dict)
    totalFields: int = 0
    measureCount: int = 0
    dimensionCount: int = 0
    timeDimensionCount: int = 0


def _map_semantic_category(field: ClassifiedField) -> FieldSemanticCategory:
    """Map ClassifiedField metadata to FieldSemanticCategory without guessing from field names."""
    sem = (field.semantic_type or "").lower()
    dt = (field.data_type or "").lower()
    unit_u = (field.unit or "").strip().upper()
    anns = field.annotations or {}

    if field.currency_field or sem == "currency" or str(anns.get("sap:semantics", "")).lower() == "amount":
        return FieldSemanticCategory.CURRENCY
    if unit_u in {"%", "PCT", "PERCENT", "PERCENTAGE"} or sem == "ratio":
        return FieldSemanticCategory.PERCENTAGE
    if field.unit_field or sem == "quantity" or str(anns.get("sap:semantics", "")).lower() == "quantity":
        return FieldSemanticCategory.QUANTITY
    if field.role == ClassifiedRole.TIME or "date" in dt:
        return FieldSemanticCategory.DATE
    if "timestamp" in dt or "utclong" in dt:
        return FieldSemanticCategory.TIMESTAMP
    if "bool" in dt:
        return FieldSemanticCategory.BOOLEAN
    if "int" in dt:
        return FieldSemanticCategory.INTEGER
    if any(k in dt for k in ("dec", "curr", "quan", "float", "num")):
        return FieldSemanticCategory.DECIMAL
    if field.is_key:
        return FieldSemanticCategory.IDENTIFIER
    if any(k in dt for k in ("char", "string", "str")):
        return FieldSemanticCategory.TEXT
    return FieldSemanticCategory.UNKNOWN


def build_field_registry_from_models(models: Sequence[ClassifiedModel]) -> DataModelRegistry:
    """
    Build a metadata-only DataModelRegistry directly from ClassifiedModel instances.
    Never infers currency or unit semantics from field names alone; preserves
    missing values as None / 'unknown'.
    """
    registry: Dict[str, FieldRegistryEntry] = {}
    source_models: List[str] = []
    measure_count = 0
    dim_count = 0
    time_count = 0

    for model in models:
        if model.model_id not in source_models:
            source_models.append(model.model_id)
        for f in model.fields:
            if f.is_hidden:
                continue
            key = f"{model.model_id}.{f.technical_name}" if len(models) > 1 else f.technical_name
            role_val = f.role.value if hasattr(f.role, "value") else str(f.role)
            if role_val == "measure":
                measure_count += 1
            elif role_val == "time":
                time_count += 1
            else:
                dim_count += 1

            agg_behavior = f.aggregation if f.aggregation else ("NONE" if role_val != "measure" else "unknown")
            curr_ref = f.currency_field or (f.unit if _map_semantic_category(f) == FieldSemanticCategory.CURRENCY else None)
            unit_ref = f.unit_field or (f.unit if _map_semantic_category(f) == FieldSemanticCategory.QUANTITY else None)

            registry[key] = FieldRegistryEntry(
                technicalFieldName=f.technical_name,
                displayLabel=f.label or f.technical_name,
                description=f.description or "",
                sourceCDSView=model.model_id,
                dataType=f.data_type or "unknown",
                semanticType=_map_semantic_category(f),
                role=role_val,
                aggregationBehavior=agg_behavior,
                currencyReference=curr_ref,
                unitReference=unit_ref,
                nullable=None,
                filterEligible=(role_val != "measure"),
                sortEligible=True,
                isCalculated=bool((f.annotations or {}).get("AnalyticsDetails.calculatedMeasure")),
                validationStatus=(
                    "unverified"
                    if (role_val == "measure" and _map_semantic_category(f) in (FieldSemanticCategory.CURRENCY, FieldSemanticCategory.QUANTITY) and not (curr_ref or unit_ref))
                    else "valid"
                ),
                businessExplanation=f.description or f"{f.label or f.technical_name} ({role_val})",
                sourceMetadata={
                    "isKey": f.is_key,
                    "additivity": f.additivity.value if hasattr(f.additivity, "value") else str(f.additivity),
                    "dimensionCategory": f.dimension_category.value if f.dimension_category else None,
                    "annotations": f.annotations or {},
                },
            )

    return DataModelRegistry(
        sourceModels=source_models,
        fieldRegistry=registry,
        totalFields=len(registry),
        measureCount=measure_count,
        dimensionCount=dim_count,
        timeDimensionCount=time_count,
    )


class CalculatedMeasureSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    measureId: str = ""
    technicalName: str = ""
    displayLabel: str
    businessDescription: str = ""
    formula: str
    formulaType: str = "arithmetic"  # ratio | growth | average | arithmetic | aggregation
    inputFields: List[str] = Field(default_factory=list)
    aggregationLevel: str = "post_aggregation"
    outputDataType: str = "number"
    outputCurrency: Optional[str] = None
    outputUnit: Optional[str] = None
    nullHandling: str = "ignore_nulls"
    divisionByZeroHandling: str = "return_null_with_status"
    validationStatus: MeasureValidationStatus = MeasureValidationStatus.VALID
    validationErrors: List[str] = Field(default_factory=list)
    validationWarnings: List[str] = Field(default_factory=list)
    businessAssumptions: List[str] = Field(default_factory=list)


class KpiBlueprintConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    kpiId: str
    kpiName: str
    businessDefinition: str = ""
    primaryMeasure: str
    secondaryMeasure: Optional[str] = None
    formula: Optional[str] = None
    aggregation: str = "SUM"
    numberFormat: str = "number"
    currency: Optional[str] = None
    unit: Optional[str] = None
    decimalPrecision: int = Field(default=2, ge=0, le=6)
    prefix: str = ""
    suffix: str = ""
    conditionalFormatting: Dict[str, Any] = Field(default_factory=dict)
    comparison: Dict[str, Any] = Field(default_factory=lambda: {"available": False, "reason": "unknown"})
    trend: Dict[str, Any] = Field(default_factory=lambda: {"direction": "higher_is_better"})
    builderConfig: Dict[str, Any] = Field(default_factory=dict)
    styling: Dict[str, Any] = Field(default_factory=dict)
    sacCompatibility: Dict[str, Any] = Field(default_factory=dict)


class ChartBlueprintConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    chartId: str
    chartTitle: str
    chartDescription: str = ""
    chartType: str
    sourceModel: str
    dimensions: List[str] = Field(default_factory=list)
    measures: List[str] = Field(default_factory=list)
    aggregation: str = "SUM"
    sorting: Dict[str, Any] = Field(default_factory=dict)
    topN: Optional[Dict[str, Any]] = None
    filters: List[Any] = Field(default_factory=list)
    drillDown: List[str] = Field(default_factory=list)
    legend: Dict[str, Any] = Field(default_factory=dict)
    axes: Dict[str, Any] = Field(default_factory=dict)
    dataLabels: Dict[str, Any] = Field(default_factory=dict)
    tooltip: Dict[str, Any] = Field(default_factory=dict)
    colorPalette: List[str] = Field(default_factory=lambda: ["#1769C2", "#8DBCE8", "#163A5F", "#45A1D9"])
    conditionalFormatting: Dict[str, Any] = Field(default_factory=dict)
    numberFormat: str = "compact"
    currencyOrUnit: Optional[str] = None
    builderConfig: Dict[str, Any] = Field(default_factory=dict)
    styling: Dict[str, Any] = Field(default_factory=dict)
    sacCompatibility: Dict[str, Any] = Field(default_factory=dict)


class TableBlueprintConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    tableId: str
    title: str
    dimensions: List[str] = Field(default_factory=list)
    measures: List[str] = Field(default_factory=list)
    columnOrder: List[str] = Field(default_factory=list)
    sorting: Dict[str, Any] = Field(default_factory=dict)
    conditionalFormatting: Dict[str, Any] = Field(default_factory=dict)
    numberFormat: str = "compact"
    totals: Dict[str, Any] = Field(default_factory=lambda: {"showTotalRow": True, "showSubtotals": False})
    styling: Dict[str, Any] = Field(default_factory=dict)


class GlobalFilterSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    filterId: str
    technicalFieldName: str
    displayLabel: str
    filterType: str = "multi_select_dropdown"
    selectionMode: str = "multi"
    defaultValue: Optional[Any] = None
    availableValuesSource: str = "sap_cds_value_help"
    cardinality: str = "unknown"  # integer string or 'unknown' when not fully queried
    required: bool = False
    validationRules: List[str] = Field(default_factory=list)
    associatedWidgets: List[str] = Field(default_factory=list)
    crossFilterBehavior: str = "filter_compatible_widgets"
    resetBehavior: str = "clear_to_all"
    sacCompatibility: Dict[str, Any] = Field(default_factory=lambda: {"status": SACCompatibilityState.UNVERIFIED.value})


class InteractionRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    interactionId: str
    interactionType: str  # global_filter | widget_filter | linked_analysis | drill_down | navigation | reset_filters
    sourceWidgetId: Optional[str] = None
    targetWidgetIds: List[str] = Field(default_factory=list)
    dimension: Optional[str] = None
    supported: bool = True
    notes: str = ""


class LayoutSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    canvasWidth: int = Field(default=1440, gt=0)
    canvasHeight: int = Field(default=900, gt=0)
    gridColumns: int = Field(default=12, gt=0)
    gridRows: Optional[int] = None
    horizontalSpacingPx: int = Field(default=12, ge=0)
    verticalSpacingPx: int = Field(default=12, ge=0)
    pageMarginsPx: Dict[str, int] = Field(default_factory=lambda: {"top": 16, "right": 16, "bottom": 16, "left": 16})
    responsiveBreakpoints: Dict[str, int] = Field(default_factory=lambda: {"desktop": 1200, "tablet": 768, "mobile": 480})
    widgetAlignment: str = "grid_balanced"
    pageNavigation: List[Dict[str, Any]] = Field(default_factory=list)


class DesignSystemTheme(BaseModel):
    model_config = ConfigDict(extra="allow")

    themeName: str = "Royal Blue Enterprise"
    primaryColor: str = "#1769C2"
    secondaryColor: str = "#163A5F"
    backgroundColor: str = "#F4F8FD"
    surfaceColor: str = "#FFFFFF"
    textColors: Dict[str, str] = Field(default_factory=lambda: {"primary": "#163A5F", "secondary": "#657C93", "muted": "#94A3B8"})
    borderColor: str = "#D8E5F1"
    typography: Dict[str, Any] = Field(default_factory=lambda: {"fontFamily": "Inter, IBM Plex Sans, sans-serif", "titleSizePx": 14, "kpiSizePx": 23})
    borderRadiusPx: int = 4
    boxShadow: str = "0 1px 3px rgba(18, 52, 90, 0.04)"
    chartColorPalette: List[str] = Field(default_factory=lambda: ["#1769C2", "#8DBCE8", "#163A5F", "#45A1D9", "#A8D5F2", "#5B83B4"])
    kpiColorRules: Dict[str, str] = Field(default_factory=lambda: {"positive": "#13865C", "negative": "#D04452", "neutral": "#718096"})

    @field_validator("primaryColor", "secondaryColor", "backgroundColor", "surfaceColor", "borderColor")
    @classmethod
    def _validate_hex(cls, v: str) -> str:
        if not HEX_COLOR_PATTERN.match(str(v or "")):
            raise ValueError(f"Invalid HEX color '{v}'. Expected #RRGGBB.")
        return v


class ExecutionStep(BaseModel):
    model_config = ConfigDict(extra="allow")

    stepId: str
    description: str
    actionType: str
    targetComponent: str
    requiredInput: Dict[str, Any] = Field(default_factory=dict)
    preconditions: List[str] = Field(default_factory=list)
    expectedResult: str = ""
    verificationCondition: str = ""
    retryPolicy: Dict[str, Any] = Field(default_factory=lambda: {"maxRetries": 2, "backoffSeconds": 2})
    timeoutSeconds: int = Field(default=30, gt=0)
    failureHandling: str = "abort_and_capture_screenshot"
    dependencies: List[str] = Field(default_factory=list)
    state: ExecutionStepState = ExecutionStepState.UNVERIFIED
    requiresHumanApproval: bool = False


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="allow")

    planId: str
    targetPlatform: str = "SAP Analytics Cloud"
    readinessLevel: BlueprintReadinessLevel = BlueprintReadinessLevel.DRAFT
    steps: List[ExecutionStep] = Field(default_factory=list)
    unverifiedNotice: str = "Live SAC UI selectors have not been inspected; execution steps are unverified."


class ValidationIssue(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str
    severity: ValidationSeverity
    component: str
    message: str


class BlueprintValidationResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    valid: bool = True
    overallStatus: ValidationSeverity = ValidationSeverity.INFO
    readinessLevel: BlueprintReadinessLevel = BlueprintReadinessLevel.DRAFT
    errors: List[ValidationIssue] = Field(default_factory=list)
    warnings: List[ValidationIssue] = Field(default_factory=list)
    unverified: List[ValidationIssue] = Field(default_factory=list)
    validatedComponents: Dict[str, int] = Field(default_factory=dict)


class ExecutionContract(BaseModel):
    model_config = ConfigDict(extra="allow")

    widgetId: str
    action: str
    actionType: str
    sourceModel: str
    dimensions: List[str] = Field(default_factory=list)
    measures: List[str] = Field(default_factory=list)
    aggregation: str = "SUM"
    dependencies: List[str] = Field(default_factory=list)
    preconditions: List[str] = Field(default_factory=lambda: ["story_is_open", "story_is_in_edit_mode", "source_model_is_available"])
    expectedResult: List[str] = Field(default_factory=list)
    verificationConditions: List[str] = Field(default_factory=list)
    retryPolicy: Dict[str, Any] = Field(default_factory=lambda: {"maxRetries": 2, "backoffSeconds": 2})
    timeoutSeconds: int = Field(default=30, gt=0)
    screenshotCheckpoint: str = ""
    recoveryCheckpoint: str = ""
    status: str = "pending"
    automationStatus: str = "unverified"


class BlueprintQualityScore(BaseModel):
    model_config = ConfigDict(extra="allow")

    overallScore: float = Field(default=0.0, ge=0.0, le=100.0)
    categoryScores: Dict[str, float] = Field(default_factory=dict)
    maxCategoryScores: Dict[str, float] = Field(default_factory=lambda: {
        "metadataCompleteness": 15.0,
        "businessSemanticCorrectness": 20.0,
        "kpiCorrectness": 15.0,
        "chartConfiguration": 15.0,
        "filterCorrectness": 10.0,
        "layoutCompleteness": 10.0,
        "sacCompatibility": 10.0,
        "executionContractCompleteness": 5.0,
    })
    criticalIssues: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    unverifiedComponents: List[str] = Field(default_factory=list)
    recommendedCorrections: List[str] = Field(default_factory=list)


class SACBlueprint(BaseModel):
    """Root SAC Blueprint model supporting v2.0.0 and v3.0.0 payloads."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    blueprintVersion: str = "2.0.0"
    sacRegistryVersion: str = "1.0.0"
    dashboard: DashboardMetadata
    dataModel: Optional[DataModelRegistry] = None
    calculatedMeasures: List[Dict[str, Any]] = Field(default_factory=list)
    widgets: List[Dict[str, Any]] = Field(default_factory=list)
    layout: Optional[LayoutSpec] = None
    designSystem: Optional[DesignSystemTheme] = None
    interactions: List[InteractionRule] = Field(default_factory=list)
    executionPlan: Optional[ExecutionPlan] = None
    validationResult: Optional[BlueprintValidationResult] = None
    qualityScore: Optional[BlueprintQualityScore] = None
    sacCompatibilitySummary: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _ensure_widget_count(self) -> "SACBlueprint":
        if self.dashboard.widgetCount == 0 and self.widgets:
            self.dashboard.widgetCount = len(self.widgets)
        return self

    @classmethod
    def from_legacy_dict(cls, payload: Dict[str, Any]) -> "SACBlueprint":
        """Load a v2.0.0 or v3.0.0 blueprint dictionary into a validated SACBlueprint."""
        if not isinstance(payload, dict):
            raise ValueError("Blueprint payload must be a JSON object.")
        return cls.model_validate(payload)
