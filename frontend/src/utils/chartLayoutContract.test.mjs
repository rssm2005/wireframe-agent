import test from 'node:test';
import assert from 'node:assert/strict';
import { buildRankedComparison, stableColors } from '../components/sac/comparisonChartOptions.js';
import { scaleFor, scaleOption } from './chartScale.js';
import { growthArrowGeometry } from './growthLine.js';
import { resolveChartSeriesAggregation } from './kpiEvaluation.js';
import { inPeriod, monthlyGrowth, yearMonthOf, splitCurrentPrior } from './dashboardViewModel.js';
import { groupAnalyticalChartsByStoryLayer, supportingColumns } from './chartLayoutContract.js';

test('Explicit story_layer grouping handles unexpected Gemini order accurately', () => {
  const input = [
    { id: 's1', chart_type: 'donut', story_layer: 'supporting' },
    { id: 'p1', chart_type: 'line', story_layer: 'primary' },
    { id: 's2', chart_type: 'bar_column', story_layer: 'supporting' },
    { id: 'p2', chart_type: 'combination_column_line', story_layer: 'primary' },
    { id: 's3', chart_type: 'scatterplot', story_layer: 'supporting' },
  ];
  const res = groupAnalyticalChartsByStoryLayer(input);
  assert.deepEqual(res.primaryCharts.map((c) => c.id), ['p1', 'p2']);
  assert.deepEqual(res.supportingCharts.map((c) => c.id), ['s1', 's2', 's3']);
  assert.equal(res.diagnostics.isComplete, true);
  assert.equal(res.diagnostics.message, null);
});

test('Any number of charts is a complete set', () => {
  for (const n of [1, 3, 4, 5, 6]) {
    const items = Array.from({ length: n }, (_, i) => ({ id: i, chart_type: 'bar_column', story_layer: i < 2 ? 'primary' : 'supporting' }));
    const res = groupAnalyticalChartsByStoryLayer(items);
    assert.equal(res.primaryCharts.length + res.supportingCharts.length, n);
    assert.equal(res.diagnostics.message, null);
  }
  assert.deepEqual([1, 2, 3, 4, 5].map(supportingColumns), [1, 2, 3, 2, 3]);
});

test('Tables and scorecards are left out and reported', () => {
  const res = groupAnalyticalChartsByStoryLayer([
    { id: 'p1', chart_type: 'line', story_layer: 'primary' },
    { id: 't1', chart_type: 'table', story_layer: 'supporting' },
    { id: 't2', chart_type: 'scorecard', story_layer: 'supporting' },
  ]);
  assert.equal(res.primaryCharts.length, 1);
  assert.equal(res.diagnostics.excludedNonChartCount, 2);
  assert.ok(res.diagnostics.message.startsWith('2 table'));
});

test('Extra primary charts and hand-added charts stay visible in the supporting rows', () => {
  const res = groupAnalyticalChartsByStoryLayer([
    { id: 'p1', chart_type: 'line', story_layer: 'primary' },
    { id: 'p2', chart_type: 'bar_column', story_layer: 'primary' },
    { id: 'p3', chart_type: 'area', story_layer: 'primary' },
    { id: 'u1', chart_type: 'donut' },
    { id: 's1', chart_type: 'bar_column', story_layer: 'supporting' },
  ]);
  assert.deepEqual(res.primaryCharts.map((c) => c.id), ['p1', 'p2']);
  assert.deepEqual(res.supportingCharts.map((c) => c.id), ['p3', 'u1', 's1']);
});

test('A donut slice keeps its colour when a filter changes the order', () => {
  const order = ['Distributors', 'Online Shop', 'Direct Sales'];
  const palette = ['blue', 'teal', 'violet'];
  assert.deepEqual(stableColors(order, order, palette), palette);
  assert.deepEqual(stableColors(['Online Shop', 'Distributors'], order, palette), ['teal', 'blue']);
  assert.equal(new Set(stableColors(['a', 'd', 'Other (2)'], ['a', 'b', 'c', 'd'], palette)).size, 3);
});

test('Ranked charts share bar thickness, start position and longest bar length', () => {
  const fmt = { kind: 'number', unit: '' };
  const make = (current, prior, wide) => buildRankedComparison(
    { labels: current.map((_, i) => `Item ${i}`), current, prior, hasPrior: true, growth: current.map(() => ({ label: '+1.0%', status: 'favorable' })) },
    { cyLabel: 'CY', pyLabel: 'PY', fmt, wide },
  );
  const a = make([809, 658], [700, 640], false);
  const b = make([69800, 3300], [71000, 3000], true);
  assert.equal(a.grid.left, b.grid.left);
  assert.deepEqual([...a.series, ...b.series].map((s) => s.barWidth), Array(4).fill(a.series[0].barWidth));
  assert.ok(Math.abs(809 / a.xAxis.max - 71000 / b.xAxis.max) < 1e-9);
});

test('Chart content grows with the window and is never shrunk', () => {
  assert.deepEqual(scaleFor(900, 450), { mark: 1, text: 1 });
  assert.deepEqual(scaleFor(2800, 1400), { mark: 2, text: 1.5 });
  const big = scaleOption({ grid: { left: 100 }, title: { left: 'center' }, series: [{ barWidth: 10, data: [10], label: { fontSize: 10 } }] }, { mark: 2, text: 1.5 });
  assert.deepEqual(big, { grid: { left: 150 }, title: { left: 'center' }, series: [{ barWidth: 20, data: [10], label: { fontSize: 15 } }] });
});

test('Growth arrow follows the growth, whatever the last months did', () => {
  for (const history of [[1, 9, 2, 8], [9, 1], [5, 5, 5], [3], []]) {
    assert.ok(growthArrowGeometry(history, 1).rise >= 7, `rises for ${history}`);
    assert.ok(growthArrowGeometry(history, -1).rise <= -7, `falls for ${history}`);
    assert.equal(growthArrowGeometry(history, 0).rise, 0);
  }
});

test('Picking the prior year compares it with the earlier year', () => {
  const rows = [{ Date: '20250110', __period: 'CY' }, { Date: '20240110', __period: 'PY' }, { Date: '20230110', __period: 'PPY' }];
  const s = splitCurrentPrior(rows, { yearField: 'Date', monthField: 'Date' }, ['2024']);
  assert.deepEqual([s.cyLabel, s.pyLabel, s.current.length, s.prior.length], ['CY 2024', 'PY 2023', 1, 1]);
});

test('Picking one month keeps the same month of the prior year for the growth', () => {
  const dec26 = (d) => d.slice(0, 6) === '202612';
  assert.deepEqual(['202612', '202512', '202412', '202611', '20251231', '2025-12-05', ''].map((v) => inPeriod(v, dec26)), [true, true, false, false, true, true, false]);
});

test('A days measure is averaged when the CDS view declares AVG, and refused otherwise', () => {
  const dso = { semantic_type: 'duration', additivity: 'non_additive', aggregation: 'AVG' };
  assert.equal(resolveChartSeriesAggregation('DaysSalesOutstanding', { ...dso, annotations: { 'Aggregation.default': '#AVG' } }).mode, 'AVG');
  assert.equal(resolveChartSeriesAggregation('DaysSalesOutstanding', dso).mode, 'UNVERIFIED');
});

test('Dates and fiscal periods are read as months', () => {
  const got = ['20250315', '2025-03', '202503', '2025003', '03.2025', '003.2025', '2025-03-15', '1010', '2025', '202513'].map(yearMonthOf);
  assert.deepEqual(got, [...Array(7).fill('202503'), null, null, null]);
});

test('The KPI arrow is shaped by monthly growth, not by the season', () => {
  const row = (d, v) => ({ Date: d, v });
  const split = { fields: { monthField: 'Date' }, prior: [row('20240110', 10), row('20240210', 100)], current: [row('20250110', 12), row('20250210', 90)] };
  assert.deepEqual(monthlyGrowth(split, (set) => set.reduce((a, r) => a + r.v, 0)), [0.2, -0.1]);
});
