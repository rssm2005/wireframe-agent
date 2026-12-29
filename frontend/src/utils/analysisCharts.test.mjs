import test from 'node:test';
import assert from 'node:assert/strict';
import { buildBridgeView, buildMatrixView, buildStackView } from './dashboardViewModel.js';
import { achieved, bridgeColor, buildHeatMap, buildWaterfall, heatStyle } from '../components/sac/analysisChartOptions.js';

const row = (year, month, region, channel, amount) => ({ year, month, region, channel, amount });
const current = [
  row('2026', '202601', 'North', 'Shop', 100), row('2026', '202602', 'North', 'Online', 60),
  row('2026', '202601', 'South', 'Shop', 40), row('2026', '202602', 'East', 'Partner', 20),
];
const prior = [row('2025', '202501', 'North', 'Shop', 90), row('2025', '202501', 'South', 'Shop', 70), row('2025', '202501', 'West', 'Shop', 10)];
const split = { current, prior, cyLabel: 'CY 2026', pyLabel: 'PY 2025' };
const aggregate = (rows) => rows.reduce((a, r) => a + r.amount, 0);

test('the bridge leads from the prior year total to the current one', () => {
  const { steps, hasPrior } = buildBridgeView({ split, dimension: 'region', aggregate, name: 'Net Sales' });
  assert.ok(hasPrior);
  assert.deepEqual([steps[0].to, steps.at(-1).to], [170, 220]);
  const changes = steps.slice(1, -1);
  assert.equal(changes.reduce((a, s) => a + s.change, 0), 50);
  // A member that only existed last year is a loss, not left out.
  assert.equal(changes.find((s) => s.label === 'West').change, -10);
  steps.slice(1, -1).forEach((s, i) => assert.equal(s.from, steps[i].to));
  assert.equal(changes.at(-1).to, 220);
});

test('small members of the bridge are summed up, so it still adds up', () => {
  const { steps } = buildBridgeView({ split, dimension: 'region', aggregate, name: 'Net Sales', limit: 2 });
  assert.equal(steps.at(-2).label, 'Other (2)');
  assert.equal(steps.at(-2).to, 220);
});

test('rising costs are unfavourable in the bridge, rising sales are not', () => {
  const status = (name) => buildBridgeView({ split, dimension: 'region', aggregate, name }).steps.find((s) => s.label === 'North').status;
  assert.equal(status('Net Sales'), 'favorable');
  assert.equal(status('Cost of Goods Sold'), 'unfavorable');
  assert.notEqual(bridgeColor({ kind: 'change', change: 1, status: 'favorable' }), bridgeColor({ kind: 'change', change: 1, status: 'unfavorable' }));
});

test('without a prior year the members build up the total from zero', () => {
  const { steps, start } = buildBridgeView({ split: { ...split, prior: [] }, dimension: 'region', aggregate });
  assert.deepEqual([steps[0].from, steps.at(-1).to, start], [0, 220, 0]);
});

test('heat map cells keep the value of their own row and column', () => {
  const m = buildMatrixView({ split, rowDim: 'region', colDim: 'channel', aggregate });
  const cell = (r, c) => m.cells[m.rows.indexOf(r)][m.cols.indexOf(c)];
  assert.deepEqual(cell('North', 'Shop'), { value: 100, prior: 90 });
  assert.equal(cell('South', 'Online').value, null);
  const option = buildHeatMap({ ...m, colView: m.colView }, { growthOf: () => null });
  assert.equal(option.series[0].data.length, m.rows.length * m.cols.length);
  assert.notEqual(heatStyle(0, 0, 10).color, heatStyle(10, 0, 10).color);
});

test('stack parts add up to the column, small ones go to Other', () => {
  const s = buildStackView({ split, dimension: 'region', stackBy: 'channel', aggregate, parts: 1 });
  assert.deepEqual(s.series.map((x) => x.name), ['Shop', 'Other']);
  s.labels.forEach((_, i) => assert.equal(s.series.reduce((a, x) => a + (x.values[i] ?? 0), 0), s.current[i] ?? 0));
});

test('the waterfall axis starts where the note says', () => {
  const big = { ...split, current: [row('2026', '202601', 'A', 'x', 1030)], prior: [row('2025', '202501', 'A', 'x', 1000)] };
  const view = buildBridgeView({ split: big, dimension: 'region', aggregate, name: 'Net Sales' });
  assert.ok(view.start > 0 && view.start < 1000);
  assert.equal(buildWaterfall(view, {}).yAxis.min, view.start);
  assert.equal(achieved(50, 200), '25.0%');
  assert.equal(achieved(50, 0), '–');
});
