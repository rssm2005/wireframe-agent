/**
 * Frontend Comparative Analytics Helper (mirrors backend comparative_analytics.py).
 * Pure, safe, business-direction-aware variance formatting.
 * Never fabricates missing baselines or confuses % change with pp change.
 */

export const CMP_COLORS = {
  favorable: '#16865B',
  unfavorable: '#D14352',
  neutral: '#64748B',
};

const LOWER_IS_BETTER = [
  'cost', 'expense', 'return', 'refund', 'cancel', 'discount',
  'delay', 'overdue', 'cycle', 'lead time', 'leadtime', 'backlog', 'defect', 'loss',
];
const HIGHER_IS_BETTER = [
  'revenue', 'netamount', 'grossamount', 'sales', 'profit', 'margin',
  'quantity', 'billed', 'retention', 'attainment', 'conversion', 'value', 'order',
];

export function inferMetricDirection(metricName = '') {
  const txt = String(metricName).toLowerCase();
  if (LOWER_IS_BETTER.some((k) => txt.includes(k))) return 'lower_is_better';
  if (HIGHER_IS_BETTER.some((k) => txt.includes(k))) return 'higher_is_better';
  return 'neutral';
}

export function evaluateComparison(
  metricName,
  actual,
  baseline,
  _options = {},
) {
  if (actual === null || actual === undefined || baseline === null || baseline === undefined || !Number.isFinite(actual) || !Number.isFinite(baseline)) {
    return {
      status: 'unavailable',
      color: null,
      label: '',
      hasComparison: false,
      delta: null,
      relativePercentageVariance: null,
      percentagePointVariance: null,
      varianceUnit: '%',
      calculationStatus: 'unavailable',
      numericalDirection: 'unavailable',
      directionalIndicator: 'none',
      comparisonStatus: 'unavailable',
    };
  }
  if (baseline === 0) {
    return {
      status: 'unavailable',
      color: null,
      label: '',
      hasComparison: false,
      delta: null,
      relativePercentageVariance: null,
      percentagePointVariance: null,
      varianceUnit: '%',
      calculationStatus: 'zero_baseline',
      numericalDirection: 'unavailable',
      directionalIndicator: 'none',
      comparisonStatus: 'zero_baseline',
    };
  }

  const absVar = Number((actual - baseline).toFixed(4));
  const relPctVar = Number((((actual - baseline) / Math.abs(baseline)) * 100).toFixed(1));
  const delta = relPctVar;
  const sign = actual > baseline ? '+' : '';
  const label = `${sign}${delta.toFixed(1)}%`;

  // Universal purely numerical comparison rule:
  // CY > PY => GREEN, UP; CY < PY => RED, DOWN; CY = PY => NEUTRAL, RIGHT
  let numericalDirection = 'unchanged';
  let directionalIndicator = 'flat';
  let status = 'neutral';
  let color = CMP_COLORS.neutral;

  if (actual > baseline) {
    numericalDirection = 'increase';
    directionalIndicator = 'up';
    status = 'favorable';
    color = CMP_COLORS.favorable;
  } else if (actual < baseline) {
    numericalDirection = 'decrease';
    directionalIndicator = 'down';
    status = 'unfavorable';
    color = CMP_COLORS.unfavorable;
  }

  return {
    status,
    color,
    label,
    hasComparison: true,
    delta,
    relativePercentageVariance: relPctVar,
    percentagePointVariance: null,
    varianceUnit: '%',
    calculationStatus: 'valid',
    numericalDirection,
    directionalIndicator,
    absoluteVariance: absVar,
    percentageVariance: delta,
    performanceOutcome: status === 'favorable' ? 'favourable' : (status === 'unfavorable' ? 'unfavourable' : 'neutral'),
    semanticColor: color,
    comparisonStatus: 'available',
  };
}

/**
 * Single authoritative frontend pipeline for KPI CY/PY comparison and
 * 4-tier chronological historical sparkline resolution.
 * Shared across GeneratedDashboardsView and LLMBlueprintDashboard.
 */
export function resolveKpiComparisonAndHistory({
  rows = [],
  kpiName = '',
  evalFn,
  fmtFn = (v) => String(v),
  sem = null,
  classifiedModel = null,
}) {
  const safeRows = Array.isArray(rows) ? rows : [];
  const d = sem?.d || {};
  const ymField = d.yearMonthDim?.technical_name || null;
  const yrField = d.yearDim?.technical_name || (safeRows[0]?.CalendarYear !== undefined ? 'CalendarYear' : null);
  const dateField = d.dateDim?.technical_name || ymField;
  const fallbackTimeField = (classifiedModel?.time_dimensions || []).find((td) => !td.is_hidden)?.technical_name || null;

  // 1. Year-Month -> 2. Date -> 3. Year -> 4. Other chronological time dimension
  const histTimeField = [ymField, dateField, yrField, fallbackTimeField]
    .find((tf) => tf && safeRows.length && safeRows.some((r) => r?.[tf] !== undefined && r?.[tf] !== null && String(r[tf]).trim() !== ''));

  let hist = [];
  if (histTimeField && safeRows.length) {
    const grp = new Map();
    for (const r of safeRows) {
      const k = r?.[histTimeField];
      if (k === undefined || k === null || String(k).trim() === '') continue;
      const key = String(k).trim();
      if (!grp.has(key)) grp.set(key, []);
      grp.get(key).push(r);
    }
    hist = Array.from(grp.keys())
      .sort((a, b) => String(a).localeCompare(String(b), undefined, { numeric: true }))
      .map((mk) => evalFn(grp.get(mk)))
      .filter((n) => n !== null && n !== undefined && Number.isFinite(n));
  }

  const extractYear = (r) => {
    if (yrField && r?.[yrField]) {
      const m = String(r[yrField]).match(/\d{4}/);
      if (m) return m[0];
    }
    if (dateField && r?.[dateField]) {
      const m = String(r[dateField]).match(/\d{4}/);
      if (m) return m[0];
    }
    return null;
  };

  let displayVal = evalFn(safeRows);
  let cmpLabel = '';
  let statusObj = null;

  const yrBuckets = new Map();
  for (const r of safeRows) {
    const y = extractYear(r);
    if (!y) continue;
    if (!yrBuckets.has(y)) yrBuckets.set(y, []);
    yrBuckets.get(y).push(r);
  }
  const yrKeys = Array.from(yrBuckets.keys()).sort((a, b) => Number(a) - Number(b));

  const toStatusObj = (cmpRes) => (cmpRes.hasComparison ? {
    performanceStatus: cmpRes.status === 'favorable' ? 'favourable' : cmpRes.status === 'unfavorable' ? 'unfavourable' : 'neutral',
    trendDirection: cmpRes.directionalIndicator === 'up' ? 'increasing' : cmpRes.directionalIndicator === 'down' ? 'decreasing' : 'flat',
    color: cmpRes.color,
    formattedVariance: cmpRes.label,
  } : null);

  if (yrKeys.length >= 2) {
    const cyYear = yrKeys[yrKeys.length - 1];
    const pyYear = yrKeys[yrKeys.length - 2];
    const cyVal = evalFn(yrBuckets.get(cyYear));
    const pyVal = evalFn(yrBuckets.get(pyYear));
    if (cyVal !== null && cyVal !== undefined) {
      displayVal = cyVal;
    }
    if (cyVal !== null && cyVal !== undefined && pyVal !== null && pyVal !== undefined) {
      cmpLabel = `PY ${fmtFn(pyVal)}`;
      statusObj = toStatusObj(evaluateComparison(kpiName, cyVal, pyVal));
    }
  } else if (hist.length >= 2) {
    const prevPeriod = hist[hist.length - 2];
    const lastPeriod = hist[hist.length - 1];
    cmpLabel = `Prior ${fmtFn(prevPeriod)}`;
    statusObj = toStatusObj(evaluateComparison(kpiName, lastPeriod, prevPeriod));
  }

  return { displayVal, cmpLabel, statusObj, hist };
}
