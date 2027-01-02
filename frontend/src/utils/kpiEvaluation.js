/**
 * Model-agnostic KPI & Chart Mathematical Evaluation Engine.
 *
 * Pure ES module (no React / DOM dependencies) so both frontend components
 * and Node.js unit tests execute the exact same calculation contract.
 *
 * Priority for percentage / ratio / duration KPIs:
 * 1. Explicit validation guards (`invalid` -> unavailable, `unverified` -> unverified)
 * 2. Aggregated numerator / denominator formula (post-aggregation ratio)
 * 3. Weighted average when an explicit weight field is provided and valid
 * 4. Arithmetic AVG only when metadata/contract explicitly documents AVG semantics
 * 5. Otherwise report `unverified` (never silently SUM or AVG ambiguous ratios/DSO)
 */

function toFiniteNumber(raw) {
  if (raw === null || raw === undefined || raw === '' || typeof raw === 'boolean') return null;
  const n = Number(String(raw).replace(/,/g, '').trim());
  return Number.isFinite(n) ? n : null;
}

function sumValid(rows, field) {
  if (!field || !Array.isArray(rows)) return { sum: 0, count: 0 };
  let sum = 0;
  let count = 0;
  for (const r of rows) {
    const n = toFiniteNumber(r?.[field]);
    if (n !== null) {
      sum += n;
      count += 1;
    }
  }
  return { sum, count };
}

function countDistinctValid(rows, field) {
  if (!field || !Array.isArray(rows)) return 0;
  const set = new Set();
  for (const r of rows) {
    const v = r?.[field];
    if (v !== null && v !== undefined && String(v).trim() !== '') {
      set.add(String(v).trim());
    }
  }
  return set.size;
}

function splitCamel(str) {
  return String(str || '').replace(/([a-z0-9])([A-Z])/g, '$1 $2').toLowerCase();
}

/** Evaluates a formula such as "SUM(A) / SUM(B) * 100" over the records; null when it has no result. */
export function evaluateFormula(rows, formula) {
  const tokens = String(formula || '').match(/\d+(?:\.\d+)?|\w+|[-+*/()]/g) || [];
  let at = 0;
  const aggregated = (fn, field) => {
    if (fn === 'COUNT_DISTINCT') return countDistinctValid(rows, field);
    const vals = (rows || []).map((r) => toFiniteNumber(r?.[field])).filter((v) => v !== null);
    if (!vals.length) return NaN;
    if (fn === 'COUNT') return vals.length;
    if (fn === 'MIN') return Math.min(...vals);
    if (fn === 'MAX') return Math.max(...vals);
    const total = vals.reduce((a, b) => a + b, 0);
    return fn === 'AVG' ? total / vals.length : total;
  };
  const factor = () => {
    const t = tokens[at++];
    if (t === '-') return -factor();
    if (t === '(') {
      const v = sum();
      at += 1; // ")"
      return v;
    }
    if (/^\d/.test(t)) return Number(t);
    if (tokens[at] !== '(') return aggregated('SUM', t);
    if (/^abs$/i.test(t)) return Math.abs(factor());
    const field = tokens[at + 1];
    at += 3; // "(", field, ")"
    return aggregated(String(t).toUpperCase(), field);
  };
  const product = () => {
    let v = factor();
    while (tokens[at] === '*' || tokens[at] === '/') v = tokens[at++] === '*' ? v * factor() : v / factor();
    return v;
  };
  const sum = () => {
    let v = product();
    while (tokens[at] === '+' || tokens[at] === '-') v = tokens[at++] === '+' ? v + product() : v - product();
    return v;
  };
  const value = tokens.length ? sum() : NaN;
  return Number.isFinite(value) ? value : null;
}

export function isNonAdditiveMetric(fieldName, fieldMeta = null, kpiMeta = null) {
  if (fieldMeta?.additivity === 'non_additive') return true;
  const semType = String(fieldMeta?.semantic_type || '').toLowerCase();
  if (['ratio', 'duration', 'percent', 'average'].includes(semType)) return true;
  const fmtHint = String(kpiMeta?.format_hint || '').toLowerCase();
  if (['percent', 'ratio', 'duration'].includes(fmtHint)) return true;
  if (String(kpiMeta?.unit || fieldMeta?.unit || '').trim() === '%') return true;
  // An explicitly additive monetary/currency measure (e.g. GrossMarginInEUR) is NOT a ratio
  if (
    fieldMeta?.additivity === 'additive'
    && (semType === 'currency' || Boolean(fieldMeta?.currency_field || kpiMeta?.currency_field))
  ) {
    return false;
  }
  const text = `${splitCamel(fieldName)} ${splitCamel(fieldMeta?.label)} ${splitCamel(kpiMeta?.kpi_name)}`;
  return /\b(pct|percent|percentage|rate|ratio|margin\s*(pct|percent|percentage|ratio)|dso|dpo|dio|days|avg|average|utilisation|utilization|score|index|price)\b/.test(text);
}

export function isDurationOrDsoMetric(fieldName, fieldMeta = null, kpiMeta = null) {
  const semType = String(fieldMeta?.semantic_type || '').toLowerCase();
  const fmtHint = String(kpiMeta?.format_hint || '').toLowerCase();
  if (semType === 'duration' || fmtHint === 'duration') return true;
  const text = `${splitCamel(fieldName)} ${splitCamel(fieldMeta?.label)} ${splitCamel(kpiMeta?.kpi_name)}`;
  return /\b(dso|dpo|dio|days sales outstanding|days payable|days inventory|days to pay|avg days)\b/.test(text);
}

function hasFieldInRows(rows, field) {
  if (!field || !Array.isArray(rows) || rows.length === 0) return false;
  return rows.some((r) => r && Object.prototype.hasOwnProperty.call(r, field) && r[field] !== undefined);
}

/**
 * Evaluate a KPI with strict validation status and mathematical contract semantics.
 *
 * Returns:
 * {
 *   value: number | null,
 *   status: 'valid' | 'verified_ratio' | 'verified_weighted_avg' | 'verified_avg'
 *         | 'unverified' | 'invalid' | 'zero_denominator' | 'missing_data',
 *   aggregationUsed: string | null,
 *   reason: string,
 * }
 */
export function evaluateKpiWithStatus(rows, kpi, fieldMeta = null) {
  if (!kpi || !Array.isArray(rows) || rows.length === 0) {
    return { value: null, status: 'missing_data', aggregationUsed: null, reason: 'No records available' };
  }

  // 1. Respect authoritative formula_resolution status when present, plus explicit top-level status
  const fr = kpi.formula_resolution && typeof kpi.formula_resolution === 'object' ? kpi.formula_resolution : null;
  const frStatus = String(fr?.verification_status || '').toLowerCase();
  const vStatus = String(kpi.validation_status || '').toLowerCase();
  const cStatus = String(kpi.calculation_status || '').toLowerCase();
  if (frStatus === 'invalid' || vStatus === 'invalid' || cStatus === 'invalid') {
    return { value: null, status: 'invalid', aggregationUsed: null, reason: fr?.rejection_reason || 'Measure validation failed (invalid)' };
  }
  if (frStatus === 'unverified' || vStatus === 'unverified' || cStatus === 'unverified') {
    return {
      value: null,
      status: 'unverified',
      aggregationUsed: null,
      reason: fr?.rejection_reason || 'KPI calculation is unverified (requires verified formula or aggregation semantics)',
    };
  }

  const agg = String(kpi.aggregation || fieldMeta?.aggregation || 'SUM').toUpperCase();
  const field = kpi.source_measure;
  const formulaStr = String(fr?.formula || kpi.formula || '').trim();
  const fNoSpace = formulaStr.replace(/\s+/g, '');

  // The measure's own formula, decided by the backend from the CDS metadata.
  if (formulaStr && formulaStr === fieldMeta?.calculation?.formula) {
    const value = evaluateFormula(rows, formulaStr);
    return value === null
      ? { value, status: 'zero_denominator', aggregationUsed: 'FORMULA', reason: 'The formula has no result for these records' }
      : { value, status: 'verified_ratio', aggregationUsed: 'FORMULA', reason: 'Calculated with the formula of the measure' };
  }

  // 2. Aggregated numerator / denominator formula (HIGHEST mathematical priority for ratios)
  const explicitNum = fr?.numerator_field || kpi.numerator_field || fieldMeta?.numerator_field || null;
  const explicitDen = fr?.denominator_field || kpi.denominator_field || fieldMeta?.denominator_field || null;
  if (explicitNum && explicitDen) {
    if (!hasFieldInRows(rows, explicitNum) || !hasFieldInRows(rows, explicitDen)) {
      return {
        value: null,
        status: 'missing_data',
        aggregationUsed: 'RATIO',
        reason: `Missing numerator (${explicitNum}) or denominator (${explicitDen}) in records`,
      };
    }
    const { sum: numSum, count: numCount } = sumValid(rows, explicitNum);
    const usesCountDistinctDen = /COUNT_DISTINCT/i.test(formulaStr);
    const denVal = usesCountDistinctDen ? countDistinctValid(rows, explicitDen) : sumValid(rows, explicitDen).sum;
    const denCount = usesCountDistinctDen ? denVal : sumValid(rows, explicitDen).count;
    if (numCount === 0 || denCount === 0) {
      return { value: null, status: 'missing_data', aggregationUsed: 'RATIO', reason: 'Numerator or denominator has no numeric values' };
    }
    if (denVal === 0) {
      return { value: null, status: 'zero_denominator', aggregationUsed: 'RATIO', reason: 'Denominator evaluates to zero' };
    }
    const isPct = kpi.format_hint === 'percent' || String(kpi.unit || '').trim() === '%' || fNoSpace.includes('*100');
    const periodDays = toFiniteNumber(kpi.period_days || kpi.reporting_period_days);
    let val = (numSum / denVal) * (isPct ? 100 : 1);
    if (isDurationOrDsoMetric(field, fieldMeta, kpi) && periodDays !== null && periodDays > 0) {
      val = (numSum / denVal) * periodDays;
    }
    return { value: val, status: 'verified_ratio', aggregationUsed: 'RATIO', reason: 'Calculated from aggregated numerator and denominator' };
  }

  // Any other complete formula is calculated exactly as it is written.
  const parts = formulaStr.match(/[A-Za-z_]\w*/g)?.filter((w) => !/^(SUM|AVG|MIN|MAX|COUNT|COUNT_DISTINCT|ABS)$/i.test(w)) || [];
  if (parts.length && (/[-+*/]/.test(formulaStr) || (agg === 'FORMULA' && !/^SUM\(/i.test(formulaStr))) && /^[\w\s.()+*/-]+$/.test(formulaStr) && parts.every((f) => hasFieldInRows(rows, f))
    && toFiniteNumber(kpi.period_days || kpi.reporting_period_days) === null) {
    const value = evaluateFormula(rows, formulaStr);
    if (value !== null) return { value, status: formulaStr.includes('/') ? 'verified_ratio' : 'valid', aggregationUsed: 'FORMULA', reason: 'Calculated with the formula' };
  }

  if (formulaStr && Array.isArray(kpi.source_measures) && kpi.source_measures.length >= 2 && fNoSpace.includes('/')) {
    const m1 = kpi.source_measures[0];
    const m2 = kpi.source_measures[1];
    if (!hasFieldInRows(rows, m1) || !hasFieldInRows(rows, m2)) {
      return {
        value: null,
        status: 'missing_data',
        aggregationUsed: 'FORMULA',
        reason: `Missing formula dependency (${m1} or ${m2}) in records`,
      };
    }
    const usesCountDistinctDen = /COUNT_DISTINCT\s*\(/i.test(formulaStr);
    const { sum: s1, count: c1 } = sumValid(rows, m1);
    const denInfo = usesCountDistinctDen
      ? { sum: countDistinctValid(rows, m2), count: countDistinctValid(rows, m2) }
      : sumValid(rows, m2);
    const s2 = denInfo.sum;
    if (c1 === 0 || denInfo.count === 0) {
      return { value: null, status: 'missing_data', aggregationUsed: 'FORMULA', reason: 'Formula inputs have no valid numeric values' };
    }
    if (s2 === 0) {
      return { value: null, status: 'zero_denominator', aggregationUsed: 'FORMULA', reason: 'Denominator evaluates to zero' };
    }
    // Variance % formula: (A - B) / ABS(A) * 100
    if (fNoSpace.includes('-') && fNoSpace.includes('*100')) {
      if (s1 === 0) {
        return { value: null, status: 'zero_denominator', aggregationUsed: 'FORMULA', reason: 'Baseline denominator evaluates to zero' };
      }
      return { value: ((s1 - s2) / Math.abs(s1)) * 100, status: 'verified_ratio', aggregationUsed: 'FORMULA', reason: 'Calculated post-aggregation variance % formula' };
    }
    // Ratio * 100 formula
    if (fNoSpace.includes('*100')) {
      return { value: (s1 / s2) * 100, status: 'verified_ratio', aggregationUsed: 'FORMULA', reason: 'Calculated post-aggregation percentage formula' };
    }
    // Direct ratio or DSO * periodDays
    const periodDaysMatch = formulaStr.match(/\*\s*(\d+(?:\.\d+)?)/);
    const mult = periodDaysMatch ? Number(periodDaysMatch[1]) : 1;
    return { value: (s1 / s2) * mult, status: 'verified_ratio', aggregationUsed: 'FORMULA', reason: 'Calculated post-aggregation ratio formula' };
  }

  // Difference formula: SUM(A) - SUM(B), e.g. Gross Margin
  const diff = /^SUM\((\w+)\)-SUM\((\w+)\)$/i.exec(fNoSpace);
  if (diff) {
    const a = sumValid(rows, diff[1]);
    const b = sumValid(rows, diff[2]);
    if (a.count === 0 || b.count === 0) {
      return { value: null, status: 'missing_data', aggregationUsed: 'FORMULA', reason: 'Formula inputs have no valid numeric values' };
    }
    return { value: a.sum - b.sum, status: 'valid', aggregationUsed: 'FORMULA', reason: 'Difference of two summed measures' };
  }

  // Direct COUNT / COUNT_DISTINCT
  if (agg === 'COUNT') {
    return { value: rows.length, status: 'valid', aggregationUsed: 'COUNT', reason: 'Row count' };
  }
  if (agg === 'COUNT_DISTINCT') {
    if (!field || !hasFieldInRows(rows, field)) {
      return { value: null, status: 'missing_data', aggregationUsed: 'COUNT_DISTINCT', reason: 'Measure field unavailable in records' };
    }
    return { value: countDistinctValid(rows, field), status: 'valid', aggregationUsed: 'COUNT_DISTINCT', reason: 'Distinct count' };
  }

  // Check numeric availability for single-field KPIs
  if (!field || !hasFieldInRows(rows, field)) {
    return { value: null, status: 'missing_data', aggregationUsed: null, reason: 'Measure unavailable in selected records' };
  }
  const vals = [];
  for (const r of rows) {
    const n = toFiniteNumber(r?.[field]);
    if (n !== null) vals.push(n);
  }
  if (vals.length === 0) {
    return { value: null, status: 'missing_data', aggregationUsed: null, reason: 'Measure has no numeric values' };
  }

  // 3. Weighted average when weight_field is explicitly supplied and valid
  const weightField = fr?.weight_field || kpi.weight_field || fieldMeta?.weight_field || null;
  if (weightField) {
    if (!hasFieldInRows(rows, weightField)) {
      return { value: null, status: 'missing_data', aggregationUsed: 'WEIGHTED_AVG', reason: `Weight field '${weightField}' unavailable` };
    }
    let wSum = 0;
    let wTotal = 0;
    for (const r of rows) {
      const v = toFiniteNumber(r?.[field]);
      const w = toFiniteNumber(r?.[weightField]);
      if (v !== null && w !== null && w >= 0) {
        wSum += v * w;
        wTotal += w;
      }
    }
    if (wTotal === 0) {
      return { value: null, status: 'zero_denominator', aggregationUsed: 'WEIGHTED_AVG', reason: 'Total weight evaluates to zero' };
    }
    return { value: wSum / wTotal, status: 'verified_weighted_avg', aggregationUsed: 'WEIGHTED_AVG', reason: `Weighted average using '${weightField}'` };
  }

  const nonAdditive = isNonAdditiveMetric(field, fieldMeta, kpi);
  const isDso = isDurationOrDsoMetric(field, fieldMeta, kpi);

  // 4. Non-additive / percentage / ratio / DSO guardrails:
  //    NEVER silently SUM or blindly arithmetic-AVG without documented AVG semantics!
  if (nonAdditive) {
    const kpiAggDoc = String(kpi.aggregation || '').toUpperCase();
    const metaAggDoc = String(fieldMeta?.aggregation || '').toUpperCase();
    const explicitlyDocumentedAvg = (
      (kpiAggDoc === 'AVG' && !isDso)
      || (metaAggDoc === 'AVG' && !isDso)
      || fieldMeta?.calculation?.mode === 'AVG'
      || (isDso && kpiAggDoc === 'AVG' && (kpi.aggregation_verified === true || declaresAverage(fieldMeta)))
    );
    if (explicitlyDocumentedAvg) {
      return {
        value: vals.reduce((a, b) => a + b, 0) / vals.length,
        status: 'verified_avg',
        aggregationUsed: 'AVG',
        reason: 'Arithmetic average per documented AVG aggregation semantics',
      };
    }
    return {
      value: null,
      status: 'unverified',
      aggregationUsed: null,
      reason: isDso
        ? 'DSO aggregation unverified (requires receivables/credit-sales inputs and reporting-period days)'
        : 'Percentage/ratio aggregation unverified (requires numerator/denominator or weight field)',
    };
  }

  // 5. Standard additive / positional aggregations
  if (agg === 'AVG') {
    return { value: vals.reduce((a, b) => a + b, 0) / vals.length, status: 'verified_avg', aggregationUsed: 'AVG', reason: 'Arithmetic average' };
  }
  if (agg === 'MIN') {
    return { value: Math.min(...vals), status: 'valid', aggregationUsed: 'MIN', reason: 'Minimum' };
  }
  if (agg === 'MAX') {
    return { value: Math.max(...vals), status: 'valid', aggregationUsed: 'MAX', reason: 'Maximum' };
  }
  return { value: vals.reduce((a, b) => a + b, 0), status: 'valid', aggregationUsed: 'SUM', reason: 'Additive sum' };
}

export function evalKpiValue(rows, kpi, fieldMeta = null) {
  return evaluateKpiWithStatus(rows, kpi, fieldMeta).value;
}

/** True when the CDS view itself says the field is averaged, as opposed to a guess from its name. */
export function declaresAverage(fieldMeta) {
  const a = fieldMeta?.annotations || {};
  return /^#?AVG$/i.test(String(a['Aggregation.default'] || a.DefaultAggregation || '').trim());
}

/**
 * Determine metadata-grounded aggregation mode for a chart series (primary or secondary).
 * Never silently sums non-additive fields or blindly averages unverified ratios/DSO.
 */
export function resolveChartSeriesAggregation(fieldName, fieldMeta = null, chartMeta = null) {
  const metaAgg = String(fieldMeta?.aggregation || '').toUpperCase();
  const chartAgg = String(chartMeta?.aggregation || '').toUpperCase();

  if (chartAgg === 'COUNT' || chartAgg === 'COUNT_DISTINCT') {
    return { mode: chartAgg, reason: 'Explicit count aggregation' };
  }

  // The backend decides this once per field and recommends only charts that can be calculated.
  const calc = fieldMeta?.calculation;
  if (calc?.mode) {
    // Chosen in Edit Mode: figures that can be added up also have an average, a lowest and a highest value.
    if (calc.mode === 'SUM' && chartMeta?.aggregation_chosen && ['AVG', 'MIN', 'MAX'].includes(chartAgg)) {
      return { mode: chartAgg, reason: 'Chosen by the user' };
    }
    return calc.mode === 'NONE'
      ? { mode: 'UNVERIFIED', reason: `${fieldMeta.label || fieldName} is a ratio or an average, and the data model does not say how to calculate it. Please choose another measure.` }
      : { ...calc, reason: 'Calculation defined by the CDS metadata' };
  }

  const nonAdditive = isNonAdditiveMetric(fieldName, fieldMeta, chartMeta);
  const isDso = isDurationOrDsoMetric(fieldName, fieldMeta, chartMeta);

  if (nonAdditive) {
    if (metaAgg === 'AVG' && !isDso) {
      return { mode: 'AVG', reason: 'Metadata specifies AVG aggregation' };
    }
    if (isDso && metaAgg === 'AVG' && (fieldMeta?.aggregation_verified === true || declaresAverage(fieldMeta))) {
      return { mode: 'AVG', reason: 'Verified DSO AVG semantics' };
    }
    if (chartAgg === 'AVG' && !isDso && chartMeta?.validation_status !== 'unverified') {
      return { mode: 'AVG', reason: 'Chart explicitly specifies AVG aggregation' };
    }
    return {
      mode: 'UNVERIFIED',
      reason: isDso
        ? `DSO field '${fieldName}' lacks verified aggregation formula`
        : `Non-additive field '${fieldName}' lacks numerator/denominator or verified AVG semantics`,
    };
  }

  if (metaAgg === 'AVG' || chartAgg === 'AVG') {
    return { mode: 'AVG', reason: 'Explicit AVG aggregation' };
  }
  return { mode: 'SUM', reason: 'Additive field summed at target grain' };
}
