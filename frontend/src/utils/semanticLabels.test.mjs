import test from 'node:test';
import assert from 'node:assert/strict';
import {
  resolveFieldDisplayLabel,
  formatSapPeriodLabel,
  resolveChartExecutionStatus,
} from './semanticLabels.js';

test('resolveFieldDisplayLabel follows CDS description -> label -> mapping -> humanize priority', () => {
  assert.equal(
    resolveFieldDisplayLabel('ActualCollectedAmount', { description: 'Actual Collections', label: 'Collected Amt' }),
    'Actual Collections',
  );
  assert.equal(
    resolveFieldDisplayLabel('CollectionTargetAmount', { label: 'Collection Target' }),
    'Collection Target',
  );
  assert.equal(
    resolveFieldDisplayLabel('ActualCollectedAmount', null),
    'Actual Collections',
  );
  assert.equal(
    resolveFieldDisplayLabel('CustomNetOrderValue', null),
    'Custom Net Order Value',
  );
});

test('formatSapPeriodLabel converts compact YYYYMM and YYYYMMDD without mutating unknown codes', () => {
  assert.equal(formatSapPeriodLabel('202401', 'YearMonth'), 'Jan 2024');
  assert.equal(formatSapPeriodLabel('202404', 'CalendarYearMonth'), 'Apr 2024');
  assert.equal(formatSapPeriodLabel('2024-07', 'YearMonth'), 'Jul 2024');
  assert.equal(formatSapPeriodLabel('20240115', 'BillingDate'), '15 Jan 2024');
  assert.equal(formatSapPeriodLabel('03', 'Month'), 'Mar');
  // Never fabricate descriptions for unknown categorical codes
  assert.equal(formatSapPeriodLabel('B0', 'CreditRiskClass'), 'B0');
  assert.equal(formatSapPeriodLabel('B1', 'DaysLateBand'), 'B1');
});

test('resolveChartExecutionStatus distinguishes all execution failure modes', () => {
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 100, filteredRows: 20, measure: 'NetAmount' }).status,
    'ready',
  );
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 100, filteredRows: 0, measure: 'NetAmount' }).status,
    'filter_no_match',
  );
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 0, filteredRows: 0, measure: 'NetAmount' }).status,
    'insufficient_data',
  );
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 100, filteredRows: 20, measure: 'BadField', measureExists: false }).status,
    'missing_measure',
  );
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 100, filteredRows: 20, measure: 'NetAmount', dimension: 'BadDim', dimensionExists: false }).status,
    'missing_dimension',
  );
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 100, filteredRows: 20, measure: 'DaysSalesOutstanding', primaryAggMode: 'UNVERIFIED' }).status,
    'unsupported_aggregation',
  );
  assert.equal(
    resolveChartExecutionStatus({ totalModelRows: 100, filteredRows: 20, measure: 'NetAmount', error: 'Boom' }).status,
    'execution_error',
  );
});
