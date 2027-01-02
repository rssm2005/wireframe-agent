/**
 * The dashboard on screen as a build plan for SAP Analytics Cloud.
 *
 * It keeps the layout of the earlier blueprint (id, name, version, kpis, pages with widgets) and adds
 * what a Playwright script needs: one data source per model, exact calculations, input controls with the
 * widgets they work on, positions without overlap, and a list of single steps in the order of work.
 * No business records are included.
 */
import { checkFormula } from './formula.js';

export const BLUEPRINT_VERSION = '3.0';
const CANVAS = { width: 1600, height: 900 };
const MARGIN = 32;
const GAP = 16;
const INNER = CANVAS.width - 2 * MARGIN;
const CHARTS_TOP = 280;
const MIN_ROW = 270;
const PALETTE = ['#1264B8', '#A9B8CB', '#D9822B', '#0E9AA7', '#7A5BC4'];

export const SAC_NAMES = {
  numeric_point: 'Numeric Point',
  bar_column: 'Bar/Column',
  stacked_bar_column: 'Stacked Bar/Column',
  line: 'Line',
  area: 'Area',
  stacked_area: 'Stacked Area',
  combination_column_line: 'Combination Column & Line',
  donut: 'Donut',
  pie: 'Pie',
  waterfall: 'Waterfall',
  heat_map: 'Heat Map',
  scatterplot: 'Scatterplot',
  bullet: 'Bullet',
  table: 'Table',
};

const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
const compact = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== ''));

/** Equal columns in one row. */
const rowOf = (count, y, height) => {
  const width = Math.floor((INNER - GAP * (count - 1)) / Math.max(1, count));
  return Array.from({ length: count }, (_, i) => ({ x: MARGIN + i * (width + GAP), y, width, height }));
};

/** Charts on a grid of 12 columns, in the rows they have on screen. */
export function layoutCharts(charts) {
  const rows = [];
  charts.forEach((c, i) => {
    const span = Math.min(12, Math.max(3, Math.round(c.span || 6)));
    const row = rows.find((r) => r.used + span <= 12) || rows[rows.push({ used: 0, items: [] }) - 1];
    row.items.push({ i, span, start: row.used, height: c.height });
    row.used += span;
  });
  const shared = Math.floor((CANVAS.height - MARGIN - CHARTS_TOP - GAP * (rows.length - 1)) / Math.max(1, rows.length));
  const column = (INNER + GAP) / 12;
  const boxes = [];
  let y = CHARTS_TOP;
  rows.forEach((r) => {
    const own = Math.max(0, ...r.items.map((x) => Number(x.height) || 0));
    const height = own || Math.max(MIN_ROW, shared);
    r.items.forEach((x) => {
      const left = Math.round(MARGIN + x.start * column);
      boxes[x.i] = { x: left, y, width: Math.round(MARGIN + (x.start + x.span) * column - GAP) - left, height };
    });
    y += height + GAP;
  });
  return { boxes, height: Math.max(CANVAS.height, y - GAP + MARGIN) };
}

/** "SUM(A) / SUM(B)" in the notation of the SAC formula editor. Other functions need a measure of their own. */
function sacFormula(formula, modelId) {
  const helpers = [];
  const text = formula.replace(/\b(SUM|AVG|MIN|MAX|COUNT|COUNT_DISTINCT)\((\w+)\)/g, (_, fn, field) => {
    if (fn === 'SUM') return `["${modelId}":${field}]`;
    const name = `${fn}_${field}`;
    if (!helpers.some((h) => h.name === name)) helpers.push({ name, type: 'aggregation', operation: fn, field });
    return `[#${name}]`;
  });
  return { text, helpers };
}

/**
 * @param dash    { id, name, subtitle }
 * @param models  [{ id, label, fields }]
 * @param kpis    [{ id, title, modelId, measures: [measure], comparison, format, filters, style }]
 * @param charts  [{ id, title, subtitle, modelId, type, measures, dimensions, comparison, sort, top, filters, format, style, span, height }]
 * @param filters [{ id, title, modelId, field, granularity, controlType, selection, linked: { modelId: field } }]
 * A measure is { field, label, aggregation, formula, unit, currency }.
 */
export function buildStoryBlueprint({ dash, models, kpis, charts, filters, createdAt = new Date() }) {
  const modelOf = new Map(models.map((m) => [m.id, m]));
  const fieldOf = (modelId, name) => modelOf.get(modelId)?.fields.find((f) => f.technical_name === name);
  const names = new Set();
  const uniqueName = (base) => {
    let name = base.slice(0, 60);
    for (let n = 2; names.has(name); n += 1) name = `${base.slice(0, 56)}_${n}`;
    names.add(name);
    return name;
  };
  const calculated = new Map(); // model and definition -> calculated measure
  const addCalculated = (modelId, entry) => {
    const key = JSON.stringify([modelId, entry.formula || [entry.operation, entry.field]]);
    if (!calculated.has(key)) {
      const taken = [...calculated.values()].some((c) => c.name === entry.name);
      calculated.set(key, { modelId, ...entry, name: taken ? `${entry.name}_${calculated.size + 1}` : entry.name });
    }
    return calculated.get(key).name;
  };
  const bind = (modelId, m) => {
    const base = { label: m.label, unit: m.unit, currency: m.currency };
    if (m.formula) {
      const sac = sacFormula(m.formula, modelId);
      sac.helpers.forEach((h) => addCalculated(modelId, { ...h, label: `${h.operation} of ${fieldOf(modelId, h.field)?.label || h.field}` }));
      const name = addCalculated(modelId, { name: `calc_${slug(m.label)}`, type: 'formula', label: m.label, formula: m.formula, sacFormula: sac.text, usesFields: checkFormula(m.formula, modelOf.get(modelId)?.fields || []).fields });
      return compact({ name, ...base, aggregation: 'FORMULA', formula: m.formula, sourceFields: calculated.get(JSON.stringify([modelId, m.formula])).usesFields });
    }
    if (m.aggregation && m.aggregation !== 'SUM') {
      const name = addCalculated(modelId, { name: `${m.aggregation}_${m.field}`, type: 'aggregation', operation: m.aggregation, field: m.field, label: m.label });
      return compact({ name, ...base, aggregation: m.aggregation, sourceFields: [m.field] });
    }
    return compact({ name: m.field, ...base, aggregation: 'SUM', sourceFields: [m.field] });
  };
  const widget = (w, type, pageId, layout, prefix) => {
    const measures = w.measures.map((m) => bind(w.modelId, m));
    const dimensions = (w.dimensions || []).map((name) => {
      const f = fieldOf(w.modelId, name);
      return compact({ name, label: f?.label || name, role: f?.role === 'time' || w.timeDimension?.[name] ? 'time' : 'dimension', granularity: w.timeDimension?.[name] });
    });
    const first = w.measures[0];
    return {
      id: w.id,
      type,
      sacType: SAC_NAMES[type] || type,
      pageId,
      dataSource: { modelId: w.modelId, label: modelOf.get(w.modelId)?.label || w.modelId },
      label: {
        title: w.title,
        ...(w.subtitle ? { subtitle: w.subtitle } : {}),
        widgetName: uniqueName(`${prefix}_${slug(first?.formula ? first.label : first?.field) || 'empty'}${w.dimensions?.length ? `_by_${w.dimensions.map(slug).join('_')}` : ''}`),
      },
      bindings: { measures: measures.map((m) => m.name), dimensions: dimensions.map((d) => d.name) },
      measureDetails: measures,
      dimensionDetails: dimensions,
      comparison: w.comparison ? { type: 'prior_year', show: ['prior_value', 'growth'], growthUnit: w.format?.kind === 'percent' ? 'percentage_points' : 'percent', increaseColor: '#16865B', decreaseColor: '#C93545', neutralColor: '#64748B' } : { type: 'none' },
      ...(w.sort ? { sort: w.sort } : {}),
      ...(w.top ? { ranking: w.top } : {}),
      filters: (w.filters || []).filter((f) => f.values?.length).map((f) => ({ dimension: f.field, values: f.values })),
      numberFormat: compact({ kind: w.format?.kind || 'number', scale: w.format?.scale || 'auto', decimals: w.format?.decimals, unit: w.format?.unit, currency: w.format?.currency }),
      style: {
        colorPalette: [...new Set([w.style?.color, ...PALETTE].filter(Boolean))].slice(0, 5),
        fontFamily: '72 (SAP corporate font)',
        ...w.style,
      },
      layout,
    };
  };

  const pageId = 'page_1';
  const kpiBoxes = rowOf(kpis.length, 152, 112);
  const kpiWidgets = kpis.map((k, i) => widget(k, 'numeric_point', pageId, kpiBoxes[i], 'kpi'));
  const { boxes, height } = layoutCharts(charts);
  const chartWidgets = charts.map((c, i) => widget(c, c.type, pageId, boxes[i], c.type === 'table' ? 'table' : 'chart'));
  const all = [...kpiWidgets, ...chartWidgets];
  const filterBoxes = rowOf(filters.length, 88, 48);
  const inputControls = filters.map((f, i) => {
    const fields = { [f.modelId]: f.field, ...f.linked };
    return {
      id: f.id,
      type: 'input_control',
      pageId,
      dataSource: { modelId: f.modelId, label: modelOf.get(f.modelId)?.label || f.modelId },
      label: { title: f.title, widgetName: uniqueName(`filter_${slug(f.title) || slug(f.field)}`) },
      dimension: f.field,
      granularity: f.granularity || null,
      controlType: f.controlType,
      selection: f.selection,
      defaultValue: 'ALL',
      linkedFields: fields,
      linkedWidgets: all.filter((w) => fields[w.dataSource.modelId]).map((w) => ({ id: w.id, widgetName: w.label.widgetName, field: fields[w.dataSource.modelId] })),
      layout: filterBoxes[i],
    };
  });
  const title = { id: 'story_title', type: 'text', pageId, label: { title: dash.name, widgetName: uniqueName('story_title') }, text: dash.name, subtitle: dash.subtitle || '', layout: { x: MARGIN, y: 24, width: INNER, height: 48 } };
  const calculatedMeasures = [...calculated.values()];
  const dataSources = models.filter((m) => all.some((w) => w.dataSource.modelId === m.id)).map((m, i) => {
    const own = all.filter((w) => w.dataSource.modelId === m.id);
    const list = (get) => [...new Set(own.flatMap(get))].filter(Boolean);
    return {
      key: `model_${i + 1}`,
      modelId: m.id,
      label: m.label,
      measures: list((w) => w.measureDetails.flatMap((x) => x.sourceFields || [])),
      dimensions: [...new Set([...list((w) => [...w.bindings.dimensions, ...w.filters.map((f) => f.dimension)]), ...inputControls.map((c) => c.linkedFields[m.id]).filter(Boolean)])],
      calculatedMeasures: calculatedMeasures.filter((c) => c.modelId === m.id).map((c) => c.name),
      usedBy: own.map((w) => w.label.widgetName),
    };
  });
  const sourceIds = new Set(dataSources.map((d) => d.modelId));
  const linkedDimensions = inputControls
    .map((c) => ({ title: c.label.title, fields: Object.fromEntries(Object.entries(c.linkedFields).filter(([id]) => sourceIds.has(id))) }))
    .filter((l) => Object.keys(l.fields).length > 1);

  const blueprint = {
    id: `story_${slug(dash.id)}`,
    name: dash.name,
    version: 1,
    blueprintVersion: BLUEPRINT_VERSION,
    createdAt: createdAt.toISOString(),
    dataSources,
    linkedDimensions,
    calculatedMeasures,
    kpis: kpiWidgets,
    inputControls,
    pages: [{
      id: pageId,
      name: 'Page_1',
      display_name: dash.name.slice(0, 60),
      layout: 'canvas',
      canvas: { coordinateSystem: 'canvas_px_v1', width: CANVAS.width, height },
      header: title,
      widgets: chartWidgets,
    }],
    notes: [
      'This is a build plan for a Playwright script, not a file that SAP Analytics Cloud can import.',
      'Each step names an action and its exact values. Button and field selectors depend on the SAC tenant and version, so the script has to map every action to the selectors of your tenant.',
      'Model names are CDS view names. Check how each view is called as a model in your tenant.',
      'No business records are included.',
    ],
  };
  blueprint.steps = buildSteps(blueprint);
  blueprint.validation = checkBlueprint(blueprint, models);
  return blueprint;
}

/** Single actions in the order of work. Every step has exact values and a check for the script. */
function buildSteps(bp) {
  const steps = [];
  const add = (phase, action, params, verify) => steps.push({ step: steps.length + 1, phase, action, params, verify });
  const page = bp.pages[0];
  add('story', 'create_story', { pageType: 'canvas' }, 'An empty canvas page is open');
  add('story', 'rename_page', { page: page.id, name: page.display_name }, `The page tab shows "${page.display_name}"`);
  add('story', 'set_page_size', { page: page.id, width: page.canvas.width, height: page.canvas.height }, `The page is ${page.canvas.width} x ${page.canvas.height} px`);
  bp.dataSources.forEach((d) => add('data', 'add_model', { modelId: d.modelId }, `"${d.modelId}" is in the list of data sources`));
  bp.calculatedMeasures.forEach((c) => add('data', 'create_calculated_measure', compact({ modelId: c.modelId, type: c.type, name: c.name, label: c.label, formula: c.sacFormula, operation: c.operation, field: c.field }), `"${c.name}" is in the measures of "${c.modelId}"`));
  bp.linkedDimensions.forEach((l) => add('data', 'link_dimensions', { fields: l.fields }, `"${l.title}" is linked between ${Object.keys(l.fields).length} models`));
  add('header', 'add_text', { widgetName: page.header.label.widgetName, text: page.header.text, layout: page.header.layout }, `The page shows "${page.header.text}"`);
  bp.inputControls.forEach((c) => {
    const widgetName = c.label.widgetName;
    add('filters', 'add_input_control', compact({ widgetName, modelId: c.dataSource.modelId, dimension: c.dimension, granularity: c.granularity, title: c.label.title, selection: c.selection }), `The input control "${c.label.title}" is on the page`);
    add('filters', 'set_layout', { widgetName, ...c.layout }, 'Position and size match');
  });
  [...bp.kpis, ...page.widgets].forEach((w) => {
    const widgetName = w.label.widgetName;
    const phase = w.type === 'numeric_point' ? 'kpis' : 'charts';
    add(phase, w.type === 'table' ? 'add_table' : 'add_chart', { widgetName, pageId: w.pageId }, `A widget named "${widgetName}" is selected`);
    add(phase, 'set_data_source', { widgetName, modelId: w.dataSource.modelId }, `The builder shows "${w.dataSource.modelId}"`);
    if (w.type !== 'table') add(phase, 'set_chart_type', { widgetName, type: w.type, sacType: w.sacType }, `The chart type is "${w.sacType}"`);
    w.measureDetails.forEach((m, i) => add(phase, 'add_measure', { widgetName, measure: m.name, axis: measureAxis(w.type, i) }, `"${m.name}" is in the measures`));
    w.dimensionDetails.forEach((d, i) => add(phase, 'add_dimension', compact({ widgetName, dimension: d.name, role: dimensionRole(w.type, i), granularity: d.granularity }), `"${d.name}" is in the dimensions`));
    w.filters.forEach((f) => add(phase, 'add_widget_filter', { widgetName, dimension: f.dimension, values: f.values }, `${f.values.length} value(s) of "${f.dimension}" are selected`));
    if (w.comparison.type !== 'none') add(phase, 'add_comparison', { widgetName, type: 'prior_year', growthUnit: w.comparison.growthUnit }, 'The prior year and the growth are shown');
    if (w.sort) add(phase, 'set_sort', { widgetName, ...w.sort }, 'The order matches');
    if (w.ranking) add(phase, 'set_ranking', { widgetName, ...w.ranking }, `${w.ranking.direction === 'bottom' ? 'Bottom' : 'Top'} ${w.ranking.count} is set`);
    add(phase, 'set_number_format', { widgetName, ...w.numberFormat }, 'The figures use this format');
    add(phase, 'set_title', compact({ widgetName, title: w.label.title, subtitle: w.label.subtitle }), `The title is "${w.label.title}"`);
    add(phase, 'set_style', { widgetName, ...w.style }, 'Colours and fonts match');
    add(phase, 'set_layout', { widgetName, ...w.layout }, 'Position and size match');
  });
  bp.inputControls.forEach((c) => add('links', 'link_input_control', { widgetName: c.label.widgetName, targets: c.linkedWidgets }, `A selection in "${c.label.title}" changes ${c.linkedWidgets.length} widget(s)`));
  add('finish', 'save_story', { name: bp.name }, `The story "${bp.name}" is saved`);
  add('finish', 'verify_story', { kpis: bp.kpis.length, charts: page.widgets.length, inputControls: bp.inputControls.length }, 'All widgets show data and none shows an error');
  return steps;
}

const measureAxis = (type, i) => (type === 'scatterplot' ? ['x', 'y'][i] || 'size' : type === 'bullet' ? ['actual', 'target'][i] || 'actual'
  : type === 'combination_column_line' ? ['column', 'line'][i] || 'line' : type === 'heat_map' ? 'color' : 'primary');
const dimensionRole = (type, i) => (i === 0 ? 'axis' : type === 'heat_map' ? 'second_axis' : type === 'table' ? 'row' : 'color');

const overlap = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

/** Checks the plan itself. `ready` is false as soon as a script could not build it exactly. */
export function checkBlueprint(bp, models) {
  const page = bp.pages[0];
  const widgets = [...bp.kpis, ...page.widgets];
  const known = new Map(models.map((m) => [m.id, new Set(m.fields.map((f) => f.technical_name))]));
  const calc = new Set(bp.calculatedMeasures.map((c) => `${c.modelId}|${c.name}`));
  const checks = [];
  const check = (rule, problems, level = 'error') => checks.push({ rule, status: problems.length ? level : 'passed', problems });
  const t = (w) => `"${w.label.title}"`;

  check('5 to 6 KPIs', bp.kpis.length >= 5 && bp.kpis.length <= 6 ? [] : [`There are ${bp.kpis.length} KPIs`], 'warning');
  check('Exactly 4 charts', page.widgets.length === 4 ? [] : [`There are ${page.widgets.length} charts`], 'warning');
  check('Every widget has a known model', widgets.filter((w) => !known.has(w.dataSource.modelId)).map(t));
  check('Every field exists in its model', [...widgets.flatMap((w) => {
    const has = known.get(w.dataSource.modelId) || new Set();
    return [
      ...w.bindings.measures.filter((m) => !has.has(m) && !calc.has(`${w.dataSource.modelId}|${m}`)),
      ...w.measureDetails.flatMap((m) => m.sourceFields || []).filter((f) => !has.has(f)),
      ...w.bindings.dimensions.filter((d) => !has.has(d)),
      ...w.filters.map((f) => f.dimension).filter((d) => !has.has(d)),
    ].map((f) => `${t(w)}: ${f}`);
  }), ...bp.inputControls.flatMap((c) => Object.entries(c.linkedFields).filter(([id, f]) => known.has(id) && !known.get(id).has(f)).map(([, f]) => `${t(c)}: ${f}`))]);
  check('Every widget has a measure and every chart a dimension', widgets.filter((w) => !w.bindings.measures.length || (w.type !== 'numeric_point' && !w.bindings.dimensions.length)).map(t));
  check('Every formula can be calculated', bp.calculatedMeasures.filter((c) => c.type === 'formula')
    .map((c) => [c, checkFormula(c.formula, models.find((m) => m.id === c.modelId)?.fields || [])]).filter(([, r]) => !r.ok).map(([c, r]) => `"${c.label}": ${r.error}`));
  const names = [...widgets, ...bp.inputControls].map((w) => w.label.widgetName);
  check('Widget names are unique', names.filter((n, i) => names.indexOf(n) !== i));
  const boxes = [page.header, ...bp.inputControls, ...widgets];
  check('Nothing overlaps or leaves the page', boxes.flatMap((a, i) => [
    ...(a.layout.x < 0 || a.layout.x + a.layout.width > page.canvas.width || a.layout.y + a.layout.height > page.canvas.height ? [`${t(a)} is outside the page`] : []),
    ...boxes.slice(i + 1).filter((b) => overlap(a.layout, b.layout)).map((b) => `${t(a)} and ${t(b)} overlap`),
  ]));
  check('Every filter works on at least one widget', bp.inputControls.filter((c) => !c.linkedWidgets.length).map(t));
  check('Every title is filled in', widgets.filter((w) => !String(w.label.title || '').trim()).map((w) => w.id));
  check('Amounts have a currency', widgets.filter((w) => w.numberFormat.kind === 'currency' && !w.numberFormat.currency).map(t), 'warning');
  return { ready: !checks.some((c) => c.status === 'error'), errors: checks.filter((c) => c.status === 'error').length, warnings: checks.filter((c) => c.status === 'warning').length, checks };
}
