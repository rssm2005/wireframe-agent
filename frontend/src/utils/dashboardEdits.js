/** Changes made in Edit Mode, kept apart from the generated dashboard so they can be undone or discarded. */

export const NO_EDITS = {
  localChartOverrides: {}, // widget id -> changed chart settings
  localKpiOverrides: {}, // widget id -> changed KPI
  localFilterOverridesByDash: {}, // dashboard id -> filter id -> changed filter settings
  chartOrderByDash: {},
  chartSizesByDash: {},
  removedChartIdsByDash: {},
  addedChartsByDash: {},
  kpiOrderByDash: {},
  removedKpiIdsByDash: {},
  addedKpisByDash: {},
  addedFiltersByDash: {},
  dashboardSettings: {}, // dashboard id -> { name, subtitle }
};

const unique = (list) => [...new Set(list)];
/** Added items that saving has not already made part of the dashboard. */
const notYetIn = (list = [], added = [], key = 'widget_id') => added.filter((a) => !list.some((x) => x[key] === a[key]));
const inOrder = (widgets, order) => (!order?.length ? widgets : [
  ...order.map((id) => widgets.find((w) => w.widget_id === id)).filter(Boolean),
  ...widgets.filter((w) => !order.includes(w.widget_id)),
]);
/** Charts in the order chosen in Edit Mode; the first positions make up the top row. */
const chartsInOrder = (widgets, order) => {
  if (!order?.length) return widgets;
  const lead = Math.min(2, widgets.filter((w) => w.chart?.story_layer === 'primary').length);
  return inOrder(widgets, order).map((w, i) => ({ ...w, chart: { ...w.chart, story_layer: i < lead ? 'primary' : 'supporting' } }));
};

/** The dashboard with all changes applied. Applying the same changes twice gives the same result. */
export function applyEdits(dash, edits) {
  if (!dash) return dash;
  const e = { ...NO_EDITS, ...edits };
  const id = dash.dashboard_id;
  const without = (list = [], removed = []) => list.filter((w) => !removed.includes(w.widget_id));

  const charts = chartsInOrder(
    without([...(dash.chart_widgets || []), ...notYetIn(dash.chart_widgets, e.addedChartsByDash[id])], e.removedChartIdsByDash[id]),
    e.chartOrderByDash[id],
  ).map((cw) => {
    const change = e.localChartOverrides[cw.widget_id];
    return {
      ...cw,
      ...(e.chartSizesByDash[id]?.[cw.widget_id] || {}),
      ...(change?.source_model_id ? { source_model_id: change.source_model_id } : {}),
      chart: change ? { ...cw.chart, ...change, ...(change.title === undefined ? {} : { title_set: true }) } : cw.chart,
    };
  });
  const kpis = inOrder(
    without([...(dash.kpi_widgets || []), ...notYetIn(dash.kpi_widgets, e.addedKpisByDash[id])], e.removedKpiIdsByDash[id]),
    e.kpiOrderByDash[id],
  ).map((kw) => {
    const change = e.localKpiOverrides[kw.widget_id];
    return change ? { ...kw, kpi: change.kpi || kw.kpi, source_model_id: change.source_model_id || kw.source_model_id, edited: change } : kw;
  });
  const filterChanges = e.localFilterOverridesByDash[id] || {};
  const filters = [...(dash.accepted_filters || []), ...notYetIn(dash.accepted_filters, e.addedFiltersByDash[id], 'filter_id')]
    .map((f) => ({ ...f, ...(filterChanges[f.filter_id] || {}) }))
    .filter((f) => !f.removed);
  const first = dash.source_models || [];
  const used = unique([...kpis, ...charts].map((w) => w.source_model_id).filter(Boolean));
  const settings = e.dashboardSettings[id] || {};
  return {
    ...dash,
    ...(settings.name ? { name: settings.name } : {}),
    ...(settings.subtitle !== undefined ? { subtitle: settings.subtitle } : {}),
    kpi_widgets: kpis,
    chart_widgets: charts,
    accepted_filters: filters,
    source_models: used.length ? [...first.filter((m) => used.includes(m)), ...used.filter((m) => !first.includes(m))] : first,
  };
}

/** `edits` with one entry below a dashboard replaced: put(edits, 'chartOrderByDash', dashId, ids). */
export const put = (edits, key, id, value) => ({ ...edits, [key]: { ...edits[key], [id]: value } });

/** The ids with `id` moved to a 1-based position. */
export function moveTo(ids, id, position) {
  const rest = ids.filter((x) => x !== id);
  const at = Math.max(0, Math.min(rest.length, Number(position) - 1));
  return [...rest.slice(0, at), id, ...rest.slice(at)];
}

// Undo history: { past, now, next }.
export const startHistory = (edits) => ({ past: [], now: { ...NO_EDITS, ...edits }, next: [] });
export const change = (h, edits) => ({ past: [...h.past.slice(-49), h.now], now: edits, next: [] });
export const undo = (h) => (h.past.length ? { past: h.past.slice(0, -1), now: h.past.at(-1), next: [h.now, ...h.next] } : h);
export const redo = (h) => (h.next.length ? { past: [...h.past, h.now], now: h.next[0], next: h.next.slice(1) } : h);
