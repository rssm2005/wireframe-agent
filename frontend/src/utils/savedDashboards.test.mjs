import test from 'node:test';
import assert from 'node:assert/strict';
import { fromSavedState, savedDashboardError, toSavedState } from './savedDashboards.js';

test('a saved dashboard comes back as it was, without actual records', () => {
  const state = JSON.parse(JSON.stringify(toSavedState({
    dashboards: [{ dashboard_id: 'd1' }],
    modelAnalyses: { A: { synthetic_rows: [1], actual_rows: ['secret'], exploratory_rows: ['secret'] }, B: { synthetic_rows: [2] } },
    selectedModelIds: ['A', 'C'],
    acceptedKpis: { A: new Set(['k1', 'k2']) },
    acceptedCharts: { A: new Set(['c1']) },
    acceptedFilters: {},
    view: { activeFilters: { f: ['x'] } },
  })));
  assert.ok(!JSON.stringify(state).includes('secret'));
  const back = fromSavedState(state);
  assert.deepEqual(back.selectedModelIds, ['A']);
  assert.deepEqual(back.modelAnalyses, { A: { synthetic_rows: [1] } });
  assert.deepEqual(back.acceptedKpis.A, new Set(['k1', 'k2']));
  assert.deepEqual(back.view, { activeFilters: { f: ['x'] } });
});

test('errors tell what to do', () => {
  assert.equal(savedDashboardError({ response: { data: { detail: 'Gone.' } } }), 'Gone.');
  assert.equal(savedDashboardError({ response: { data: { detail: [{ msg: 'Value error, Please enter a name.' }] } } }), 'Please enter a name.');
  assert.match(savedDashboardError({ response: { data: { detail: 'Not Found' } } }), /restart/);
});
