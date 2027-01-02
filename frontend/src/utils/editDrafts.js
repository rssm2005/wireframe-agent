/** What the edit panels work on (a draft), and how a draft becomes a stored change. */
import { chartTypeLabel } from './chartTypes.js';
import { checkFormula, formulaField } from './formula.js';
import { moveTo, put } from './dashboardEdits.js';

const usable = (model) => (model?.measures || []).filter((m) => !m.is_hidden && m.calculation?.mode !== 'NONE');
export const usableMeasures = usable;
const fieldsOf = (model) => model?.fields || [];

/** Ways a measure can be added up. Ratios keep the calculation of the data model. */
export function aggregationsFor(measure) {
  const mode = measure?.calculation?.mode || 'SUM';
  return mode === 'SUM' ? ['SUM', 'AVG', 'MIN', 'MAX', 'COUNT'] : [mode, 'COUNT'];
}
export const AGGREGATION_LABELS = { SUM: 'Sum', AVG: 'Average', MIN: 'Lowest', MAX: 'Highest', COUNT: 'Number of records', COUNT_DISTINCT: 'Number of different values', FORMULA: 'Formula of the data model' };

const LOOK_KEYS = ['backgroundColor', 'borderColor', 'titleColor', 'titleFontSize', 'borderRadius', 'dataLabelsVisible', 'legendPosition', 'gridlines', 'axisLabels', 'valueColor'];
const pickLook = (o = {}) => Object.fromEntries(LOOK_KEYS.filter((k) => o[k] !== undefined && o[k] !== null).map((k) => [k, o[k]]));

export function chartDraft(cw, { title, look = {}, position = 1 }) {
  const ch = cw.chart || {};
  return {
    title: title || ch.title || '',
    titleTyped: false,
    subtitle: ch.card_subtitle || '',
    source_model_id: cw.source_model_id,
    chart_type: ch.chart_type || 'bar_column',
    measure: ch.measure || '',
    secondary_measure: ch.secondary_measure || '',
    dimension: ch.dimensions?.[0] || '',
    dimension2: ch.dimensions?.[1] || '',
    aggregation: ch.aggregation || 'SUM',
    aggregation_chosen: Boolean(ch.aggregation_chosen),
    formulaOn: Boolean(ch.formula),
    formula: ch.formula_text || ch.formula || '',
    formula_label: ch.formula_label || '',
    format: ch.formula_format || 'auto',
    scale: ch.number_format?.scale || 'auto',
    decimals: ch.number_format?.decimals ?? 'auto',
    sortBy: ch.sortBy || 'value_desc',
    rankMode: ch.rankMode || 'all',
    rankCount: ch.rankCount || 5,
    filters: ch.widget_filters || [],
    showPrior: ch.show_prior !== false,
    colSpan: cw.colSpan || 'auto',
    height: cw.height || 'auto',
    position,
    color: ch.color || null,
    ...pickLook(look),
  };
}

const numberFormat = (d) => {
  const out = { ...(d.scale === 'auto' ? {} : { scale: d.scale }), ...(d.decimals === 'auto' ? {} : { decimals: Number(d.decimals) }) };
  return Object.keys(out).length ? out : null;
};

export function chartChange(d, model) {
  const check = d.formulaOn ? checkFormula(d.formula, fieldsOf(model)) : null;
  return {
    title: d.title,
    businessTitle: d.title,
    card_subtitle: d.subtitle || '',
    source_model_id: d.source_model_id,
    chart_type: d.chart_type,
    sac_display_name: chartTypeLabel(d.chart_type),
    measure: d.measure,
    secondary_measure: d.secondary_measure || null,
    dimensions: [...new Set([d.dimension, d.dimension2])].filter(Boolean),
    aggregation: d.aggregation,
    aggregation_chosen: d.aggregation_chosen,
    formula: check ? check.formula || d.formula || ' ' : null,
    formula_text: check ? d.formula : null,
    formula_label: check ? d.formula_label.trim() || 'Calculated value' : null,
    formula_format: check ? d.format : null,
    number_format: numberFormat(d),
    sortBy: d.sortBy,
    rankMode: d.rankMode,
    rankCount: Number(d.rankCount) || 5,
    widget_filters: d.filters.filter((f) => f.field),
    show_prior: d.showPrior,
    color: d.color,
    legend_position: d.legendPosition || 'top',
    legend_visible: d.legendPosition !== 'none',
    styleOverrides: pickLook(d),
  };
}

export function kpiDraft(kw, { position = 1 } = {}) {
  const k = kw.kpi || {};
  return {
    title: k.kpi_name || '',
    description: k.business_explanation || '',
    source_model_id: kw.source_model_id,
    measure: k.source_measure || '',
    aggregation: k.formula ? 'SUM' : k.aggregation || 'SUM',
    formulaOn: Boolean(k.formula),
    formula: k.formula_text || k.formula || '',
    format: k.formula_format || { percent: 'percent', currency: 'currency', duration: 'days' }[k.format_hint] || 'auto',
    unit: k.unit && k.unit !== '%' ? k.unit : '',
    scale: k.number_format?.scale || 'auto',
    decimals: k.number_format?.decimals ?? 'auto',
    filters: k.widget_filters || [],
    showPrior: k.show_prior !== false,
    calculationChanged: false,
    position,
    ...pickLook(k.look),
  };
}

/** The changed KPI. Its calculation stays exactly as it was unless the user changed it. */
export function kpiChange(d, kpi, model) {
  const base = {
    ...kpi,
    kpi_name: d.title,
    business_explanation: d.description,
    number_format: numberFormat(d),
    widget_filters: d.filters.filter((f) => f.field),
    show_prior: d.showPrior,
    look: pickLook(d),
  };
  if (!d.calculationChanged) return base;
  const reset = { formula_resolution: null, numerator_field: null, denominator_field: null, validation_status: 'valid', calculation_status: null, additivity_warning: null };
  if (d.formulaOn) {
    const check = checkFormula(d.formula, fieldsOf(model));
    const field = formulaField({ formula: d.formula, label: d.title, format: d.format, unit: d.unit }, fieldsOf(model));
    return {
      ...base,
      ...reset,
      source_measure: check.fields[0] || d.measure,
      source_measures: check.fields,
      aggregation: 'FORMULA',
      formula: check.formula || d.formula || ' ',
      formula_text: d.formula,
      formula_format: d.format,
      is_derived: true,
      format_hint: { ratio: 'percent', currency: 'currency', duration: 'duration' }[field.semantic_type] || 'number',
      currency_field: field.currency_field || null,
      unit_field: null,
      unit: field.semantic_type === 'ratio' ? '%' : d.unit || null,
      ...(check.ok ? {} : { validation_status: 'invalid', formula_resolution: { verification_status: 'invalid', rejection_reason: check.error } }),
    };
  }
  const m = usable(model).find((x) => x.technical_name === d.measure);
  const own = m?.calculation?.mode === 'FORMULA' && d.aggregation !== 'COUNT' ? m.calculation.formula : null;
  const counted = d.aggregation === 'COUNT';
  return {
    ...base,
    ...reset,
    source_measure: d.measure,
    source_measures: [d.measure],
    aggregation: d.aggregation,
    formula: own,
    formula_text: null,
    formula_format: null,
    is_derived: Boolean(own),
    format_hint: counted ? 'number' : m?.semantic_type === 'currency' ? 'currency' : m?.semantic_type === 'ratio' || /\*\s*100/.test(own || '') ? 'percent' : m?.semantic_type === 'duration' ? 'duration' : 'number',
    currency_field: counted ? null : m?.currency_field || null,
    unit_field: counted ? null : m?.unit_field || null,
    unit: d.unit || (counted ? null : m?.unit || null),
  };
}

export const SCALE_OPTIONS = [['auto', 'Automatic'], ['none', 'Full number'], ['thousand', 'Thousand (K)'], ['million', 'Million (M)'], ['billion', 'Billion (B)']];
export const DECIMAL_OPTIONS = [['auto', 'Automatic'], ['0', '0'], ['1', '1'], ['2', '2'], ['3', '3']];

export const CONTROL_TYPES = [
  { id: 'multi_select_dropdown', label: 'Dropdown, several values', mode: 'multi' },
  { id: 'single_select_dropdown', label: 'Dropdown, one value', mode: 'single' },
  { id: 'searchable_multi_select', label: 'List with search', mode: 'multi' },
  { id: 'searchable_lazy_select', label: 'List with search in SAP', mode: 'multi' },
  { id: 'year_selector', label: 'Year', mode: 'multi', time: true },
  { id: 'month_selector', label: 'Month', mode: 'multi', time: true },
  { id: 'date_range', label: 'Date range', mode: 'range', time: true },
  { id: 'geo_selector', label: 'Region', mode: 'multi' },
  { id: 'boolean_toggle', label: 'On / off', mode: 'single' },
];

export const filterDraft = (f) => ({
  source_model_id: f.source_model_id || '',
  field: f.derivedFromDateField || f.technicalFieldName || '',
  granularity: f.derivedGranularity || '',
  title: f.displayLabel || '',
  controlType: f.controlType || 'multi_select_dropdown',
  selectionMode: f.selectionMode || 'multi',
  linked: f.linked_fields || {},
  enabled: f.enabled !== false,
});

export const filterChange = (d) => ({
  source_model_id: d.source_model_id,
  technicalFieldName: d.field,
  derivedFromDateField: null,
  derivedGranularity: d.granularity || null,
  displayLabel: d.title,
  controlType: d.controlType,
  filterType: d.controlType,
  selectionMode: d.selectionMode,
  linked_fields: Object.fromEntries(Object.entries(d.linked).filter(([, v]) => v)),
  enabled: d.enabled,
});

/** All edits with the open draft applied, so the dashboard shows it while it is being edited. */
export function withDraft(edits, editing, { dashId, ids = [], modelOf }) {
  if (!editing) return edits;
  const { kind, id, draft, added } = editing;
  const model = modelOf(draft.source_model_id);
  if (kind === 'chart') {
    let next = added ? put(edits, 'addedChartsByDash', dashId, [...(edits.addedChartsByDash[dashId] || []), added]) : edits;
    next = put(next, 'localChartOverrides', id, chartChange(draft, model));
    next = put(next, 'chartSizesByDash', dashId, { ...(next.chartSizesByDash[dashId] || {}), [id]: { colSpan: draft.colSpan, height: draft.height } });
    return ids.indexOf(id) === draft.position - 1 ? next : put(next, 'chartOrderByDash', dashId, moveTo(ids, id, draft.position));
  }
  if (kind === 'kpi') {
    let next = added ? put(edits, 'addedKpisByDash', dashId, [...(edits.addedKpisByDash[dashId] || []), added]) : edits;
    next = put(next, 'localKpiOverrides', id, { ...(edits.localKpiOverrides[id] || {}), source_model_id: draft.source_model_id, kpi: kpiChange(draft, editing.kpi, model) });
    return ids.indexOf(id) === draft.position - 1 ? next : put(next, 'kpiOrderByDash', dashId, moveTo(ids, id, draft.position));
  }
  const next = added ? put(edits, 'addedFiltersByDash', dashId, [...(edits.addedFiltersByDash[dashId] || []), added]) : edits;
  return put(next, 'localFilterOverridesByDash', dashId, { ...(next.localFilterOverridesByDash[dashId] || {}), [id]: filterChange(draft) });
}

/** Why a draft cannot be applied yet; empty when it can. */
export function draftProblem(editing, model) {
  if (!editing) return '';
  const d = editing.draft;
  if (!String(d.title || '').trim()) return 'Please enter a title.';
  if (editing.kind === 'filter') return d.field ? '' : 'Please choose a field.';
  if (d.formulaOn) return checkFormula(d.formula, fieldsOf(model)).error;
  return d.measure ? '' : 'Please choose a measure.';
}
