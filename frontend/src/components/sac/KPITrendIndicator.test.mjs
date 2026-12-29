import test from 'node:test';
import assert from 'node:assert/strict';
import { evaluateComparison, resolveKpiComparisonAndHistory } from '../../utils/comparativeAnalytics.js';
import { computeSparklineGeometry } from '../../utils/sparklineGeometry.js';

function assertInsideViewBox(geom) {
  const { width, height, pts, chevronCoords } = geom;
  assert.equal(width, 76);
  assert.equal(height, 34);
  for (const p of pts) {
    assert.ok(p.x >= 0 && p.x <= width, `Line X coord ${p.x} out of viewBox [0, ${width}]`);
    assert.ok(p.y >= 0 && p.y <= height, `Line Y coord ${p.y} out of viewBox [0, ${height}]`);
  }
  assert.ok(chevronCoords, 'Expected chevronCoords when arrow is rendered');
  for (const x of [chevronCoords.arm1X, chevronCoords.endX, chevronCoords.arm2X]) {
    assert.ok(x >= 1.5 && x <= width - 1.5, `Arrow X coord ${x} out of viewBox [0, ${width}]`);
  }
  for (const y of [chevronCoords.arm1Y, chevronCoords.endY, chevronCoords.arm2Y]) {
    assert.ok(y >= 1.5 && y <= height - 1.5, `Arrow Y coord ${y} out of viewBox [0, ${height}]`);
  }
}

test('A. Positive growth with downward-sloping final historical segment -> green, upward arrow', () => {
  const cmp = evaluateComparison('Open Accounts Receivable', 147.5, 129.0);
  const geom = computeSparklineGeometry([100.0, 150.0, 120.0], 'favourable', cmp.directionalIndicator, cmp.color);
  assert.equal(cmp.label, '+14.3%');
  assert.equal(cmp.color, '#16865B');
  assert.equal(geom.strokeColor, '#16865B');
  assert.equal(geom.arrowDir, 'up');
  assert.ok(geom.chevronCoords.arm1Y > geom.chevronCoords.endY);
  assert.ok(geom.chevronCoords.arm2Y > geom.chevronCoords.endY);
  assertInsideViewBox(geom);
});

test('B. Negative growth with upward-sloping final historical segment -> red, downward arrow', () => {
  const cmp = evaluateComparison('Overdue Receivables Amount', 688.8, 707.7);
  const geom = computeSparklineGeometry([150.0, 100.0, 130.0], 'unfavourable', cmp.directionalIndicator, cmp.color);
  assert.equal(cmp.label, '-2.7%');
  assert.equal(cmp.color, '#D14352');
  assert.equal(geom.strokeColor, '#D14352');
  assert.equal(geom.arrowDir, 'down');
  assert.ok(geom.chevronCoords.arm1Y < geom.chevronCoords.endY);
  assert.ok(geom.chevronCoords.arm2Y < geom.chevronCoords.endY);
  assertInsideViewBox(geom);
});

test('C. Positive growth with upward-sloping final historical segment -> green, upward arrow', () => {
  const cmp = evaluateComparison('Revenue', 120.0, 100.0);
  const geom = computeSparklineGeometry([100.0, 110.0, 120.0], 'favourable', cmp.directionalIndicator, cmp.color);
  assert.equal(cmp.color, '#16865B');
  assert.equal(geom.strokeColor, '#16865B');
  assert.equal(geom.arrowDir, 'up');
  assertInsideViewBox(geom);
});

test('D. Negative growth with downward-sloping final historical segment -> red, downward arrow', () => {
  const cmp = evaluateComparison('Sales', 90.0, 100.0);
  const geom = computeSparklineGeometry([120.0, 110.0, 90.0], 'unfavourable', cmp.directionalIndicator, cmp.color);
  assert.equal(cmp.color, '#D14352');
  assert.equal(geom.strokeColor, '#D14352');
  assert.equal(geom.arrowDir, 'down');
  assertInsideViewBox(geom);
});

test('E. Zero growth -> neutral grey and horizontal arrow', () => {
  const cmp = evaluateComparison('Equal Metric', 100.0, 100.0);
  const geom = computeSparklineGeometry([95.0, 105.0, 100.0], 'neutral', cmp.directionalIndicator, cmp.color);
  assert.equal(cmp.label, '0.0%');
  assert.equal(cmp.color, '#64748B');
  assert.equal(geom.strokeColor, '#64748B');
  assert.equal(geom.arrowDir, 'right');
  assert.ok(geom.chevronCoords.arm1X < geom.chevronCoords.endX);
  assert.ok(geom.chevronCoords.arm2X < geom.chevronCoords.endX);
  assertInsideViewBox(geom);
});

test('F. Zero PY -> safely handled without NaN or Infinity', () => {
  const cmp = evaluateComparison('Zero PY', 100.0, 0);
  assert.equal(cmp.hasComparison, false);
  assert.equal(cmp.calculationStatus, 'zero_baseline');
  assert.equal(cmp.delta, null);
  assert.equal(cmp.label, '');
  assert.equal(cmp.directionalIndicator, 'none');
});

test('G. Missing PY -> unavailable comparison, no directional arrow', () => {
  const cmp = evaluateComparison('Missing PY', 100.0, null);
  const geom = computeSparklineGeometry([90.0, 100.0], 'neutral', cmp.directionalIndicator, cmp.color);
  assert.equal(cmp.hasComparison, false);
  assert.equal(geom.arrowDir, 'none');
  assert.equal(geom.chevronPoints, null);
});

test('H. Missing historical observations -> null sparkline (no fabricated points)', () => {
  assert.equal(computeSparklineGeometry([], 'favourable', 'up', '#16865B'), null);
  assert.equal(computeSparklineGeometry([100.0], 'favourable', 'up', '#16865B'), null);
  assert.equal(computeSparklineGeometry(null, 'neutral', 'flat', '#64748B'), null);
});

test('I. Very large and very small values compute exact percentage and colors', () => {
  const lg = evaluateComparison('Large', 1_000_000_000.0, 800_000_000.0);
  assert.equal(lg.label, '+25.0%');
  assert.equal(lg.color, '#16865B');
  assert.equal(lg.directionalIndicator, 'up');

  const sm = evaluateComparison('Small', 0.004, 0.005);
  assert.equal(sm.label, '-20.0%');
  assert.equal(sm.color, '#D14352');
  assert.equal(sm.directionalIndicator, 'down');
});

test('J. Shared resolveKpiComparisonAndHistory supports 4-tier time dims consistently for all dashboard paths', () => {
  const rows = [
    { PostingDate: '2025-01-15', Amount: 129.0 },
    { PostingDate: '2026-01-15', Amount: 150.0 },
    { PostingDate: '2026-02-15', Amount: -2.5 }, // CY total = 147.5 while final historical point is -2.5 (downward!)
  ];
  const res = resolveKpiComparisonAndHistory({
    rows,
    kpiName: 'Open Accounts Receivable',
    evalFn: (rSet) => rSet.reduce((acc, r) => acc + r.Amount, 0),
    fmtFn: (v) => v.toFixed(1),
    sem: { d: { dateDim: { technical_name: 'PostingDate' } } },
    classifiedModel: { time_dimensions: [{ technical_name: 'PostingDate', is_hidden: false }] },
  });
  assert.equal(res.displayVal, 147.5);
  assert.equal(res.cmpLabel, 'PY 129.0');
  assert.equal(res.statusObj.formattedVariance, '+14.3%');
  assert.equal(res.statusObj.color, '#16865B');
  assert.equal(res.statusObj.trendDirection, 'increasing');
  assert.deepEqual(res.hist, [129.0, 150.0, -2.5]);

  const geom = computeSparklineGeometry(
    res.hist,
    res.statusObj.performanceStatus,
    res.statusObj.trendDirection,
    res.statusObj.color,
  );
  assert.equal(geom.arrowDir, 'up');
  assert.equal(geom.strokeColor, '#16865B');
  assertInsideViewBox(geom);
});
