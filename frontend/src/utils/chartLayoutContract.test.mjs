import test from 'node:test';
import assert from 'node:assert/strict';
import { groupAnalyticalChartsByStoryLayer } from './chartLayoutContract.js';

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

test('Excludes table, scorecard, and reconciliation_table widgets and reports shortfall diagnostic', () => {
  const input = [
    { id: 'p1', chart_type: 'line', story_layer: 'primary' },
    { id: 'p2', chart_type: 'bar_column', story_layer: 'primary' },
    { id: 's1', chart_type: 'donut', story_layer: 'supporting' },
    { id: 's2', chart_type: 'waterfall', story_layer: 'supporting' },
    { id: 't1', chart_type: 'table', story_layer: 'supporting' },
    { id: 't2', chart_type: 'scorecard', story_layer: 'supporting' },
    { id: 't3', chart_type: 'reconciliation_table', story_layer: 'supporting' },
  ];
  const res = groupAnalyticalChartsByStoryLayer(input);
  assert.equal(res.primaryCharts.length, 2);
  assert.equal(res.supportingCharts.length, 2);
  assert.equal(res.diagnostics.excludedNonChartCount, 3);
  assert.equal(res.diagnostics.isComplete, false);
  assert.ok(res.diagnostics.message.includes('4/5'));
});

test('Missing story_layer items are NOT silently reclassified and overflow is capped at 2+3', () => {
  const input = [
    { id: 'p1', chart_type: 'line', story_layer: 'primary' },
    { id: 'p2', chart_type: 'bar_column', story_layer: 'primary' },
    { id: 'p3', chart_type: 'area', story_layer: 'primary' },
    { id: 'u1', chart_type: 'donut' },
    { id: 's1', chart_type: 'bar_column', story_layer: 'supporting' },
  ];
  const res = groupAnalyticalChartsByStoryLayer(input);
  assert.deepEqual(res.primaryCharts.map((c) => c.id), ['p1', 'p2']);
  assert.deepEqual(res.supportingCharts.map((c) => c.id), ['s1']);
  assert.equal(res.diagnostics.unassignedCount, 1);
  assert.equal(res.diagnostics.overflowCount, 1);
  assert.equal(res.diagnostics.isComplete, false);
});
