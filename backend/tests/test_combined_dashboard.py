"""One dashboard with widgets of two models that have no relationship with each other, as in a SAC story."""

from agents.cds_multi_model import MultiDashboardGenerator, UserDashboardConfig, UserDashboardWidgetConfig
from agents.kpi_recommender import _formula_key
from tests.test_sac_story_construction import _make_model


def test_widgets_keep_their_own_source_model_without_a_relationship():
    sales = _make_model()
    credit = _make_model().model_copy(update={"model_id": "ZA_CREDIT", "display_name": "Credit"})
    chart = {"title": "Sales by Org", "chart_type": "bar_column", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"]}
    dash = UserDashboardConfig(dashboard_id="both", name="Both", widgets=[
        UserDashboardWidgetConfig(widget_id=f"{m.model_id}__ch", kind="chart", source_model_id=m.model_id, chart=chart) for m in (sales, credit)
    ])
    out = MultiDashboardGenerator().generate_dashboards([dash], {m.model_id: m for m in (sales, credit)}, [])[0]
    assert out["source_models"] == ["ZI_STORY_TEST", "ZA_CREDIT"]
    assert [w["source_model_id"] for w in out["chart_widgets"]] == ["ZI_STORY_TEST", "ZA_CREDIT"]


def test_the_same_ratio_written_differently_is_one_kpi():
    same = ["SUM(OverdueAmount) / SUM(OpenAmount) * 100", "(SUM(OverdueAmount) / SUM(OpenAmount)) * 100", "SUM(OverdueAmount) / NULLIF(SUM(OpenAmount), 0) * 100"]
    assert len({_formula_key(f) for f in same}) == 1
    assert _formula_key("SUM(OpenAmount) / SUM(OverdueAmount) * 100") != _formula_key(same[0])
    assert _formula_key("(SUM(A) - SUM(B)) / SUM(A) * 100") != _formula_key("SUM(B) / SUM(A) * 100")
