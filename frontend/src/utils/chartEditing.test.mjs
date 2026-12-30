import test from 'node:test';
import assert from 'node:assert/strict';
import { CHART_TYPES, chartTypeHint, completeChart, titleForFields } from './chartTypes.js';
import { heatRamp, paletteFrom, withDataLabels } from './chartLook.js';
import { bridgeColor, buildHeatMap, buildScatter } from '../components/sac/analysisChartOptions.js';
import { DONUT_COLORS } from '../components/sac/comparisonChartOptions.js';
import { resolveChartSeriesAggregation } from './kpiEvaluation.js';

const rows = [
  { Region: 'North', Channel: 'Shop', BillingDate: '20260105', Same: 'x' },
  { Region: 'South', Channel: 'Web', BillingDate: '20260205', Same: 'x' },
  { Region: 'West', Channel: 'Web', BillingDate: '20260305', Same: 'x' },
];
const dimensions = ['Same', 'Region', 'Channel', 'BillingDate'].map((technical_name) => ({ technical_name }));
const measures = [
  { technical_name: 'Sales', label: 'Sales', calculation: { mode: 'SUM' } },
  { technical_name: 'Margin', label: 'Margin', calculation: { mode: 'FORMULA' } },
  { technical_name: 'Cost', label: 'Cost', calculation: { mode: 'SUM' } },
];
const fields = { rows, dimensions, measures };

test('a chart type brings the fields it needs', () => {
  const chart = { measure: 'Sales', dimensions: ['Region'] };
  assert.deepEqual(completeChart({ ...chart, chart_type: 'heat_map' }, fields).dimensions, ['Region', 'BillingDate']);
  assert.deepEqual(completeChart({ ...chart, chart_type: 'stacked_bar_column' }, fields).dimensions, ['Region', 'Channel']);
  assert.equal(completeChart({ ...chart, chart_type: 'scatterplot' }, fields).secondary_measure, 'Margin');
  assert.equal(completeChart({ ...chart, chart_type: 'bullet' }, fields).secondary_measure, null, 'no made-up target');
  assert.deepEqual(completeChart({ ...chart, dimensions: ['BillingDate'], chart_type: 'waterfall' }, fields).dimensions, ['Region']);
  assert.deepEqual(completeChart({ ...chart, dimensions: ['Region', 'Same'], chart_type: 'heat_map' }, fields).dimensions, ['Region', 'Same'], 'the user\'s choice stays');
});

test('switching to a simpler type drops the extra field, and the title names what is shown', () => {
  assert.deepEqual(completeChart({ chart_type: 'bar_column', measure: 'Sales', dimensions: ['Region', 'Channel'] }, fields).dimensions, ['Region']);
  const model = { fields: [{ technical_name: 'NetSales', label: 'Net Sales Revenue' }, { technical_name: 'CustomerName', label: 'Customer Name' }, { technical_name: 'BillingDate', label: 'Billing Date' }] };
  assert.equal(titleForFields({ measure: 'NetSales', dimensions: ['CustomerName', 'BillingDate'] }, model), 'Net Sales by Customer and Month');
  assert.equal(titleForFields({ measure: 'NetSales', dimensions: ['CustomerName'] }, model), 'Net Sales by Customer');
});

test('a type that cannot be drawn says why', () => {
  assert.match(chartTypeHint({ chart_type: 'waterfall', measure: 'Margin', dimensions: ['Region'] }, fields), /added up/);
  assert.match(chartTypeHint({ chart_type: 'bullet', measure: 'Sales', dimensions: ['Region'] }, fields), /target/);
  assert.equal(chartTypeHint({ chart_type: 'bar_column', measure: 'Margin', dimensions: ['Region'] }, fields), '');
  assert.equal(CHART_TYPES.length, 13);
});

test('a chosen colour reaches slices, heat map, bridge and points', () => {
  const colors = paletteFrom('#0D9488');
  assert.equal(colors[0], '#0D9488');
  assert.equal(new Set(colors).size, DONUT_COLORS.length);
  assert.ok(!colors.includes('#0E9AA7'), 'a look-alike makes way');
  assert.equal(paletteFrom(null), DONUT_COLORS);
  const ramp = heatRamp('#16865B');
  assert.equal(ramp[3], '#16865B');
  const view = { rows: ['a'], cols: ['x', 'y'], colView: {}, cells: [[{ value: 1 }, { value: 9 }]] };
  assert.equal(buildHeatMap(view, { colors: ramp }).visualMap.pieces.at(-1).color, ramp[4]);
  assert.equal(bridgeColor({ kind: 'current' }, '#16865B'), '#16865B');
  assert.notEqual(bridgeColor({ kind: 'change', status: 'unfavorable' }, '#16865B'), '#16865B', 'a fall stays red');
  assert.equal(buildScatter({ labels: [], current: [] }, { second: [], color: '#16865B' }).series[0].itemStyle.color, '#16865B');
});

test('data labels can be shown and hidden', () => {
  const option = { yAxis: {}, series: [{ type: 'bar', label: { show: true } }, { type: 'line' }] };
  assert.equal(withDataLabels(option, undefined), option);
  assert.deepEqual(withDataLabels(option, false).series.map((s) => s.label.show), [false, false]);
  assert.deepEqual(withDataLabels(option, true).series.map((s) => s.label.show), [true, true]);
});

test('only a total can be aggregated differently, and only when the user chose it', () => {
  const chosen = { aggregation: 'AVG', aggregation_chosen: true };
  assert.equal(resolveChartSeriesAggregation('Sales', measures[0], chosen).mode, 'AVG');
  assert.equal(resolveChartSeriesAggregation('Sales', measures[0], { aggregation: 'AVG' }).mode, 'SUM');
  assert.equal(resolveChartSeriesAggregation('Margin', measures[1], chosen).mode, 'FORMULA');
});
