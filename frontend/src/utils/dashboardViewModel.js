/**
 * Dashboard view model: turns sample rows into the current year vs prior year
 * figures that both the on-screen dashboard and the PowerPoint export draw.
 * Pure functions (no React, no DOM) so Node tests cover the same calculations.
 */
import { evaluateComparison } from './comparativeAnalytics.js';
import { formatSapPeriodLabel } from './semanticLabels.js';

export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const text = (v) => (v === null || v === undefined ? '' : String(v).trim());

/** Period grain of a time field: 'month' | 'quarter' | 'year' | null (not a time field). */
export function timeGrain(fieldName, sampleValue) {
  const name = String(fieldName || '').toLowerCase();
  const v = text(sampleValue);
  if (/quarter/.test(name)) return 'quarter';
  if (/month|period/.test(name)) return 'month';
  if (/year/.test(name)) return 'year';
  if (/week/.test(name)) return 'week';
  if (/date|day$|(?:created|posted)on$/.test(name) && (/^\d{8}$/.test(v) || /^\d{4}-\d{2}-\d{2}/.test(v))) return 'month';
  return null;
}

/** 'YYYYMM' of a date, year-month or fiscal period (20250315, 2025-03, 2025003, 03.2025), else null. */
export function yearMonthOf(raw) {
  const s = text(raw);
  const m = /^((?:19|20)\d{2})[-/.]?0?(0[1-9]|1[0-2])(?:[-/.]?\d{2}(?:\D.*)?)?$/.exec(s);
  if (m) return `${m[1]}${m[2]}`;
  const r = /^0?(0[1-9]|1[0-2])[-/.]((?:19|20)\d{2})$/.exec(s);
  return r ? `${r[2]}${r[1]}` : null;
}

/** Month number (1-12) of an SAP date, year-month or month value. */
export function monthOf(raw) {
  const s = text(raw);
  const ym = yearMonthOf(s);
  if (ym) return Number(ym.slice(4));
  const m = /^\d{4}-?(\d{2})/.exec(s) || /^0{0,2}(\d{1,2})$/.exec(s);
  const n = m ? Number(m[1]) : NaN;
  return n >= 1 && n <= 12 ? n : null;
}

function quarterOf(raw) {
  const m = /q?([1-4])$/i.exec(text(raw));
  return m ? Number(m[1]) : null;
}

/** Visible dimensions with time fields first. The model lists time fields under both headings. */
export function visibleDimensions(classifiedModel) {
  const byName = new Map();
  [...(classifiedModel?.time_dimensions || []), ...(classifiedModel?.dimensions || [])]
    .filter((d) => !d.is_hidden && !byName.has(d.technical_name))
    .forEach((d) => byName.set(d.technical_name, d));
  return Array.from(byName.values());
}

/** Which fields tell the year and the month of a row. */
export function resolvePeriodFields(classifiedModel, rows = []) {
  const sample = rows[0] || {};
  const present = (classifiedModel?.fields || [])
    .filter((f) => f.role !== 'measure' && text(sample[f.technical_name]))
    .map((f) => ({ name: f.technical_name, time: f.role === 'time', value: text(sample[f.technical_name]) }))
    .filter((f) => f.time || timeGrain(f.name, f.value));
  const isDated = (f) => /^\d{4}-?\d{2}/.test(f.value);
  const yearOnly = present.find((f) => /year/i.test(f.name) && /^\d{4}$/.test(f.value));
  const dated = present.find((f) => isDated(f) && /month/i.test(f.name))
    || present.find((f) => isDated(f) && /billing|document|order|posting/i.test(f.name))
    || present.find(isDated);
  const monthOnly = present.find((f) => /month|period/i.test(f.name) && monthOf(f.value) && !isDated(f));
  return {
    yearField: (yearOnly || dated)?.name || null,
    monthField: (dated || monthOnly)?.name || null,
  };
}

export const yearOf = (row, periodFields) => {
  const m = /^(\d{4})/.exec(text(row?.[periodFields?.yearField]));
  return m ? Number(m[1]) : null;
};

/**
 * Split rows into current year and prior year over the same months.
 * `years` holds the years picked in the filter bar (empty = latest year).
 */
export function splitCurrentPrior(rows = [], periodFields = {}, years = []) {
  const picked = years.map(Number).filter(Number.isFinite);
  const present = Array.from(new Set(rows.map((r) => yearOf(r, periodFields)).filter(Boolean))).sort((a, b) => a - b);
  let current;
  let prior;
  let cyYear = null;

  if (!picked.length && rows.some((r) => r.__period === 'CY')) {
    // Generated rows already say which year they belong to.
    current = rows.filter((r) => r.__period === 'CY');
    prior = rows.filter((r) => r.__period === 'PY');
    const cyYears = new Set(current.map((r) => yearOf(r, periodFields)).filter(Boolean));
    cyYear = cyYears.size === 1 ? [...cyYears][0] : null;
  } else if (present.length) {
    const candidates = picked.length ? present.filter((y) => picked.includes(y)) : present;
    cyYear = candidates.length ? candidates[candidates.length - 1] : null;
    current = rows.filter((r) => yearOf(r, periodFields) === cyYear);
    prior = rows.filter((r) => yearOf(r, periodFields) === cyYear - 1);
  } else {
    return { current: rows, prior: [], cyLabel: 'Current', pyLabel: 'Prior', cyYear: null };
  }

  const { monthField } = periodFields;
  const months = new Set(current.map((r) => monthOf(r?.[monthField])).filter(Boolean));
  if (months.size) prior = prior.filter((r) => months.has(monthOf(r?.[monthField])));

  return {
    current,
    prior,
    cyYear,
    cyLabel: cyYear ? `CY ${cyYear}` : 'CY',
    pyLabel: cyYear ? `PY ${cyYear - 1}` : 'PY',
  };
}

/** The same period one year later: 202512 -> 202612, 20250131 -> 20260131. */
const nextYear = (digits) => `${Number(digits.slice(0, 4)) + 1}${digits.slice(4)}`;

/**
 * True when a period value is picked, or when it is the prior year's twin of a picked one.
 * Without the twin, picking "Dec 2026" would remove Dec 2025 and with it the growth.
 */
export function inPeriod(raw, isPickedPeriod) {
  const digits = text(raw).replace(/\D/g, '').slice(0, 8);
  return digits.length >= 6 && (isPickedPeriod(digits) || isPickedPeriod(nextYear(digits)));
}

/** Growth of `current` over `prior` with the label, sign and colour used everywhere. */
export function growth(name, current, prior, options = {}) {
  const curNum = current === null || current === undefined || current === '' ? null : Number(current);
  const priNum = prior === null || prior === undefined || prior === '' ? null : Number(prior);
  const res = evaluateComparison(name, curNum, priNum, options);
  return res.hasComparison
    ? { pct: res.delta, label: res.label, status: res.status, color: res.color, unit: res.varianceUnit }
    : { pct: null, label: '', status: 'unavailable', color: null, unit: options.isPercentMetric ? 'pp' : '%' };
}

export function buildKpiView({ name, split, evalFn, isPercentMetric = false }) {
  const value = evalFn(split.current);
  const prior = split.prior.length ? evalFn(split.prior) : null;
  return { value, prior, growth: growth(name, value, prior, { isPercentMetric }) };
}

const round = (v) => (v === null || v === undefined || !Number.isFinite(v) ? null : Number(v.toFixed(2)));

function bucketRows(rows, keyFn) {
  const map = new Map();
  rows.forEach((r) => {
    const key = keyFn(r);
    if (key === null) return;
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(r);
  });
  return map;
}

/**
 * Category labels with current and prior year values for one measure.
 * Time fields line up by month or quarter, so both years share one axis.
 * Other fields are ranked by current year value and cut to `limit`.
 */
export function buildChartView({ split, dimension, aggregate, limit = 8, rank = 'all', rankCount = 5, name = '', growthOptions = {} }) {
  const all = [...split.current, ...split.prior];
  const grain = dimension ? timeGrain(dimension, all.find((r) => text(r?.[dimension]))?.[dimension]) : null;

  const keyFn = (r) => {
    if (!dimension) return 'Total';
    const raw = r?.[dimension];
    if (grain === 'month') return monthOf(raw);
    if (grain === 'quarter') return quarterOf(raw);
    return text(raw) || 'N/A';
  };
  // A year axis puts both years side by side, so there is nothing to pair up.
  const pairYears = grain !== 'year' && grain !== 'week';
  const cur = bucketRows(pairYears ? split.current : all, keyFn);
  const pri = pairYears ? bucketRows(split.prior, keyFn) : new Map();
  const cell = (map, key) => (map.has(key) ? round(aggregate(map.get(key))) : null);

  let keys = Array.from(new Set([...cur.keys(), ...pri.keys()]));
  // A category without any result, such as a ratio over nothing, would only be an empty row.
  if (!grain) keys = keys.filter((k) => cell(cur, k) !== null || cell(pri, k) !== null);
  const total = keys.length;
  if (grain === 'month') {
    keys.sort((a, b) => a - b);
    // Gaps inside the year stay visible; months after the last one with data are left out.
    if (keys.length >= 6) keys = MONTHS.map((_, i) => i + 1).filter((m) => m <= keys[keys.length - 1]);
  } else if (grain) {
    keys.sort((a, b) => String(a).localeCompare(String(b), undefined, { numeric: true }));
  } else {
    const dir = rank === 'bottom5' ? 1 : -1;
    keys.sort((a, b) => dir * ((cell(cur, a) ?? 0) - (cell(cur, b) ?? 0)));
    keys = keys.slice(0, rank === 'all' ? limit : rankCount);
  }

  const labelOf = (key) => {
    if (grain === 'month') return MONTHS[key - 1];
    if (grain === 'quarter') return `Q${key}`;
    return formatSapPeriodLabel(key, dimension);
  };
  const current = keys.map((k) => cell(cur, k));
  const prior = keys.map((k) => cell(pri, k));
  const rawValues = keys.map((k) => (
    Array.from(new Set([...(cur.get(k) || []), ...(pri.get(k) || [])].map((r) => text(r?.[dimension])))).filter(Boolean)
  ));

  return {
    grain,
    labels: keys.map(labelOf),
    current,
    prior,
    hasPrior: prior.some((v) => v !== null),
    growth: keys.map((_, i) => growth(name, current[i], prior[i], growthOptions)),
    rawValues,
    bucketsCurrent: keys.map((k) => cur.get(k) || []),
    shown: keys.length,
    total: grain ? keys.length : total,
  };
}

/**
 * How far each month is above or below the same month of the prior year, for the arrow in a KPI card.
 * Plain monthly values would give every KPI the same seasonal shape.
 */
export function monthlyGrowth(split, evalFn, asDifference = false) {
  const field = split.fields?.monthField;
  if (!field) return [];
  const [cur, pri] = [split.current, split.prior].map((rows) => bucketRows(rows, (r) => monthOf(r?.[field])));
  return [...cur.keys()].filter((m) => pri.has(m)).sort((a, b) => a - b).map((m) => {
    const [now, before] = [evalFn(cur.get(m)), evalFn(pri.get(m))];
    if (now === null || before === null) return null;
    return asDifference ? now - before : before ? (now - before) / Math.abs(before) : null;
  });
}

/** Labels of the months that have current year data, e.g. "Jan - Nov". */
export function monthRangeLabel(split, periodFields) {
  const months = Array.from(new Set(split.current.map((r) => monthOf(r?.[periodFields?.monthField])).filter(Boolean)));
  if (!months.length) return 'All';
  const lo = MONTHS[Math.min(...months) - 1];
  const hi = MONTHS[Math.max(...months) - 1];
  return lo === hi ? lo : `${lo} - ${hi}`;
}

const inBucket = (rows, field, raws) => {
  const wanted = new Set(raws);
  return rows.filter((r) => wanted.has(text(r?.[field])));
};

/** One measure by two dimensions, for the heat map and for stacks. cells[row][col] = { value, prior }. */
export function buildMatrixView({ split, rowDim, colDim, aggregate, maxRows = 6, maxCols = 6 }) {
  const rowView = buildChartView({ split, dimension: rowDim, aggregate, limit: maxRows });
  const colView = buildChartView({ split, dimension: colDim, aggregate, limit: maxCols });
  const value = (rows) => (rows.length ? round(aggregate(rows)) : null);
  const cells = rowView.rawValues.map((rowRaws) => {
    const [cur, pri] = [split.current, split.prior].map((rows) => inBucket(rows, rowDim, rowRaws));
    return colView.rawValues.map((colRaws) => ({
      value: value(inBucket(cur, colDim, colRaws)), prior: value(inBucket(pri, colDim, colRaws)),
    }));
  });
  return { rows: rowView.labels, cols: colView.labels, colRaws: colView.rawValues, colTotals: colView.current, cells, rowView, colView };
}

/** Columns split by a second dimension: its largest members and "Other", so every column adds up to its total. */
export function buildStackView({ split, dimension, stackBy, aggregate, limit = 6, parts = 4 }) {
  const m = buildMatrixView({ split, rowDim: stackBy, colDim: dimension, aggregate, maxRows: parts, maxCols: limit });
  const series = m.rows.map((name, i) => ({ name, values: m.cells[i].map((c) => c.value) }));
  if (m.rowView.total > m.rowView.shown) {
    series.push({
      name: 'Other',
      values: m.colTotals.map((t, c) => (t === null ? null : round(t - series.reduce((a, s) => a + (s.values[c] ?? 0), 0)))),
    });
  }
  return { ...m.colView, series };
}

/**
 * Bridge from the prior year total to the current one: which members added and which took away.
 * Without a prior year the members build up the total. Each step runs `from` -> `to`.
 */
export function buildBridgeView({ split, dimension, aggregate, limit = 5 }) {
  const all = buildChartView({ split, dimension, aggregate, limit: Infinity });
  const items = all.labels.map((label, i) => ({
    label, raw: all.rawValues[i], change: (all.current[i] ?? 0) - (all.hasPrior ? all.prior[i] ?? 0 : 0),
  })).sort((a, b) => Math.abs(b.change) - Math.abs(a.change));
  // "Other (1)" would say less than the name itself.
  const cut = items.length > limit + 1 ? limit : items.length;
  const rest = items.slice(cut);
  const shown = items.slice(0, cut).sort((a, b) => b.change - a.change);
  if (rest.length) shown.push({ label: `Other (${rest.length})`, raw: rest.flatMap((r) => r.raw), change: rest.reduce((a, r) => a + r.change, 0) });

  const sum = (list) => list.reduce((a, v) => a + (v ?? 0), 0);
  let level = all.hasPrior ? sum(all.prior) : 0;
  const steps = all.hasPrior ? [{ label: split.pyLabel, kind: 'prior', from: 0, to: round(level), raw: [] }] : [];
  shown.forEach(({ label, raw, change }) => {
    const status = round(change) > 0 ? 'favorable' : round(change) < 0 ? 'unfavorable' : 'neutral';
    steps.push({ label, kind: 'change', from: round(level), to: round(level + change), change: round(change), status, raw });
    level += change;
  });
  steps.push({ label: split.cyLabel, kind: 'current', from: 0, to: round(sum(all.current)), raw: [] });

  // Changes are small beside the totals, so the scale may start above zero; the card says so.
  const levels = steps.flatMap((s) => (s.kind === 'change' ? [s.from, s.to] : [s.to]));
  const [low, high] = [Math.min(...levels), Math.max(...levels)];
  let start = 0;
  if (all.hasPrior && low > 0 && high - low < low * 0.5) {
    const unit = 10 ** Math.floor(Math.log10(high - low || low));
    start = Math.max(0, Math.floor((low - (high - low) * 0.6) / unit) * unit);
  }
  return { steps, start, hasPrior: all.hasPrior, labels: steps.map((s) => s.label), rawValues: steps.map((s) => s.raw) };
}

/** The same categories in another order: 'value_asc', 'name_asc' or 'name_desc'. Time always stays in time order. */
export function sortChartView(view, sortBy) {
  if (!view || view.grain || !sortBy || sortBy === 'value_desc') return view;
  const order = view.labels.map((_, i) => i).sort((a, b) => (
    sortBy === 'value_asc' ? (view.current[a] ?? 0) - (view.current[b] ?? 0)
      : (sortBy === 'name_desc' ? -1 : 1) * String(view.labels[a]).localeCompare(String(view.labels[b]), undefined, { numeric: true })
  ));
  const arrange = (list) => order.map((i) => list[i]);
  const lists = ['labels', 'current', 'prior', 'growth', 'rawValues', 'bucketsCurrent'];
  return { ...view, ...Object.fromEntries(lists.map((k) => [k, arrange(view[k])])) };
}

/** Rows that match the filters of one single widget: [{ field, values }]. */
export function applyWidgetFilters(rows, filters = []) {
  const active = filters.filter((f) => f.field && f.values?.length);
  return active.length ? rows.filter((r) => active.every((f) => f.values.includes(text(r?.[f.field])))) : rows;
}
