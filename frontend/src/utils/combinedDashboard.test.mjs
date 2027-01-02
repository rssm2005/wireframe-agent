import test from 'node:test';
import assert from 'node:assert/strict';
import { combinedChoices, combinedDashboard, combineFilters, modelDashboard } from './combinedDashboard.js';
import { applyEdits, change, moveTo, put, redo, startHistory, undo } from './dashboardEdits.js';
import { checkFormula, formulaField } from './formula.js';
import { evaluateFormula, evaluateKpiWithStatus } from './kpiEvaluation.js';
import { applyWidgetFilters, sortChartView } from './dashboardViewModel.js';
import { buildStoryBlueprint } from './storyBlueprint.js';

const m = (technical_name, extra = {}) => ({ technical_name, label: technical_name, role: 'measure', calculation: { mode: 'SUM' }, ...extra });
const d = (technical_name, label, role = 'dimension') => ({ technical_name, label, role });
const model = (id, n, { score = 80, rows, dims, names = (i) => `${id} KPI ${i}` }) => ({
  id,
  kpis: Array.from({ length: n }, (_, i) => ({ score: score - i, kpi: { kpi_id: `k${i}`, kpi_name: names(i), source_measure: 'Net' } })),
  charts: Array.from({ length: 4 }, (_, i) => ({ chart_id: `c${i}`, title: `${id} chart ${i}`, story_layer: i < 2 ? 'primary' : 'supporting', suitability_score: 90 - i, measure: 'Net', dimensions: ['Customer'] })),
  filters: dims.map((x) => ({ filter_id: `${id}_${x.technical_name}`, technicalFieldName: x.technical_name, displayLabel: x.label })),
  analysis: { classified_model: { dimensions: dims, fields: [m('Net', { semantic_type: 'currency' }), m('Cost', { semantic_type: 'currency' }), m('Qty'), ...dims] }, dashboard_profile: { title: `${id} Performance` }, synthetic_rows: rows },
});
const A = model('SALES', 6, { dims: [d('BillingMonth', 'Billing Month', 'time'), d('Customer', 'Customer'), d('Region', 'Region')], rows: [{ BillingMonth: '202601', Customer: 'ABC', Region: 'North', Net: 10 }] });
const B = model('CREDIT', 6, { score: 99, dims: [d('YearMonth', 'Year Month', 'time'), d('CUSTOMER', 'Customer'), d('Region', 'Region')], rows: [{ YearMonth: '202601', CUSTOMER: 'ABC', Region: 'X1', Net: 5 }] });

test('combined dashboard has 6 KPIs and 4 charts taken from both models in turn', () => {
  const dash = combinedDashboard([A, B]);
  const of = (kind, id) => dash.widgets.filter((w) => w.kind === kind && w.source_model_id === id).length;
  assert.deepEqual([of('kpi', 'SALES'), of('kpi', 'CREDIT'), of('chart', 'SALES'), of('chart', 'CREDIT')], [3, 3, 2, 2]);
  assert.equal(new Set(dash.widgets.map((w) => w.widget_id)).size, 10);
  assert.deepEqual(dash.widgets.filter((w) => w.kind === 'chart').map((w) => w.chart.story_layer), ['primary', 'primary', 'supporting', 'supporting']);
  assert.equal(dash.name, 'SALES Performance and CREDIT Performance Dashboard');
});

test('a KPI that both models have is used once, and the choice of the user wins', () => {
  const both = [A, B].map((x) => ({ ...x, kpis: x.kpis.map((s, i) => (i ? s : { ...s, kpi: { ...s.kpi, kpi_name: 'Net Sales' } })) }));
  const { kpis, suggested } = combinedChoices(both);
  assert.equal(suggested.kpis.map((id) => kpis.find((k) => k.widget_id === id).label).filter((l) => l === 'Net Sales').length, 1);
  const dash = combinedDashboard([A, B], { kpis: ['CREDIT__k5'], charts: ['SALES__c3', 'CREDIT__c0'] }, 'My Board');
  assert.deepEqual([dash.name, ...dash.widgets.map((w) => w.widget_id)], ['My Board', 'CREDIT__k5', 'SALES__c3', 'CREDIT__c0']);
});

test('shared fields become one filter; the same name with other values stays separate', () => {
  const filters = combineFilters([A, B]);
  assert.deepEqual(filters.map((f) => [f.source_model_id, f.technicalFieldName, f.linked_fields]), [
    ['SALES', 'BillingMonth', { CREDIT: 'YearMonth' }], ['SALES', 'Customer', { CREDIT: 'CUSTOMER' }], ['SALES', 'Region', {}], ['CREDIT', 'Region', {}],
  ].sort((a, b) => filters.findIndex((f) => f.source_model_id === a[0] && f.technicalFieldName === a[1]) - filters.findIndex((f) => f.source_model_id === b[0] && f.technicalFieldName === b[1])));
  assert.notEqual(filters.filter((f) => f.technicalFieldName === 'Region')[0].displayLabel, filters.filter((f) => f.technicalFieldName === 'Region')[1].displayLabel);
});

test('one model keeps its own dashboard', () => {
  const dash = modelDashboard(A);
  assert.deepEqual([dash.dashboard_id, dash.widgets.length, dash.accepted_filters.length], ['dash_sales', 10, 3]);
});

const fields = [m('Net', { semantic_type: 'currency', label: 'Net Sales' }), m('Cost', { semantic_type: 'currency' }), m('Qty'), m('Rate', { calculation: { mode: 'AVG' } }), m('Odd', { calculation: { mode: 'NONE' } }), m('Margin', { calculation: { mode: 'FORMULA', formula: 'SUM(Net) / SUM(Cost)' } }), d('Doc', 'Document')];

test('formulas are completed and mistakes are explained', () => {
  const f = (t) => checkFormula(t, fields);
  assert.equal(f('net - cost').formula, 'SUM(Net) - SUM(Cost)');
  assert.equal(f('(Net-Cost)/Net*100').formula, '(SUM(Net) - SUM(Cost)) / SUM(Net) * 100');
  assert.equal(f('(Net-Cost)/Net*100').isPercent, true);
  assert.equal(f('Rate * 2').formula, 'AVG(Rate) * 2');
  assert.equal(f('Margin').formula, '(SUM(Net) / SUM(Cost))');
  assert.deepEqual([f('Net - Cost').additive, f('Net * 1.19').additive, f('Net / 1000').additive, f('Net / Qty').additive, f('Net + 5').additive, f('AVG(Net)').additive], [true, true, true, false, false, false]);
  for (const [t, part] of [['', 'Type a formula'], ['Net +', 'not complete'], ['(Net', 'closing bracket'], ['Net)', 'too many'], ['Net Cost', 'operator'], ['Foo + 1', 'not a field'], ['SUM(Rate)', 'AVG(Rate)'], ['Odd + 1', 'cannot be calculated'], ['Doc + 1', 'COUNT_DISTINCT'], ['POWER(Net)', 'not a function'], ['5 + 5', 'at least one field'], ['Net ; 1', 'operator'], ['Net / $', 'cannot be used']]) {
    assert.ok(f(t).error.includes(part), `${t} -> ${f(t).error}`);
  }
});

test('the format of a calculated measure follows from its fields', () => {
  const kind = (formula, format) => formulaField({ formula, format, label: 'X' }, fields).semantic_type;
  assert.deepEqual([kind('Net - Cost'), kind('Net / COUNT_DISTINCT(Doc)'), kind('Net / Cost'), kind('Net / Cost * 100'), kind('Net / Qty', 'number'), kind('Qty')], ['currency', 'currency', 'number', 'ratio', 'number', 'number']);
});

test('formulas are calculated from totals, for charts and for KPIs', () => {
  const rows = [{ Net: 100, Cost: 60, Qty: 4 }, { Net: 300, Cost: 100, Qty: 6 }];
  assert.equal(evaluateFormula(rows, '(SUM(Net) - SUM(Cost)) / SUM(Net) * 100'), 60);
  assert.equal(evaluateFormula(rows, 'ABS(SUM(Cost) - SUM(Net))'), 240);
  assert.equal(evaluateFormula(rows, 'SUM(Net) / (SUM(Cost) - 160)'), null);
  const kpi = { source_measure: 'Net', source_measures: ['Net', 'Cost', 'Qty'], aggregation: 'FORMULA', formula: '(SUM(Net) + SUM(Cost)) / SUM(Qty)' };
  assert.equal(evaluateKpiWithStatus(rows, kpi, fields[0]).value, 56);
});

test('widget filters and sorting', () => {
  assert.equal(applyWidgetFilters([{ R: 'N' }, { R: 'S' }], [{ field: 'R', values: ['S'] }, { field: 'X', values: [] }]).length, 1);
  const view = { grain: null, labels: ['B', 'A', 'C'], current: [3, 2, 1], prior: [1, 2, 3], growth: [1, 2, 3], rawValues: [1, 2, 3], bucketsCurrent: [1, 2, 3] };
  assert.deepEqual(sortChartView(view, 'name_asc').current, [2, 3, 1]);
  assert.deepEqual(sortChartView(view, 'value_asc').labels, ['C', 'A', 'B']);
  assert.equal(sortChartView({ ...view, grain: 'month' }, 'name_asc').labels[0], 'B');
});

test('edits can be applied twice, undone and redone', () => {
  const dash = { dashboard_id: 'x', source_models: ['A'], kpi_widgets: [{ widget_id: 'k1', source_model_id: 'A', kpi: { kpi_name: 'N' } }], chart_widgets: ['c1', 'c2'].map((id) => ({ widget_id: id, source_model_id: 'A', chart: { title: id, story_layer: 'primary' } })), accepted_filters: [{ filter_id: 'f1' }, { filter_id: 'f2' }] };
  let h = startHistory();
  let e = put(h.now, 'addedChartsByDash', 'x', [{ widget_id: 'n1', source_model_id: 'B', chart: { title: 'n' } }]);
  e = { ...put(e, 'chartOrderByDash', 'x', moveTo(['c1', 'c2', 'n1'], 'n1', 1)), localChartOverrides: { c1: { title: 'New', source_model_id: 'B' } } };
  e = put(put(e, 'removedKpiIdsByDash', 'x', ['k1']), 'localFilterOverridesByDash', 'x', { f2: { removed: true } });
  h = change(h, e);
  const once = applyEdits(dash, h.now);
  assert.deepEqual(once.chart_widgets.map((w) => w.widget_id), ['n1', 'c1', 'c2']);
  assert.deepEqual([once.chart_widgets[1].chart.title, once.chart_widgets[1].source_model_id, once.kpi_widgets.length, once.accepted_filters.length, once.source_models], ['New', 'B', 0, 1, ['A', 'B']]);
  assert.deepEqual(applyEdits(once, h.now), once);
  assert.equal(applyEdits(dash, undo(h).now).kpi_widgets.length, 1);
  assert.equal(applyEdits(dash, redo(undo(h)).now).kpi_widgets.length, 0);
});

test('blueprint: several models, exact bindings, no overlap, ordered steps', () => {
  const models = [{ id: 'SALES', label: 'Sales', fields: A.analysis.classified_model.fields }, { id: 'CREDIT', label: 'Credit', fields: B.analysis.classified_model.fields }];
  const kpi = (id, modelId, measure) => ({ id, title: `KPI ${id}`, modelId, measures: [measure], comparison: true, format: { kind: 'currency', currency: 'EUR' } });
  const net = { field: 'Net', label: 'Net', aggregation: 'SUM' };
  const margin = { field: 'CalculatedMeasure', label: 'Margin %', formula: '(SUM(Net) - SUM(Cost)) / SUM(Net) * 100' };
  const chart = (id, modelId, measure, dimension) => ({ id, title: `Chart ${id}`, modelId, type: 'bar_column', measures: [measure], dimensions: [dimension], span: 6, format: { kind: 'number' } });
  const input = {
    dash: { id: 'dash_combined', name: 'Board' },
    models,
    kpis: [kpi('1', 'SALES', net), kpi('2', 'SALES', margin), kpi('3', 'CREDIT', net), kpi('4', 'CREDIT', margin), kpi('5', 'CREDIT', { ...net, aggregation: 'AVG' })],
    charts: [chart('a', 'SALES', net, 'Customer'), chart('b', 'CREDIT', net, 'CUSTOMER'), chart('c', 'SALES', margin, 'Region'), chart('d', 'CREDIT', net, 'YearMonth')],
    filters: [{ id: 'f', title: 'Customer', modelId: 'SALES', field: 'Customer', controlType: 'multi_select_dropdown', selection: 'multiple', linked: { CREDIT: 'CUSTOMER' } }],
  };
  const bp = buildStoryBlueprint(input);
  assert.equal(bp.validation.ready, true, JSON.stringify(bp.validation.checks.filter((c) => c.problems.length)));
  assert.equal(bp.validation.warnings, 0);
  assert.deepEqual(bp.dataSources.map((x) => x.modelId), ['SALES', 'CREDIT']);
  assert.equal(bp.calculatedMeasures.find((c) => c.modelId === 'SALES').sacFormula, '(["SALES":Net] - ["SALES":Cost]) / ["SALES":Net] * 100');
  assert.equal(bp.kpis[1].bindings.measures[0], bp.pages[0].widgets[2].bindings.measures[0], 'the same formula is one calculated measure');
  assert.equal(bp.inputControls[0].linkedWidgets.length, 9);
  assert.equal(bp.inputControls[0].linkedWidgets.find((w) => w.id === 'b').field, 'CUSTOMER');
  assert.deepEqual(bp.steps.map((s) => s.step), bp.steps.map((_, i) => i + 1));
  const at = (action, key, v) => bp.steps.findIndex((s) => s.action === action && s.params[key] === v);
  assert.ok(at('add_model', 'modelId', 'CREDIT') < at('set_data_source', 'modelId', 'CREDIT'));
  const broken = buildStoryBlueprint({ ...input, charts: [...input.charts.slice(0, 3), chart('d', 'CREDIT', net, 'Nope')] });
  assert.equal(broken.validation.ready, false);
});
