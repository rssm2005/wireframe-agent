/** ECharts options for current year vs prior year charts. Legends are drawn by the card, not the chart. */
import { formatAxisOrTooltipValue } from './sacChartOptions.js';

// One colour per meaning on every chart: blue is this year, slate is last year, amber is a second measure.
export const CY_COLOR = '#1264B8';
export const PY_COLOR = '#A9B8CB';
export const SECOND_COLOR = '#D9822B';
// Checked for colour-blind separation between neighbours; the list beside the donut names each slice.
export const DONUT_COLORS = ['#1264B8', '#0E9AA7', '#7A5BC4', '#D9822B', '#4F9BE0', '#5E8C3A'];

/** One colour per shown name, fixed by its place in `order`; a taken colour moves on to the next free one. */
export function stableColors(names, order, palette = DONUT_COLORS) {
  const used = new Set();
  const out = {};
  [...names].sort((a, b) => (order.indexOf(a) + 1 || Infinity) - (order.indexOf(b) + 1 || Infinity)).forEach((n) => {
    const at = order.indexOf(n);
    let i = at < 0 ? palette.length - 1 : at % palette.length;
    for (let k = 0; used.has(i) && k < palette.length; k += 1) i = (i + 1) % palette.length;
    used.add(i);
    out[n] = palette[i];
  });
  return names.map((n) => out[n]);
}

export const PY_LINE = '#7C8FA8';
export const FONT = "'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif";
export const INK = '#1F2D3D';
export const GREY = '#64748B';
export const STATUS_COLORS = { favorable: '#16865B', unfavorable: '#C93545' };

// One text size and one bar thickness on every chart, so the cards read as one page.
export const FS = 11;
export const BAR = 11; // horizontal bars
export const COLUMN = 24; // columns
export const NAME_WIDTH = 136; // names left of horizontal bars; equal on all cards so the bars line up
export const NAME_CHARS = 21;

export const label = { color: INK, fontSize: FS, fontFamily: FONT };
const axisLine = { lineStyle: { color: '#D5DEE8' } };
export const growthColor = (g) => STATUS_COLORS[g?.status] || GREY;
export const num = (v, fmt) => formatAxisOrTooltipValue(v, fmt, { compact: false, includeSymbol: false });

/** Break a name into at most two lines of `n` characters; only longer names are cut. */
export function wrapLabel(value, n) {
  const words = String(value ?? '').trim().split(/\s+/);
  const lines = [''];
  words.forEach((w) => {
    const cur = lines[lines.length - 1];
    if (!cur) lines[lines.length - 1] = w;
    else if (cur.length + 1 + w.length <= n) lines[lines.length - 1] = `${cur} ${w}`;
    else lines.push(w);
  });
  const two = lines.length > 2 ? [lines[0], lines.slice(1).join(' ')] : lines;
  return two.map((l) => (l.length > n + 3 ? `${l.slice(0, n + 2)}…` : l)).join('\n');
}

/** Characters per line under each column: wide = card in the top row. */
export const columnChars = (count, wide) => Math.max(8, Math.floor((wide ? 84 : 52) / count));

/** True when every name fits under a column without being cut. */
export function fitsUnderColumns(labels, wide = false) {
  const n = columnChars(labels.length, wide);
  return labels.length <= 4 && labels.every((l) => !wrapLabel(l, n).includes('…'));
}

export const tooltipBox = {
  confine: true,
  backgroundColor: '#FFFFFF',
  borderColor: '#DCE4EE',
  borderWidth: 1,
  padding: [10, 14],
  textStyle: { color: INK, fontSize: 12, fontFamily: FONT },
  extraCssText: 'box-shadow: 0 8px 24px rgba(16,45,79,0.16); border-radius: 8px;',
};

export const tipRow = (name, value, color = INK) => (
  `<div style="display:flex;justify-content:space-between;gap:18px;margin-top:4px"><span>${name}</span><strong style="color:${color};font-variant-numeric:tabular-nums">${value}</strong></div>`
);

const tooltip = (view, formats, currency = '') => ({
  ...tooltipBox,
  trigger: 'axis',
  axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(18,100,184,0.06)' } },
  formatter: (params) => {
    const list = [params].flat();
    const i = list[0]?.dataIndex;
    const rows = list
      .filter((p) => p.value !== null && p.value !== undefined && p.value !== '-')
      .map((p) => {
        const fmt = formats[p.seriesName];
        return tipRow(`${p.marker}${p.seriesName}`, `${num(p.value, fmt)}${fmt.kind === 'currency' && currency ? ` ${currency}` : ''}`);
      });
    const g = view.growth[i];
    if (g?.label) rows.push(tipRow('<span style="color:#64748B">vs prior year</span>', g.label, growthColor(g)));
    return `<div style="font-weight:700">${view.labels[i]}</div>${rows.join('')}`;
  },
});

export const valueAxis = (fmt, extra = {}) => ({
  type: 'value',
  splitNumber: 4,
  axisLabel: { ...label, color: GREY, formatter: (v) => formatAxisOrTooltipValue(v, fmt, { compact: true, includeSymbol: false }) },
  splitLine: { lineStyle: { color: '#EDF1F6' } },
  axisLine: { show: false },
  axisTick: { show: false },
  ...extra,
});

export const categoryAxis = (labels, axisLabel = {}) => ({
  type: 'category', data: labels, axisTick: { show: false }, axisLine, axisLabel: { ...label, interval: 0, ...axisLabel },
});

// Many labels (weeks, single days) are thinned out rather than turned on their side.
export const timeAxis = (labels) => categoryAxis(labels, labels.length > 13 ? { interval: 'auto', hideOverlap: true } : {});

export const bar = (name, data, color, extra = {}) => ({
  // Fixed thickness; only a chart with very many columns may use thinner ones.
  name, data, type: 'bar', [data.length > 13 ? 'barMaxWidth' : 'barWidth']: COLUMN, barGap: '8%', cursor: 'pointer',
  itemStyle: { color, borderRadius: [4, 4, 0, 0] }, emphasis: { itemStyle: { opacity: 0.86 } }, ...extra,
});

const line = (name, data, color, extra = {}) => ({
  name, data, type: 'line', symbol: 'circle', symbolSize: 7, connectNulls: false, z: 5,
  lineStyle: { width: 2.2, color, shadowColor: '#FFFFFF', shadowBlur: 2 },
  itemStyle: { color, borderColor: '#FFFFFF', borderWidth: 1.5 }, ...extra,
});

/** Twelve months in a third-width card need thinner columns to stay apart. */
export const slimColumns = (view, wide) => (!wide && view.labels.length > 8 && view.labels.length <= 13 ? { barWidth: 15 } : {});

const topLabel = (fmt) => ({
  show: true, position: 'top', distance: 4, fontSize: FS, fontWeight: 600, fontFamily: FONT, color: INK,
  formatter: (p) => num(p.value, fmt),
});

export const plotGrid = { left: 4, right: 10, top: 20, bottom: 2, containLabel: true };

/** Months or quarters on the x axis. style: 'column_line' (CY columns, PY line) | 'line' | 'column'. */
export function buildTrendComparison(view, { cyLabel, pyLabel, fmt, currency, style = 'column_line', color = CY_COLOR, area = false, wide = true }) {
  const slim = slimColumns(view, wide);
  const few = view.labels.length <= 5 && style !== 'line';
  const current = style === 'line'
    ? line(cyLabel, view.current, color, { lineStyle: { width: 2.8, color } })
    : bar(cyLabel, view.current, color, { ...slim, ...(few ? { label: topLabel(fmt) } : {}) });
  if (area) current.areaStyle = { color, opacity: 0.12 };
  const series = [current];
  if (view.hasPrior) {
    if (style === 'column') {
      // Twelve months side by side need half the width per year.
      const half = view.labels.length > 6 ? { barWidth: wide ? COLUMN / 2 : 9 } : {};
      Object.assign(current, half);
      series.unshift(bar(pyLabel, view.prior, PY_COLOR, half));
    }
    else series.push(line(pyLabel, view.prior, PY_LINE, style === 'line' ? { z: 2, lineStyle: { width: 2, color: PY_LINE, type: 'dashed' } } : {}));
  }
  return {
    tooltip: tooltip(view, { [cyLabel]: fmt, [pyLabel]: fmt }, currency),
    grid: plotGrid,
    xAxis: { ...timeAxis(view.labels), boundaryGap: style !== 'line' },
    yAxis: valueAxis(fmt),
    series,
  };
}

/** True when both measures can share one axis. */
export const sameUnit = (a, b) => a?.kind === b?.kind && (a?.unit || '') === (b?.unit || '');

/** Two measures of the current year. pair: 'line' = columns and a line | 'side' = two columns | 'stack'. */
export function buildMeasureCombo(view, { name, secondName, second, fmt, secondFmt, currency, color = CY_COLOR, wide = false, pair = 'line' }) {
  const sameScale = sameUnit(fmt, secondFmt);
  const columns = sameScale && pair !== 'line';
  const stack = columns && pair === 'stack' ? { stack: 'total' } : {};
  const half = columns && pair === 'side' && view.labels.length > 6 ? { barWidth: wide ? COLUMN / 2 : 9 } : slimColumns(view, wide);
  const names = view.grain ? timeAxis(view.labels) : categoryAxis(view.labels, { formatter: (v) => wrapLabel(v, columnChars(view.labels.length, wide)), lineHeight: 14 });
  return {
    tooltip: tooltip(view, { [name]: fmt, [secondName]: secondFmt }, currency),
    grid: plotGrid,
    xAxis: names,
    yAxis: sameScale ? valueAxis(fmt) : [valueAxis(fmt), valueAxis(secondFmt, { splitLine: { show: false } })],
    series: [
      bar(name, view.current, color, { ...stack, ...half }),
      columns ? bar(secondName, second, SECOND_COLOR, { ...stack, ...half }) : line(secondName, second, SECOND_COLOR, sameScale ? {} : { yAxisIndex: 1 }),
    ],
  };
}

/** Up to four categories as grouped columns with the growth under each name. */
export function buildColumnComparison(view, { cyLabel, pyLabel, fmt, currency, color = CY_COLOR, wide = false }) {
  const count = view.labels.length;
  const series = [bar(cyLabel, view.current, color, { label: topLabel(fmt) })];
  if (view.hasPrior) series.unshift(bar(pyLabel, view.prior, PY_COLOR));
  const chars = columnChars(count, wide);
  const tone = (g) => ({ favorable: 'up', unfavorable: 'down' }[g?.status] || 'flat');
  const rich = { fontWeight: 600, fontSize: FS, fontFamily: FONT, lineHeight: 15 };
  return {
    tooltip: tooltip(view, { [cyLabel]: fmt, [pyLabel]: fmt }, currency),
    grid: plotGrid,
    xAxis: categoryAxis(view.labels, {
      lineHeight: 14,
      margin: 6,
      formatter: (v, i) => {
        const g = view.growth[i];
        return g?.label ? `${wrapLabel(v, chars)}\n{${tone(g)}|${g.label}}` : wrapLabel(v, chars);
      },
      rich: {
        up: { ...rich, color: STATUS_COLORS.favorable },
        down: { ...rich, color: STATUS_COLORS.unfavorable },
        flat: { ...rich, color: GREY },
      },
    }),
    yAxis: valueAxis(fmt, { show: false }),
    series,
  };
}

/**
 * Ranked horizontal bars with the growth in a column on the right. Names, bars and growth start at
 * the same place on every card, and the largest bar always fills the same share of the card.
 */
export function buildRankedComparison(view, { cyLabel, pyLabel, fmt, currency, color = CY_COLOR }) {
  const itemStyle = (c) => ({ color: c, borderRadius: [0, 3, 3, 0] });
  const size = { barWidth: BAR, barGap: '8%' };
  const series = [bar(cyLabel, view.current, color, {
    ...size,
    itemStyle: itemStyle(color),
    label: { show: true, position: 'right', fontSize: FS, fontWeight: 600, fontFamily: FONT, color: INK, formatter: (p) => num(p.value, fmt) },
  })];
  if (view.hasPrior) series.push(bar(pyLabel, view.prior, PY_COLOR, { ...size, itemStyle: itemStyle(PY_COLOR) }));
  const largest = Math.max(...view.current, ...(view.hasPrior ? view.prior : []).map((v) => v ?? 0));
  const names = { ...categoryAxis(view.labels, { formatter: (v) => wrapLabel(v, NAME_CHARS), lineHeight: 12, margin: 8 }), inverse: true };
  const growthAxis = {
    type: 'category', inverse: true, position: 'right', data: view.labels.map((_, i) => i),
    axisLine: { show: false }, axisTick: { show: false },
    axisLabel: {
      interval: 0, fontSize: FS, fontWeight: 600, fontFamily: FONT, align: 'right', margin: 52,
      color: (_, i) => growthColor(view.growth[i]),
      formatter: (i) => view.growth[Number(i)]?.label || '–',
    },
  };
  return {
    tooltip: tooltip(view, { [cyLabel]: fmt, [pyLabel]: fmt }, currency),
    grid: { left: NAME_WIDTH, right: 54, top: 2, bottom: 2, containLabel: false },
    // The room after the largest bar holds its value.
    xAxis: { type: 'value', show: false, ...(largest > 0 ? { max: largest * 1.28 } : {}) },
    yAxis: view.hasPrior ? [names, growthAxis] : [names],
    series,
  };
}

/** Donut (or pie) without legend: the card lists share and growth beside it. */
export function buildShareDonut(slices, totalText, fmt, currency = '', pie = false) {
  return {
    tooltip: {
      ...tooltipBox,
      trigger: 'item',
      formatter: (p) => `<div style="font-weight:700">${p.name}</div>${tipRow('Value', `${num(p.value, fmt)}${fmt.kind === 'currency' && currency ? ` ${currency}` : ''}`)}${tipRow('Share', `${p.percent}%`)}`,
    },
    title: pie ? undefined : {
      text: totalText, subtext: 'Total', left: 'center', top: 'center', itemGap: 1,
      textStyle: { color: INK, fontSize: 16, fontWeight: 700, fontFamily: FONT },
      subtextStyle: { color: GREY, fontSize: FS, fontFamily: FONT },
    },
    series: [{
      type: 'pie', radius: [pie ? 0 : '62%', '92%'], center: ['50%', '50%'], label: { show: false }, labelLine: { show: false }, cursor: 'pointer',
      emphasis: { scaleSize: 3 },
      itemStyle: { borderColor: '#FFFFFF', borderWidth: 2, borderRadius: pie ? 0 : 3 },
      data: slices.map((s) => ({ name: s.name, value: s.value, itemStyle: { color: s.color } })),
    }],
  };
}

/** Legend entries shown in the card header, in reading order. */
export function legendFor(kind, view, { cyLabel, pyLabel, style, name, secondName, color = CY_COLOR, pair = 'line', fmt, secondFmt }) {
  if (kind === 'combo') return [{ name, color }, { name: secondName, color: SECOND_COLOR, line: pair === 'line' || !sameUnit(fmt, secondFmt) }];
  const current = { name: cyLabel, color, line: kind === 'trend' && style === 'line' };
  if (!view.hasPrior) return [current];
  const asLine = kind === 'trend' && style !== 'column';
  return [current, { name: pyLabel, color: asLine ? PY_LINE : PY_COLOR, line: asLine }];
}
