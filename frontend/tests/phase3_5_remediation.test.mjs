import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { evaluateComparison } from '../src/utils/comparativeAnalytics.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// 1. Revenue (higher_is_better)
const revUp = evaluateComparison('Net Sales Revenue', 120, 100);
assert.equal(revUp.status, 'favorable');
assert.equal(revUp.directionalIndicator, 'up');
assert.equal(revUp.label, '+20.0%');

const revDown = evaluateComparison('Net Sales Revenue', 80, 100);
assert.equal(revDown.status, 'unfavorable');
assert.equal(revDown.directionalIndicator, 'down');
assert.equal(revDown.label, '-20.0%');

// 2. Cost (lower_is_better) — numerical UP is unfavorable (red), DOWN is favorable (green)
const costUp = evaluateComparison('Total Cost Amount', 120, 100);
assert.equal(costUp.status, 'unfavorable');
assert.equal(costUp.directionalIndicator, 'up');
assert.equal(costUp.label, '+20.0%');

const costDown = evaluateComparison('Total Cost Amount', 85, 100);
assert.equal(costDown.status, 'favorable');
assert.equal(costDown.directionalIndicator, 'down');
assert.equal(costDown.label, '-15.0%');

// 3. Margin percentage — percentage points (pp), NOT relative %
const marginUp = evaluateComparison('Gross Margin %', 23, 20, { isPercentMetric: true });
assert.equal(marginUp.status, 'favorable');
assert.equal(marginUp.directionalIndicator, 'up');
assert.equal(marginUp.varianceUnit, 'pp');
assert.equal(marginUp.percentagePointVariance, 3);
assert.equal(marginUp.label, '+3.0 pp');

const marginDown = evaluateComparison('Gross Margin %', 18.5, 20, { isPercentMetric: true });
assert.equal(marginDown.status, 'unfavorable');
assert.equal(marginDown.directionalIndicator, 'down');
assert.equal(marginDown.label, '-1.5 pp');

// 4. Zero growth & unknown direction
const flat = evaluateComparison('Custom Metric XYZ', 100, 100);
assert.equal(flat.status, 'neutral');
assert.equal(flat.directionalIndicator, 'flat');
assert.equal(flat.label, '0.0%');

const unknownUp = evaluateComparison('Custom Metric XYZ', 110, 100);
assert.equal(unknownUp.status, 'neutral');
assert.equal(unknownUp.directionalIndicator, 'up');

// 5. Missing historical data & zero baseline
const missing = evaluateComparison('Net Revenue', 100, null);
assert.equal(missing.hasComparison, false);
assert.equal(missing.calculationStatus, 'unavailable');

const zeroBase = evaluateComparison('Net Revenue', 100, 0);
assert.equal(zeroBase.hasComparison, false);
assert.equal(zeroBase.calculationStatus, 'zero_baseline');

// 6. Toggle & simplified dashboard UI wiring checks (footer & orange badges removed)
const gdv = fs.readFileSync(path.resolve(__dirname, '../src/components/cds/GeneratedDashboardsView.jsx'), 'utf8');
assert.equal(gdv.includes('setLineageMode'), false, 'The Synthetic / Actual switch was removed from the dashboard');
assert.ok(gdv.includes('Sample data'), 'Generated figures stay labelled as sample data');
assert.equal(gdv.includes('<DashboardFooter'), false, 'DashboardFooter must not be rendered in simplified UI');
assert.equal(gdv.includes('badgeFor'), false, 'Orange guide badges must be removed');

const footer = fs.readFileSync(path.resolve(__dirname, '../src/components/sac/DashboardFooter.jsx'), 'utf8');
assert.ok(footer.includes('Groq') && footer.includes('OpenRouter') && footer.includes('Metadata Fallback'));
assert.ok(footer.includes('0 actual & 0 synthetic records sent to LLM'));

console.log('ALL PHASE 3-5 REMEDIATION ASSERTIONS PASSED');
