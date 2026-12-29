import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  resolveMeasureFormatSpec,
  formatAxisOrTooltipValue,
  buildComboOption,
} from '../src/components/sac/sacChartOptions.js';
import { buildMeasureCombo } from '../src/components/sac/comparisonChartOptions.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const gdvPath = path.resolve(__dirname, '../src/components/cds/GeneratedDashboardsView.jsx');

// 1. Verify resolveNonZeroMeasure is completely removed from GeneratedDashboardsView.jsx
const gdvSource = fs.readFileSync(gdvPath, 'utf8');
assert.equal(
  gdvSource.includes('resolveNonZeroMeasure'),
  false,
  'resolveNonZeroMeasure must be completely removed from GeneratedDashboardsView.jsx',
);
// The dashboard's combo chart must format each measure on its own axis.
const money = { kind: 'currency', currency: 'EUR', unit: '' };
const percent = { kind: 'percent', currency: 'EUR', unit: '%' };
const measureCombo = (secondFmt) => buildMeasureCombo(
  { labels: ['Jan'], current: [1200000], growth: [{}], grain: 'month' },
  { name: 'Net Sales', secondName: 'Second', second: [24.3], fmt: money, secondFmt },
);
const mixedAxes = measureCombo(percent).yAxis;
assert.equal(mixedAxes[0].axisLabel.formatter(1200000), '1.20 M');
assert.equal(mixedAxes[1].axisLabel.formatter(24.3), '24%');
assert.equal(Array.isArray(measureCombo(money).yAxis), false, 'Two measures of one unit share one axis');

// 2. Verify independent measure format resolution (currency, percent, duration, quantity, number)
const eurSpec = resolveMeasureFormatSpec('NetAmountInEUR', { semantic_type: 'currency', currency_field: 'Currency' }, {}, 'EUR');
assert.deepEqual(eurSpec, { kind: 'currency', currency: 'EUR', unit: '' });

const pctSpec = resolveMeasureFormatSpec('CreditUtilisationPct', { semantic_type: 'ratio' }, {}, 'EUR');
assert.deepEqual(pctSpec, { kind: 'percent', currency: 'EUR', unit: '%' });

const durSpec = resolveMeasureFormatSpec('DaysSalesOutstanding', { semantic_type: 'duration', unit: 'days' }, {}, 'EUR');
assert.deepEqual(durSpec, { kind: 'duration', currency: 'EUR', unit: 'days' });

const qtySpec = resolveMeasureFormatSpec('OrderQuantity', { semantic_type: 'quantity', unit: 'EA' }, {}, 'EUR');
assert.deepEqual(qtySpec, { kind: 'quantity', currency: 'EUR', unit: 'EA' });

const numSpec = resolveMeasureFormatSpec('DocumentCount', { semantic_type: 'count' }, {}, 'EUR');
assert.deepEqual(numSpec, { kind: 'number', currency: 'EUR', unit: '' });

// 3. Verify formatting helpers for Y-axis and tooltip
assert.equal(formatAxisOrTooltipValue(1250000, eurSpec, { compact: false, includeSymbol: true }), '€1.25 M');
assert.equal(formatAxisOrTooltipValue(1250000, eurSpec, { compact: true, includeSymbol: false }), '1.25 M');
assert.equal(formatAxisOrTooltipValue(42.5, pctSpec, { compact: false }), '42.5%');
assert.equal(formatAxisOrTooltipValue(42.5, pctSpec, { compact: true }), '43%');
assert.equal(formatAxisOrTooltipValue(38.4, durSpec, { compact: false }), '38.4 days');
assert.equal(formatAxisOrTooltipValue(38.4, durSpec, { compact: true }), '38 d');
assert.equal(formatAxisOrTooltipValue(1500, qtySpec, { compact: false }), '1.5 K EA');
assert.equal(formatAxisOrTooltipValue(1500, qtySpec, { compact: true }), '2 K');
assert.equal(formatAxisOrTooltipValue(null, eurSpec), '—');

// 4. Verify buildComboOption formats Y1, Y2, and tooltip independently for EUR + percent
const comboPct = buildComboOption(
  ['C1', 'C2'],
  'Overdue Amount',
  [100000, 200000],
  'Credit Utilization %',
  [65.5, 82.0],
  { currency: 'EUR', barFormat: eurSpec, lineFormat: pctSpec },
);
assert.equal(comboPct.yAxis[0].axisLabel.formatter(100000), '100.0 K');
assert.equal(comboPct.yAxis[1].axisLabel.formatter(65.5), '66%');
const pctTooltip = comboPct.tooltip.formatter([
  { axisValue: 'C1', seriesIndex: 0, seriesName: 'Overdue Amount', value: 100000, marker: '• ' },
  { axisValue: 'C1', seriesIndex: 1, seriesName: 'Credit Utilization %', value: 65.5, marker: '◦ ' },
]);
assert.ok(pctTooltip.includes('€100.0 K'), `Expected €100.0 K in tooltip, got: ${pctTooltip}`);
assert.ok(pctTooltip.includes('65.5%'), `Expected 65.5% in tooltip, got: ${pctTooltip}`);

// 5. Verify buildComboOption formats Y2 and tooltip independently for EUR + duration (days)
const comboDur = buildComboOption(
  ['C1'],
  'Open Receivables',
  [50000],
  'DSO',
  [45.2],
  { currency: 'EUR', barFormat: eurSpec, lineFormat: durSpec },
);
assert.equal(comboDur.yAxis[1].axisLabel.formatter(45.2), '45 d');
const durTooltip = comboDur.tooltip.formatter([
  { axisValue: 'C1', seriesIndex: 0, seriesName: 'Open Receivables', value: 50000, marker: '• ' },
  { axisValue: 'C1', seriesIndex: 1, seriesName: 'DSO', value: 45.2, marker: '◦ ' },
]);
assert.ok(durTooltip.includes('45.2 days'), `Expected 45.2 days in tooltip, got: ${durTooltip}`);

// 6. Verify backward compatibility with legacy { currency, lineIsPercent } caller options
const legacyCombo = buildComboOption(['Q1'], 'Revenue', [12000], 'Margin %', [24.3], {
  currency: 'USD',
  lineIsPercent: true,
});
assert.equal(legacyCombo.yAxis[1].axisLabel.formatter(24.3), '24%');
const legacyTooltip = legacyCombo.tooltip.formatter([
  { axisValue: 'Q1', seriesIndex: 0, seriesName: 'Revenue', value: 12000, marker: '• ' },
  { axisValue: 'Q1', seriesIndex: 1, seriesName: 'Margin %', value: 24.3, marker: '◦ ' },
]);
assert.ok(legacyTooltip.includes('$12.0 K'), `Expected $12.0 K in tooltip, got: ${legacyTooltip}`);
assert.ok(legacyTooltip.includes('24.3%'), `Expected 24.3% in tooltip, got: ${legacyTooltip}`);

console.log('ALL PHASE A BUSINESS CORRECTNESS ASSERTIONS PASSED');
