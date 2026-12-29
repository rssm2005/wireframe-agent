import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildKpiView, growth } from '../src/utils/dashboardViewModel.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// 1. Total Returns Value CY 1107.03M vs PY 340.63M must be +225.0% (unfavorable), NEVER 0.0%
const returnsGrowth = growth('Total Returns Value', 1107.03, 340.63);
assert.equal(returnsGrowth.label, '+225.0%');
assert.equal(returnsGrowth.pct, 225);
assert.equal(returnsGrowth.status, 'unfavorable');

// 2. Gross Margin Percentage uses percentage points (pp)
const gmPp = buildKpiView({
  name: 'Gross Margin Percentage',
  split: { current: [{ v: 0.4 }], prior: [{ v: 0.5 }] },
  evalFn: (rows) => rows[0]?.v ?? null,
  isPercentMetric: true,
});
assert.equal(gmPp.growth.label, '-0.1 pp');
assert.equal(gmPp.growth.unit, 'pp');
assert.equal(gmPp.growth.status, 'unfavorable');

// 3. Explicit direction override honored
const costDown = buildKpiView({
  name: 'Custom Operating Metric',
  split: { current: [{ v: 80 }], prior: [{ v: 100 }] },
  evalFn: (rows) => rows[0]?.v ?? null,
  direction: 'lower_is_better',
});
assert.equal(costDown.growth.label, '-20.0%');
assert.equal(costDown.growth.status, 'favorable');

// 4. Zero growth and missing PY
assert.equal(growth('Total Returns Value', 100, 100).label, '0.0%');
assert.equal(growth('Total Returns Value', 100, 100).status, 'neutral');
assert.equal(growth('Total Returns Value', 100, null).status, 'unavailable');

// 5. AnalyticalTable prevents header collisions
const tblSrc = fs.readFileSync(path.resolve(__dirname, '../src/components/sac/AnalyticalTable.jsx'), 'utf8');
assert.ok(tblSrc.includes("overflowX: 'auto'"));
assert.ok(tblSrc.includes("whiteSpace: 'nowrap'"));
assert.ok(tblSrc.includes('minWidth:'));

console.log('ALL KPI GROWTH & ANALYTICAL TABLE REGRESSION ASSERTIONS PASSED');
