import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveKpiPerformanceStatus, semanticTone, KPI_STATUS_COLORS } from './sacDashboardMapper.js';

test('Positive favourable KPIs return green + up', () => {
  const gm = resolveKpiPerformanceStatus(1.0, 'higher');
  assert.equal(gm.tone, 'positive');
  assert.equal(gm.color, '#16865B');
  assert.equal(gm.direction, 'up');
  assert.equal(gm.trendDirection, 'increasing');
  assert.equal(gm.performanceStatus, 'favourable');

  const orders = resolveKpiPerformanceStatus(57.1, 'higher');
  assert.equal(orders.tone, 'positive');
  assert.equal(orders.color, KPI_STATUS_COLORS.positive);
  assert.equal(orders.direction, 'up');
  assert.equal(semanticTone(57.1, 'higher'), 'positive');
});

test('Negative unfavourable KPIs return red + down', () => {
  const rev = resolveKpiPerformanceStatus(-6.5, 'higher');
  assert.equal(rev.tone, 'negative');
  assert.equal(rev.color, '#D14352');
  assert.equal(rev.direction, 'down');
  assert.equal(rev.trendDirection, 'decreasing');
  assert.equal(rev.performanceStatus, 'unfavourable');

  const gross = resolveKpiPerformanceStatus(-7.5, 'higher');
  assert.equal(gross.tone, 'negative');
  assert.equal(gross.color, KPI_STATUS_COLORS.negative);
  assert.equal(gross.direction, 'down');
  assert.equal(semanticTone(-7.5, 'higher'), 'negative');
});

test('Returns and costs follow the same colour rule: up is green, down is red', () => {
  const up = resolveKpiPerformanceStatus(6.5, 'lower');
  assert.deepEqual([up.tone, up.color, up.direction], ['positive', '#16865B', 'up']);
  const down = resolveKpiPerformanceStatus(-6.5, 'lower');
  assert.deepEqual([down.tone, down.color, down.direction], ['negative', '#D14352', 'down']);
});

test('Neutral, zero, insignificant, and missing KPIs return muted blue-grey', () => {
  for (const val of [0, 0.0005, -0.0005, null, undefined, '', NaN]) {
    const res = resolveKpiPerformanceStatus(val, 'higher');
    assert.equal(res.tone, 'neutral');
    assert.equal(res.color, '#64748B');
  }
});
