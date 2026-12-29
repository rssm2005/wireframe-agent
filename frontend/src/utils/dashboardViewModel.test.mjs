import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  buildChartView, buildKpiView, monthOf, monthRangeLabel, resolvePeriodFields, splitCurrentPrior, timeGrain,
} from './dashboardViewModel.js';
import { evalKpiValue } from './kpiEvaluation.js';

const model = {
  fields: [
    { technical_name: 'BillingDate', role: 'time' },
    { technical_name: 'SalesOrg', role: 'dimension' },
    { technical_name: 'Net', role: 'measure' },
  ],
};
const row = (BillingDate, SalesOrg, Net, __period) => ({ BillingDate, SalesOrg, Net, Cost: Net / 2, ...(__period ? { __period } : {}) });
const rows = [
  row('20250110', 'A', 100), row('20250210', 'B', 50), row('20251210', 'A', 999),
  row('20260110', 'A', 150), row('20260215', 'B', 40),
];
const sum = (rs) => rs.reduce((a, r) => a + r.Net, 0);
const pf = resolvePeriodFields(model, rows);

test('period fields and SAP formats', () => {
  assert.deepEqual(pf, { yearField: 'BillingDate', monthField: 'BillingDate' });
  assert.equal(monthOf('20260315'), 3);
  assert.equal(monthOf('2026-11'), 11);
  assert.equal(monthOf('007'), 7);
  assert.equal(monthOf('ACME'), null);
  assert.equal(timeGrain('SalesOrg', '1000'), null);
  assert.equal(timeGrain('CalendarQuarter', '2025-Q1'), 'quarter');
});

test('prior year covers only the months the current year has', () => {
  const s = splitCurrentPrior(rows, pf);
  assert.equal(s.cyLabel, 'CY 2026');
  assert.equal(sum(s.current), 190);
  assert.equal(sum(s.prior), 150);
  assert.equal(monthRangeLabel(s, pf), 'Jan - Feb');
});

test('a picked year is compared with the year before it', () => {
  assert.equal(splitCurrentPrior(rows, pf, ['2026']).prior.length, 2);
  const old = splitCurrentPrior(rows, pf, ['2025']);
  assert.equal(sum(old.current), 1149);
  assert.equal(old.prior.length, 0);
});

test('KPI view gives growth and stays silent without a prior year', () => {
  const s = splitCurrentPrior(rows, pf);
  const k = buildKpiView({ name: 'Net', split: s, evalFn: sum });
  assert.equal(k.growth.label, '+26.7%');
  const none = buildKpiView({ name: 'Net', split: { ...s, prior: [] }, evalFn: sum });
  assert.equal(none.growth.label, '');
});

test('time charts align both years by month and keep the raw values for filtering', () => {
  const v = buildChartView({ split: splitCurrentPrior(rows, pf), dimension: 'BillingDate', aggregate: sum });
  assert.deepEqual(v.labels, ['Jan', 'Feb']);
  assert.deepEqual(v.current, [150, 40]);
  assert.deepEqual(v.prior, [100, 50]);
  assert.deepEqual(v.rawValues[0], ['20260110', '20250110']);
});

test('category charts rank by current year and report the cut', () => {
  const v = buildChartView({ split: splitCurrentPrior(rows, pf), dimension: 'SalesOrg', aggregate: sum, limit: 1 });
  assert.deepEqual(v.labels, ['A']);
  assert.equal(v.total, 2);
  assert.equal(v.growth[0].label, '+50.0%');
});

test('difference formulas subtract, and margin % divides', () => {
  const s = splitCurrentPrior(rows, pf);
  const diff = { source_measure: 'Net', source_measures: ['Net', 'Cost'], formula: 'SUM(Net) - SUM(Cost)', aggregation: 'FORMULA' };
  assert.equal(evalKpiValue(s.current, diff), 95);
  const pct = { ...diff, formula: '((SUM(Net) - SUM(Cost)) / SUM(Net)) * 100', format_hint: 'percent' };
  assert.equal(evalKpiValue(s.current, pct), 50);
});
