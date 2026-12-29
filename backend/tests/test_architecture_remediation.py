from pathlib import Path
import pytest

from agents.cds_metadata_context import build_coarse_field_stats, build_sanitized_cds_context
from agents.cds_multi_model import ChartRecommendationService
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.synthetic_data import (
    SYNTHETIC_RECORD_COUNT,
    SyntheticBusinessDataGenerator,
    synthetic_sample_prompt,
)
from clients.llm_client import LLMPrivacyViolationError, assert_no_business_records


def _sample_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(
            technical_name="CalendarMonth",
            label="Calendar Month",
            data_type="string",
            role=ClassifiedRole.TIME,
            dimension_category=DimensionCategory.TIME,
            position=1,
        ),
        ClassifiedField(
            technical_name="Customer",
            label="Customer",
            data_type="string",
            role=ClassifiedRole.DIMENSION,
            dimension_category=DimensionCategory.PARTNER,
            position=2,
        ),
        ClassifiedField(
            technical_name="NetAmountInEUR",
            label="Net Amount EUR",
            data_type="decimal",
            role=ClassifiedRole.MEASURE,
            semantic_type="currency",
            additivity=Additivity.ADDITIVE,
            aggregation="SUM",
            unit="EUR",
            currency_field="Currency",
            kpi_suitable=True,
            position=3,
        ),
        ClassifiedField(
            technical_name="CostAmountInEUR",
            label="Cost Amount EUR",
            data_type="decimal",
            role=ClassifiedRole.MEASURE,
            semantic_type="currency",
            additivity=Additivity.ADDITIVE,
            aggregation="SUM",
            unit="EUR",
            currency_field="Currency",
            kpi_suitable=True,
            position=4,
        ),
        ClassifiedField(
            technical_name="Currency",
            label="Currency",
            data_type="string",
            role=ClassifiedRole.DIMENSION,
            dimension_category=DimensionCategory.CURRENCY_UNIT,
            position=5,
        ),
    ]
    measures = [f for f in fields if f.role == ClassifiedRole.MEASURE]
    dimensions = [f for f in fields if f.role != ClassifiedRole.MEASURE]
    time_dims = [f for f in fields if f.role == ClassifiedRole.TIME]
    kpi_measures = [f for f in fields if f.kpi_suitable]
    return ClassifiedModel(
        model_id="ZI_TEST_SALES",
        space_id="SAP_100",
        display_name="Test Sales",
        description="Test model",
        source_type="s4hana_cds",
        entity_name="ZI_TEST_SALES",
        fields=fields,
        measures=measures,
        dimensions=dimensions,
        time_dimensions=time_dims,
        kpi_suitable_measures=kpi_measures,
        summary=ClassificationSummary(
            total_fields=len(fields),
            measure_count=len(measures),
            kpi_suitable_measure_count=len(kpi_measures),
            hidden_measure_count=0,
            dimension_count=len(dimensions),
            time_dimension_count=len(time_dims),
            hierarchy_count=0,
            has_time=bool(time_dims),
        ),
    )


def test_privacy_guard_blocks_synthetic_and_bypass_payloads():
    with pytest.raises(LLMPrivacyViolationError):
        assert_no_business_records("", '{"synthetic_rows": [{"NetAmountInEUR": 100}]}')
    with pytest.raises(LLMPrivacyViolationError):
        assert_no_business_records("", '{"table_csv": "CY,2026-01,V1,1000\\nPY,2025-01,V1,900"}')
    with pytest.raises(LLMPrivacyViolationError):
        assert_no_business_records("", "SYNTHETIC SAMPLE RECORDS (80 generated records)\nCSV columns: a,b")
    with pytest.raises(LLMPrivacyViolationError):
        assert_no_business_records("", '{"posting_date": "2026-01-15"}')
    with pytest.raises(LLMPrivacyViolationError):
        assert_no_business_records("", "raw token /Date(1735689600000)/ leaked")
    with pytest.raises(LLMPrivacyViolationError):
        assert_no_business_records("", '{"sample_rows": ["SECRET_CUST_99"]}')

    # Legitimate metadata + coarse stats must pass
    assert_no_business_records(
        "Return JSON.",
        '{"sample_rows": [], "cardinality_bucket": "low", "has_nulls": false, "data_rows_included": 0}',
    )


def test_synthetic_sample_prompt_is_hard_disabled():
    assert synthetic_sample_prompt({"record_count": 80, "totals": [], "columns": ["a"], "table_csv": "1"}) == ""


def test_coarse_stats_expose_only_buckets_and_null_flags():
    model = _sample_model()
    rows = [
        {"CalendarMonth": "01", "Customer": "SECRET_CUSTOMER_9999", "NetAmountInEUR": 12345.67, "CostAmountInEUR": 8000, "Currency": "EUR"},
        {"CalendarMonth": "02", "Customer": None, "NetAmountInEUR": 23456.78, "CostAmountInEUR": 12000, "Currency": "EUR"},
    ]
    coarse = build_coarse_field_stats(rows, model)
    assert set(coarse["Customer"].keys()) == {"cardinality_bucket", "has_nulls"}
    assert coarse["Customer"]["cardinality_bucket"] == "low"
    assert coarse["Customer"]["has_nulls"] is True
    ctx = build_sanitized_cds_context(model, coarse_stats=coarse)
    assert ctx["data_rows_included"] == 0
    assert ctx["synthetic_rows_included"] == 0
    assert "SECRET_CUSTOMER_9999" not in str(ctx)
    assert "12345.67" not in str(ctx)


def test_semantic_validation_rejects_unverified_pct_and_dso():
    model = _sample_model()
    unverified_pct = ClassifiedField(
        technical_name="CreditUtilisationPct",
        label="Credit Utilization %",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="ratio",
        additivity=Additivity.NON_ADDITIVE,
        aggregation=None,
    )
    unverified_dso = ClassifiedField(
        technical_name="DaysSalesOutstanding",
        label="Days Sales Outstanding",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="duration",
        additivity=Additivity.NON_ADDITIVE,
        aggregation=None,
    )
    verified_avg_pct = ClassifiedField(
        technical_name="CreditUtilisationPct",
        label="Credit Utilization %",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="ratio",
        additivity=Additivity.NON_ADDITIVE,
        aggregation="AVG",
        annotations={"Aggregation.default": "#AVG", "Aggregation.verified": True},
    )
    gross_margin_eur = ClassifiedField(
        technical_name="GrossMarginInEUR",
        label="Gross Margin EUR",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="Currency",
    )

    assert ChartRecommendationService._check_measure_semantic_validity(unverified_pct, "AVG", model) is not None
    assert ChartRecommendationService._check_measure_semantic_validity(unverified_pct, "SUM", model) is not None
    assert ChartRecommendationService._check_measure_semantic_validity(unverified_dso, "AVG", model) is not None
    assert ChartRecommendationService._check_measure_semantic_validity(verified_avg_pct, "AVG", model) is None
    assert ChartRecommendationService._check_measure_semantic_validity(gross_margin_eur, "SUM", model) is None


def test_mixed_synthetic_data_has_80_rows_and_varied_growth():
    model = _sample_model()
    actual = [
        {"CalendarMonth": f"0{i}", "Customer": f"C{i}", "NetAmountInEUR": 10000.0 * i, "CostAmountInEUR": 6500.0 * i, "Currency": "EUR"}
        for i in range(1, 7)
    ]
    gen = SyntheticBusinessDataGenerator()
    rows = gen.generate_from_actual(actual, model, count=SYNTHETIC_RECORD_COUNT, seed=42, scenario="mixed")
    assert len(rows) == 80
    assert all(r["__lineage"] == "synthetic" for r in rows)
    cy_sum = sum(r["NetAmountInEUR"] for r in rows if r["__period"] == "CY")
    py_sum = sum(r["NetAmountInEUR"] for r in rows if r["__period"] == "PY")
    assert cy_sum > 0 and py_sum > 0
    # Verify individual customer buckets contain both positive and negative CY/PY changes
    cust_deltas = []
    for cust in {r["Customer"] for r in rows}:
        c_cy = sum(r["NetAmountInEUR"] for r in rows if r["Customer"] == cust and r["__period"] == "CY")
        c_py = sum(r["NetAmountInEUR"] for r in rows if r["Customer"] == cust and r["__period"] == "PY")
        if c_py > 0:
            cust_deltas.append(c_cy - c_py)
    assert any(d > 0 for d in cust_deltas)
    assert any(d < 0 for d in cust_deltas)


def test_main_does_not_auto_top_up_charts():
    main_path = Path(__file__).resolve().parent.parent / "main.py"
    src = main_path.read_text(encoding="utf-8")
    assert "chart_service.top_up_from_metadata(" not in src
    assert "build_synthetic_llm_sample(" not in src
