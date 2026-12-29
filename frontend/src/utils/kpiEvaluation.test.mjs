import test from 'node:test';
import assert from 'node:assert/strict';
import {
  evaluateFormula,
  evaluateKpiWithStatus,
  evalKpiValue,
  resolveChartSeriesAggregation,
} from './kpiEvaluation.js';

test('1. Weighted percentage vs arithmetic average: 90/100 and 10/1000 => 9.09%, NOT 45.5%', () => {
  const rows = [
    { Customer: 'A', OnTime: 90, Total: 100, OnTimePct: 90.0 },
    { Customer: 'B', OnTime: 10, Total: 1000, OnTimePct: 1.0 },
  ];

  // With numerator & denominator -> exact aggregated ratio 100 / 1100 * 100 = 9.0909%
  const ratioRes = evaluateKpiWithStatus(rows, {
    kpi_name: 'On-Time Payment Pct',
    source_measure: 'OnTimePct',
    numerator_field: 'OnTime',
    denominator_field: 'Total',
    format_hint: 'percent',
    unit: '%',
    validation_status: 'valid',
  });
  assert.equal(ratioRes.status, 'verified_ratio');
  assert.ok(Math.abs(ratioRes.value - 9.0909) < 0.01, `Expected ~9.09%, got ${ratioRes.value}`);

  // With explicit weight field -> exact weighted average 9.0909%
  const weightedRes = evaluateKpiWithStatus(rows, {
    kpi_name: 'On-Time Payment Pct',
    source_measure: 'OnTimePct',
    weight_field: 'Total',
    format_hint: 'percent',
    unit: '%',
    validation_status: 'valid',
  });
  assert.equal(weightedRes.status, 'verified_weighted_avg');
  assert.ok(Math.abs(weightedRes.value - 9.0909) < 0.01, `Expected ~9.09%, got ${weightedRes.value}`);

  // Without numerator/denominator/weight and with default SUM -> MUST report unverified (NOT 45.5% and NOT 91%)
  const unverifiedRes = evaluateKpiWithStatus(rows, {
    kpi_name: 'On-Time Payment Pct',
    source_measure: 'OnTimePct',
    aggregation: 'SUM',
    format_hint: 'percent',
    unit: '%',
    validation_status: 'valid',
  });
  assert.equal(unverifiedRes.status, 'unverified');
  assert.equal(unverifiedRes.value, null);
});

test('2. Ratio calculated from aggregated numerator and denominator formula', () => {
  const rows = [
    { GrossMargin: 300, NetRevenue: 1000 },
    { GrossMargin: 100, NetRevenue: 1000 },
  ];
  const res = evaluateKpiWithStatus(rows, {
    kpi_name: 'Gross Margin %',
    source_measure: 'GrossMargin',
    source_measures: ['GrossMargin', 'NetRevenue'],
    formula: 'SUM(GrossMargin) / SUM(NetRevenue) * 100',
    format_hint: 'percent',
    validation_status: 'valid',
  });
  assert.equal(res.status, 'verified_ratio');
  assert.equal(res.value, 20.0);
});

test('3. DSO with valid source dependencies (Receivables / CreditSales * periodDays)', () => {
  const rows = [
    { OpenAR: 50000, CreditSales: 300000 },
    { OpenAR: 100000, CreditSales: 600000 },
  ];
  const res = evaluateKpiWithStatus(rows, {
    kpi_name: 'Days Sales Outstanding',
    source_measure: 'DaysSalesOutstanding',
    source_measures: ['OpenAR', 'CreditSales'],
    formula: 'SUM(OpenAR) / SUM(CreditSales) * 90',
    validation_status: 'valid',
  });
  assert.equal(res.status, 'verified_ratio');
  // (150000 / 900000) * 90 = 15 days
  assert.ok(Math.abs(res.value - 15.0) < 0.001);
});

test('4. DSO with unknown aggregation semantics remains unverified (neither SUM nor AVG)', () => {
  const rows = [
    { DaysSalesOutstanding: 40 },
    { DaysSalesOutstanding: 80 },
  ];
  const res = evaluateKpiWithStatus(
    rows,
    {
      kpi_name: 'Days Sales Outstanding',
      source_measure: 'DaysSalesOutstanding',
      aggregation: 'SUM',
      validation_status: 'valid',
    },
    { semantic_type: 'duration', additivity: 'non_additive', aggregation: 'AVG' },
  );
  assert.equal(res.status, 'unverified');
  assert.equal(res.value, null);
});

test('5. Unverified and invalid KPI statuses remain unavailable regardless of numeric data', () => {
  const rows = [{ NetAmount: 1000 }];

  const unv = evaluateKpiWithStatus(rows, {
    kpi_name: 'Unverified KPI',
    source_measure: 'NetAmount',
    aggregation: 'SUM',
    validation_status: 'unverified',
  });
  assert.equal(unv.status, 'unverified');
  assert.equal(unv.value, null);

  const inv = evaluateKpiWithStatus(rows, {
    kpi_name: 'Invalid KPI',
    source_measure: 'NetAmount',
    aggregation: 'SUM',
    validation_status: 'invalid',
  });
  assert.equal(inv.status, 'invalid');
  assert.equal(inv.value, null);
  assert.equal(evalKpiValue(rows, { kpi_name: 'Invalid', source_measure: 'NetAmount', validation_status: 'invalid' }), null);
});

test('6. Zero denominator returns zero_denominator with null value', () => {
  const rows = [{ Num: 100, Den: 0 }];
  const res = evaluateKpiWithStatus(rows, {
    kpi_name: 'Rate',
    source_measure: 'Num',
    source_measures: ['Num', 'Den'],
    formula: 'SUM(Num) / SUM(Den) * 100',
    validation_status: 'valid',
  });
  assert.equal(res.status, 'zero_denominator');
  assert.equal(res.value, null);
});

test('7. Missing numerator or denominator returns missing_data with null value', () => {
  const rows = [{ Num: 100 }];
  const res = evaluateKpiWithStatus(rows, {
    kpi_name: 'Rate',
    source_measure: 'Num',
    source_measures: ['Num', 'MissingDen'],
    formula: 'SUM(Num) / SUM(MissingDen) * 100',
    validation_status: 'valid',
  });
  assert.equal(res.status, 'missing_data');
  assert.equal(res.value, null);
});

test('8. Primary and secondary chart aggregation respects metadata semantics', () => {
  const amtAgg = resolveChartSeriesAggregation(
    'OpenARAmount',
    { semantic_type: 'currency', additivity: 'additive', aggregation: 'SUM' },
    { aggregation: 'SUM' },
  );
  assert.equal(amtAgg.mode, 'SUM');

  const dsoAgg = resolveChartSeriesAggregation(
    'DaysSalesOutstanding',
    { semantic_type: 'duration', additivity: 'non_additive', aggregation: 'AVG' },
    { aggregation: 'SUM' },
  );
  assert.equal(dsoAgg.mode, 'UNVERIFIED');

  const docAvgAgg = resolveChartSeriesAggregation(
    'UnitPrice',
    { semantic_type: 'average', additivity: 'non_additive', aggregation: 'AVG' },
    { aggregation: 'AVG' },
  );
  assert.equal(docAvgAgg.mode, 'AVG');
});

test('9. Formula resolution nested metadata propagates into frontend evaluation', () => {
  const rows = [
    { Actual: 90, Target: 100, RatioStub: 90 },
    { Actual: 10, Target: 1000, RatioStub: 1 },
  ];
  // Verified formula_resolution with numerator/denominator -> 9.09%, NOT 45.5%
  const verified = evaluateKpiWithStatus(rows, {
    kpi_name: 'Achievement vs Target',
    source_measure: 'RatioStub',
    format_hint: 'percent',
    unit: '%',
    formula_resolution: {
      verification_status: 'verified',
      numerator_field: 'Actual',
      denominator_field: 'Target',
      formula: '(SUM(Actual) / SUM(Target)) * 100',
    },
  });
  assert.equal(verified.status, 'verified_ratio');
  assert.ok(Math.abs(verified.value - 9.0909) < 0.01);

  // Unverified formula_resolution overrides top-level valid status
  const unv = evaluateKpiWithStatus(rows, {
    kpi_name: 'DSO',
    source_measure: 'RatioStub',
    validation_status: 'valid',
    formula_resolution: {
      verification_status: 'unverified',
      rejection_reason: 'Missing explicit reporting period days',
    },
  });
  assert.equal(unv.status, 'unverified');
  assert.equal(unv.value, null);
  assert.match(unv.reason, /reporting period/i);
});

test('Formulas from the CDS view are calculated from totals, for charts and KPIs alike', () => {
  const rows = [{ A: 10, B: 100 }, { A: '30', B: 60 }];
  assert.equal(evaluateFormula(rows, 'SUM(A) / SUM(B) * 100'), 25);
  assert.equal(evaluateFormula(rows, '( ( SUM(A) ) - 2 * SUM(B) ) / -COUNT(A)'), 140);
  assert.equal(evaluateFormula(rows, 'SUM(A) / SUM(Missing)'), null);
  assert.equal(evaluateFormula([{ A: 1, B: 0 }], 'SUM(A) / SUM(B)'), null);
  const dso = { semantic_type: 'duration', additivity: 'undetermined', calculation: { mode: 'FORMULA', formula: 'SUM(A) / SUM(B) * 365' } };
  assert.equal(resolveChartSeriesAggregation('DaysSalesOutstanding', dso, { aggregation: 'SUM' }).mode, 'FORMULA');
  const kpi = { kpi_name: 'DSO', source_measure: 'DaysSalesOutstanding', source_measures: ['DaysSalesOutstanding', 'A', 'B'], formula: dso.calculation.formula };
  assert.equal(evaluateKpiWithStatus(rows, kpi, dso).value, 91.25);
});
