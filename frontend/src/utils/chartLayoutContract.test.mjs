import test from 'node:test';
import assert from 'node:assert/strict';
import { stableColors } from '../components/sac/comparisonChartOptions.js';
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
