/** Puts the accepted recommendations of one or several models on a dashboard. */
import { visibleDimensions, resolvePeriodFields, timeGrain, yearMonthOf } from './dashboardViewModel.js';
import { resolveModelDisplayName } from './sacDashboardMapper.js';

export const MAX_KPIS = 6;
export const MAX_CHARTS = 4;
export const MAX_FILTERS = 6;

/** Model name for a card: "SP: Sales Analysis Flat (reconciliation only)" becomes "Sales Analysis Flat". */
export function modelLabel(analysis, id) {
  const full = resolveModelDisplayName(analysis, id);
  return full.replace(/^[A-Z]{2,4}:\s*/, '').replace(/\s*\([^)]*\)\s*$/, '').trim() || full;
}

const plain = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
// Lead charts come first, then the score the AI gave.
const score = (item) => Number(item.total_score ?? item.score ?? (item.suitability_score ?? 0) + (item.story_layer === 'primary' ? 100 : 0)) || 0;

/** Takes the best item of each model in turn, so every model is represented; the same name is used once. */
export function pickInTurns(lists, max, nameOf) {
  const queues = lists.map((list) => list.map((item, i) => ({ item, i })).sort((a, b) => score(b.item) - score(a.item) || a.i - b.i).map((x) => x.item));
  const picked = [];
  const names = new Set();
  const spare = [];
  while (picked.length < max && queues.some((q) => q.length)) {
    for (const q of queues) {
      let item = q.shift();
      while (item && names.has(plain(nameOf(item)))) {
        spare.push(item);
        item = q.shift();
      }
      if (item && picked.length < max) {
        names.add(plain(nameOf(item)));
        picked.push(item);
      }
    }
  }
  return [...picked, ...spare].slice(0, max);
}

const rowsOf = (an) => an?.synthetic_rows || [];
export const isPeriodFilter = (f, an) => {
  const field = f.derivedFromDateField || f.technicalFieldName;
  const sample = rowsOf(an).find((r) => r?.[field])?.[field];
  return Boolean(timeGrain(field, sample) || yearMonthOf(sample));
};

/**
 * The field of another model a filter also works on: the field with the same name or label when both
 * hold common values, or the period field for a period filter. null when there is none.
 */
export function matchingField(filter, from, to) {
  const field = filter.derivedFromDateField || filter.technicalFieldName;
  const rows = rowsOf(to);
  if (isPeriodFilter(filter, from)) {
    const own = field in (rows[0] || {}) ? field : null;
    const period = resolvePeriodFields(to?.classified_model, rows);
    return own || period.monthField || period.yearField || null;
  }
  const label = (an, name) => plain((an?.classified_model?.fields || []).find((f) => f.technical_name === name)?.label);
  const own = label(from, field);
  const values = new Set(rowsOf(from).map((r) => String(r?.[field] ?? '')).filter(Boolean));
  const match = visibleDimensions(to?.classified_model).find((d) => plain(d.technical_name) === plain(field) || (own && plain(d.label) === own));
  return match && rows.some((r) => values.has(String(r?.[match.technical_name] ?? ''))) ? match.technical_name : null;
}

/** Filters of all models in one bar: fields the models share become one filter that works on all of them. */
export function combineFilters(models, max = MAX_FILTERS) {
  const out = [];
  const taken = new Set(); // "model|field" already covered by a filter
  const queues = models.map((m) => [...m.filters].sort((a, b) => Number(isPeriodFilter(b, m.analysis)) - Number(isPeriodFilter(a, m.analysis))));
  const keyOf = (id, f) => `${id}|${f.derivedFromDateField || f.technicalFieldName}|${f.derivedGranularity || ''}`;
  let periodLinked = false;
  while (out.length < max && queues.some((q) => q.length)) {
    queues.forEach((q, i) => {
      const { id, analysis } = models[i];
      const f = q.shift();
      if (!f || out.length >= max || taken.has(keyOf(id, f))) return;
      const period = isPeriodFilter(f, analysis);
      if (period && periodLinked && periodLinked !== id) return; // the period of the first model already covers this one
      const linked = {};
      models.filter((m) => m.id !== id).forEach((m) => {
        const field = matchingField(f, analysis, m.analysis);
        if (!field) return;
        linked[m.id] = field;
        taken.add(`${m.id}|${field}|${f.derivedGranularity || ''}`);
      });
      if (period) periodLinked = id;
      taken.add(keyOf(id, f));
      const same = out.some((o) => plain(o.displayLabel) === plain(f.displayLabel));
      out.push({
        ...f,
        source_model_id: id,
        linked_fields: linked,
        ...(same ? { displayLabel: `${f.displayLabel} (${modelLabel(analysis, id)})` } : {}),
      });
    });
  }
  return out;
}

const widgetsOf = ({ id, kpis, charts }) => ({
  kpis: kpis.map((s) => ({ widget_id: `${id}__${s.kpi.kpi_id}`, kind: 'kpi', source_model_id: id, size: 'kpi', kpi: s.kpi, label: s.kpi.kpi_name, total_score: score(s) })),
  charts: charts.map((c) => ({ widget_id: `${id}__${c.chart_id}`, kind: 'chart', source_model_id: id, chart: c, label: c.title, total_score: score(c) })),
});
const clean = ({ total_score, ...w }) => w; // eslint-disable-line no-unused-vars

/** Everything that can go on the combined dashboard, and what is picked when the user does not choose. */
export function combinedChoices(models) {
  const all = models.map(widgetsOf);
  const kpis = all.flatMap((m) => m.kpis);
  const charts = all.flatMap((m) => m.charts);
  const ids = (list) => list.map((w) => w.widget_id);
  return {
    kpis,
    charts,
    suggested: {
      kpis: ids(pickInTurns(all.map((m) => m.kpis), MAX_KPIS, (w) => w.label)),
      charts: ids(pickInTurns(all.map((m) => m.charts), MAX_CHARTS, (w) => w.label)),
    },
  };
}

export const dashboardName = (topic) => (/dashboard|overview|cockpit/i.test(topic) ? topic : `${topic} Dashboard`);

/** "Sales Performance and Credit Management Dashboard", or a general name when that gets too long. */
export function combinedName(models) {
  const topics = [...new Set(models.map((m) => String(m.analysis.dashboard_profile?.title || '').replace(/\s*(dashboard|overview|cockpit)$/i, '').trim()).filter(Boolean))];
  const joined = `${topics.join(' and ')} Dashboard`;
  return topics.length > 0 && joined.length <= 60 ? joined : 'Business Performance Dashboard';
}

/** One dashboard for one model. */
export function modelDashboard(model) {
  const { kpis, charts } = widgetsOf(model);
  return {
    dashboard_id: `dash_${model.id.toLowerCase()}`,
    name: dashboardName(model.analysis.dashboard_profile?.title || 'Business Performance'),
    layout_mode: 'per_model',
    widgets: [...kpis, ...charts.map((w, i) => ({ ...w, size: w.chart.col_span === 6 || i < 2 ? 'half' : 'third' }))].map(clean),
    accepted_filters: model.filters,
  };
}

/** One dashboard with KPIs, charts and filters from several models. `picked` holds the chosen widget ids. */
export function combinedDashboard(models, picked = null, name = '') {
  const { kpis, charts, suggested } = combinedChoices(models);
  const keep = (list, ids) => ids.map((id) => list.find((w) => w.widget_id === id)).filter(Boolean);
  const order = new Map(models.map((m, i) => [m.id, i]));
  const chosenKpis = keep(kpis, picked?.kpis || suggested.kpis).sort((a, b) => order.get(a.source_model_id) - order.get(b.source_model_id));
  const chosenCharts = keep(charts, picked?.charts || suggested.charts)
    .map((w, i) => ({ ...w, size: 'half', chart: { ...w.chart, story_layer: i < 2 ? 'primary' : 'supporting' } }));
  return {
    dashboard_id: 'dash_combined',
    name: String(name || '').trim() || combinedName(models),
    layout_mode: 'combined',
    widgets: [...chosenKpis, ...chosenCharts].map(clean),
    accepted_filters: combineFilters(models),
  };
}
