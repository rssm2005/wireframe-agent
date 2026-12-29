"""One LLM call -> validated page/chart blueprint, with a rule-based fallback.

STRICT PRIVACY: Metadata-only. Actual SAP business rows are NEVER sent to any external LLM.
All external LLM calls are routed through `clients.llm_client.generate_recommendation_with_meta`.
"""
import hashlib, json, os, re
from pathlib import Path

from clients.llm_client import generate_recommendation_with_meta

CACHE = Path(__file__).resolve().parent.parent / ".plan_cache"
CHARTS = {"line", "bar", "column", "donut", "stacked_bar"}
# Hard-disabled by security policy: even if LLM_SEND_SAMPLE_ROWS=true is set in env, actual rows are never sent.
LLM_SEND_SAMPLE_ROWS_DEFAULT = False
SYSTEM = """You design SAP Analytics Cloud pages. Use only the technical field names given. Return JSON:
{"title":str,"kpis":[{"title":str,"measure":str}],
"charts":[{"title":str,"type":"line|bar|column|donut|stacked_bar","measure":str,"dimensions":[str],"question":str}],
"filters":[str]}
Give 14 kpis (fewer only if there are fewer measures) and 10 charts, best first. Each chart answers a different business question. line needs a time dimension; stacked_bar needs two dimensions; all others one. No business data rows are provided; rely strictly on CDS metadata."""

def fields(model):
    visible = lambda xs: [f for f in xs if not f.is_hidden]
    measures = {f.technical_name: f for f in visible(model.measures)}
    time = {f.technical_name: f for f in visible(model.time_dimensions)}
    dims = {f.technical_name: f for f in visible(model.dimensions)
            if str(getattr(f.dimension_category, "value", "")) not in ("document", "currency_unit")}
    return measures, {**time, **dims}, set(time)

def call_llm(prompt):
    """Route blueprint generation through the centralized llm_client (fallback, retries, circuit breaker, privacy guard)."""
    res = generate_recommendation_with_meta(SYSTEM, prompt)
    if res.success and res.generated_text:
        try:
            parsed = json.loads(res.generated_text)
            if isinstance(parsed, dict):
                return parsed, res.model or res.provider, []
            return {}, None, ["LLM returned non-object JSON payload"]
        except json.JSONDecodeError as exc:
            return {}, None, [f"Invalid JSON from LLM: {exc}"]
    err = res.error_summary or res.error_category or "no LLM key configured"
    return {}, None, [err]

def kpi_target(count):
    """More measures in the model -> more KPI tiles (at most 7)."""
    return 7 if count >= 12 else 6 if count >= 8 else 5 if count >= 5 else count

def base_name(m):
    """Treat currency variants of one measure as the same KPI."""
    return re.sub(r"(InCompanyCodeCurrency|InTransactionCurrency|InGlobalCurrency|InDisplayCurrency|InEUR|InUSD)$", "", m, flags=re.I).lower()

def select(raw, measures, dims, time):
    """Validate LLM candidates, then fill any gaps by rule."""
    def agg(m):
        f = measures[m]
        return "AVG" if str(getattr(f.additivity, "value", "")) == "non_additive" else (f.aggregation or "SUM")

    ranked = sorted(measures, key=lambda m: agg(m) == "AVG")
    items = lambda key: [x for x in (raw.get(key) or []) if isinstance(x, dict)] if isinstance(raw.get(key), list) else []
    kpis, seen = [], set()
    for k in items("kpis") + [{"measure": m} for m in ranked]:
        m = k.get("measure")
        if isinstance(m, str) and m in measures and base_name(m) not in seen and len(kpis) < kpi_target(len(measures)):
            seen.add(base_name(m))
            kpis.append({"title": str(k.get("title") or measures[m].label), "measure": m, "aggregation": agg(m),
                         "comparison": "previous_year" if time else None})

    charts, used = [], set()
    def add(c):
        m, d, t = c.get("measure"), c.get("dimensions"), c.get("type")
        if len(charts) >= 5 or t not in CHARTS or not isinstance(m, str) or m not in measures:
            return
        if not isinstance(d, list) or len(d) != (2 if t == "stacked_bar" else 1):
            return
        if not all(isinstance(x, str) and x in dims for x in d) or len(set(d)) != len(d):
            return
        if (t == "line" and d[0] not in time) or (t == "donut" and (d[0] in time or agg(m) == "AVG")):
            return
        if (m, tuple(d)) in used:
            return
        used.add((m, tuple(d)))
        charts.append({"title": str(c.get("title") or f"{measures[m].label} by {dims[d[0]].label}"), "type": t,
                       "measure": m, "aggregation": agg(m), "dimensions": d, "question": str(c.get("question") or "")})

    for c in items("charts"):
        add(c)
    for i, d in enumerate(dims):  # first one chart per dimension, rotating measures
        add({"measure": ranked[i % len(ranked)], "dimensions": [d], "type": "line" if d in time else ("bar", "column", "donut")[i % 3]})
    for d in dims:
        for m in ranked:
            add({"measure": m, "dimensions": [d], "type": "line" if d in time else "bar"})
    filters = [x for x in (raw.get("filters") or []) if isinstance(x, str) and x in dims]
    filters = list(dict.fromkeys([*time, *filters, *[d for c in charts for d in c["dimensions"]], *dims]))[:8]
    return kpis, charts, filters

def blueprint(model, rows, sac_model_id=None):
    measures, dims, time = fields(model)
    if not measures or not dims:
        raise ValueError("The view needs at least one visible measure and one dimension.")
    meta = {"view": model.model_id, "name": model.display_name,
            "measures": [[n, f.label, f.aggregation] for n, f in measures.items()],
            "dimensions": [[n, f.label, "time" if n in time else ""] for n, f in dims.items()]}
    # Hard privacy invariant: NEVER include actual SAP business rows in any external LLM prompt,
    # even if LLM_SEND_SAMPLE_ROWS=true is set in the environment.
    sample = []
    key = hashlib.sha256(json.dumps([SYSTEM, meta, os.getenv("BLUEPRINT_GEMINI_MODEL")], sort_keys=True).encode()).hexdigest()
    path = CACHE / f"{key}.json"
    errors, cached = [], path.exists()
    if cached:
        saved = json.loads(path.read_text())
        raw, llm = saved["raw"], saved["model"]
    else:
        raw, llm, errors = call_llm(json.dumps({**meta, "data_rows_included": 0}, default=str))
        raw = raw if isinstance(raw, dict) else {}
    kpis, charts, filters = select(raw, measures, dims, time)
    if llm and raw and not cached:
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps({"raw": raw, "model": llm}))

    widgets = [{"id": f"k{i + 1}", "kind": "numeric_point", **k,
                "grid": {"col": i * 24 // len(kpis), "row": 1, "w": (i + 1) * 24 // len(kpis) - i * 24 // len(kpis), "h": 3}} for i, k in enumerate(kpis)]
    slots = [(0, 4, 16), (16, 4, 8), (0, 11, 8), (8, 11, 8), (16, 11, 8)]
    widgets += [{"id": f"c{i + 1}", "kind": "chart", **c, "grid": {"col": x, "row": y, "w": w, "h": 7}}
                for i, (c, (x, y, w)) in enumerate(zip(charts, slots))]
    warnings = errors + ([] if len(kpis) >= kpi_target(len(measures)) else [f"Only {len(kpis)} distinct KPIs found."]) + ([] if len(charts) == 5 else [f"Only {len(charts)} valid charts possible."])
    return {
        "source": ("cache" if cached else "llm") if raw else "rule_based_fallback",
        "llmModel": llm if raw else None, "warnings": warnings, "sampleRowsSent": 0 if cached else len(sample),
        "page": {"id": "p1", "title": str(raw.get("title") or model.display_name), "cdsView": model.model_id,
                 "sacModel": sac_model_id, "gridColumns": 24,
                 "filters": [{"dimension": d, "label": dims[d].label, "type": "story_filter", "multiSelect": True,
                              "grid": {"row": 0}} for d in filters],
                 "linkedAnalysis": [{"source": w["id"], "on": w["dimensions"], "scope": "page"}
                                    for w in widgets if w["kind"] == "chart"]},
        "widgets": widgets,
    }
