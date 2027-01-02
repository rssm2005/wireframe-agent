/** ECharts options for heat map, waterfall, stacked, scatter and bullet charts, in the style of comparisonChartOptions. */
import {
  BAR, CY_COLOR, FONT, FS, GREY, INK, NAME_CHARS, NAME_WIDTH, PY_COLOR, STATUS_COLORS,
  bar, categoryAxis, columnChars, fitsUnderColumns, growthColor, label, num, plotGrid, slimColumns, timeAxis, tipRow, tooltipBox, valueAxis, wrapLabel,
} from './comparisonChartOptions.js';

// One hue from light to dark: more is darker.
export const HEAT_COLORS = ['#E3EEF9', '#A9CBEB', '#5B9BD5', '#1264B8', '#0B3F78'];
const NEUTRAL_CHANGE = '#7C8FA8';
const withCurrency = (v, fmt, currency) => `${num(v, fmt)}${fmt?.kind === 'currency' && currency ? ` ${currency}` : ''}`;
const heading = (name) => `<div style="font-weight:700">${name}</div>`;
const namesLeft = (names) => ({ ...categoryAxis(names, { formatter: (v) => wrapLabel(v, NAME_CHARS), lineHeight: 12, margin: 8 }), inverse: true });

/** Colour of one heat map cell and of the text on it; also used for the PowerPoint export. */
const isDark = (hex) => [0.2126, 0.7152, 0.0722].reduce((a, w, i) => a + w * (parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16) / 255) ** 2.2, 0) < 0.36;

export function heatStyle(value, min, max, colors = HEAT_COLORS) {
  const share = max > min ? (value - min) / (max - min) : 0.5;
  const at = Math.min(colors.length - 1, Math.floor(share * colors.length));
  return { color: colors[at], ink: isDark(colors[at]) ? '#FFFFFF' : INK };
}

/** `growthOf(value, prior)` gives the growth shown when pointing at a cell. */
export function buildHeatMap(view, { cyLabel, pyLabel, fmt, currency, growthOf, wide = false, colors = HEAT_COLORS }) {
  const values = view.cells.flat().map((c) => c.value).filter((v) => v !== null);
  const [min, max] = [Math.min(...values), Math.max(...values)];
  const months = view.colView.grain === 'month';
  const readable = view.cols.length <= (wide ? 13 : 7);
  const data = view.cells.flatMap((row, y) => row.map((c, x) => {
    if (c.value === null) return [x, y, '-'];
    return { value: [x, y, c.value], label: { color: heatStyle(c.value, min, max, colors).ink } };
  }));
  return {
    tooltip: {
      ...tooltipBox,
      trigger: 'item',
      formatter: ({ value: [x, y] }) => {
        const c = view.cells[y][x];
        const g = growthOf(c.value, c.prior);
        return `${heading(`${view.rows[y]} · ${view.cols[x]}`)}${tipRow(cyLabel, c.value === null ? 'No data' : withCurrency(c.value, fmt, currency))}`
          + `${c.prior === null ? '' : tipRow(pyLabel, withCurrency(c.prior, fmt, currency))}${g?.label ? tipRow('vs prior year', g.label, growthColor(g)) : ''}`;
      },
    },
    grid: { left: NAME_WIDTH, right: 8, top: 4, bottom: months ? 22 : 34, containLabel: false },
    xAxis: {
      ...(months ? timeAxis(view.cols) : categoryAxis(view.cols, { formatter: (v) => wrapLabel(v, Math.max(8, Math.floor((wide ? 58 : 32) / view.cols.length))), lineHeight: 13 })),
      axisLine: { show: false },
    },
    yAxis: { ...namesLeft(view.rows), axisLine: { show: false } },
    series: [{
      type: 'heatmap', data, cursor: 'pointer',
      label: { show: readable, fontSize: FS, fontWeight: 600, fontFamily: FONT, formatter: (p) => (p.value[2] === '-' ? '' : num(p.value[2], fmt)) },
      // Smaller text in narrow cells, so neighbouring values never run into each other.
      labelLayout: ({ rect, labelRect }) => (labelRect.width > rect.width - 6 ? { fontSize: Math.max(7.5, (FS * (rect.width - 6)) / labelRect.width) } : {}),
      itemStyle: { borderColor: '#FFFFFF', borderWidth: 2, borderRadius: 3 },
      emphasis: { itemStyle: { borderColor: '#0F2747', borderWidth: 1.5 } },
    }],
    // The same bands as heatStyle.
    visualMap: {
      show: false, type: 'piecewise', dimension: 2, outOfRange: { color: '#F6F8FB' },
      pieces: max > min
        ? colors.map((color, i) => ({ gte: min + ((max - min) * i) / colors.length, ...(i < colors.length - 1 ? { lt: min + ((max - min) * (i + 1)) / colors.length } : {}), color }))
        : [{ gte: min, color: heatStyle(min, min, max, colors).color }],
    },
  };
}

// Steps keep green and red, which mean up and down; a chosen colour applies to the current year.
export const bridgeColor = (s, color = CY_COLOR) => (
  s.kind === 'current' ? color : s.kind === 'prior' ? PY_COLOR : STATUS_COLORS[s.status] || (s.change ? NEUTRAL_CHANGE : GREY)
);
export const bridgeLabel = (s, fmt) => (s.kind === 'change' ? `${s.change > 0 ? '+' : ''}${num(s.change, fmt)}` : num(s.to, fmt));

export function buildWaterfall(view, { fmt, currency, wide = false, text = 1, color = CY_COLOR, labels = true }) {
  const { steps, start } = view;
  // Drawn from both ends, so steps below zero work as well.
  const ends = steps.map((s) => (s.kind === 'change' ? [s.from, s.to] : [start, s.to]));
  const chars = Math.max(6, Math.floor((wide ? 78 : 38) / steps.length));
  return {
    tooltip: {
      ...tooltipBox,
      trigger: 'item',
      formatter: ({ dataIndex }) => {
        const s = steps[dataIndex];
        return s.kind === 'change'
          ? `${heading(s.label)}${tipRow('Change', bridgeLabel(s, fmt), bridgeColor(s))}${tipRow('Total after it', withCurrency(s.to, fmt, currency))}`
          : `${heading(s.label)}${tipRow('Total', withCurrency(s.to, fmt, currency))}`;
      },
    },
    grid: { ...plotGrid, top: 22 },
    xAxis: categoryAxis(view.labels, { formatter: (v) => wrapLabel(v, chars), lineHeight: 13 }),
    yAxis: valueAxis(fmt, { scale: true, ...(start > 0 ? { min: start } : {}) }),
    series: [{
      type: 'custom',
      cursor: 'pointer',
      encode: { x: 0, y: [1, 2] },
      data: ends.map(([a, b], i) => [i, a, b]),
      renderItem: (_, api) => {
        const i = api.value(0);
        const [x, a] = api.coord([i, ends[i][0]]);
        const b = api.coord([i, ends[i][1]])[1];
        const slot = api.size([1, 0])[0];
        const width = Math.min(slot * 0.62, 46 * text);
        const top = Math.min(a, b);
        const next = i < steps.length - 1 ? [{
          type: 'line', silent: true,
          shape: { x1: x + width / 2, y1: b, x2: x + slot - width / 2, y2: b },
          style: { stroke: '#9FB0C4', lineWidth: 1, lineDash: [3, 3] },
        }] : [];
        return {
          type: 'group',
          children: [
            { type: 'rect', shape: { x: x - width / 2, y: top, width, height: Math.max(2, Math.abs(a - b)), r: 2 }, style: { fill: bridgeColor(steps[i], color) } },
            ...next,
            ...(labels ? [{
              type: 'text', silent: true,
              style: {
                text: bridgeLabel(steps[i], fmt), x, y: top - 4, textAlign: 'center', textVerticalAlign: 'bottom',
                font: `600 ${FS * text}px ${FONT}`, fill: steps[i].kind === 'change' ? bridgeColor(steps[i]) : INK,
              },
            }] : []),
          ],
        };
      },
    }],
  };
}

/** Legend for the bridge: what the colours mean, and where a cut scale starts. */
export function bridgeLegend(view, fmt) {
  const has = (status) => view.steps.some((s) => s.kind === 'change' && s.status === status);
  return [
    ...(has('favorable') ? [{ name: 'Increase', color: STATUS_COLORS.favorable }] : []),
    ...(has('unfavorable') ? [{ name: 'Decrease', color: STATUS_COLORS.unfavorable }] : []),
    ...(view.start > 0 ? [{ name: `Scale from ${num(view.start, fmt)}` }] : []),
  ];
}

/** Parts of each month or category: stacked columns, stacked bars when names are long, or stacked areas. */
export function buildStacked(view, { fmt, currency, wide = false, area = false }) {
  const flat = !view.grain && !fitsUnderColumns(view.labels, wide);
  const names = view.grain ? { ...timeAxis(view.labels), boundaryGap: !area } : flat ? namesLeft(view.labels)
    : categoryAxis(view.labels, { formatter: (v) => wrapLabel(v, columnChars(view.labels.length, wide)), lineHeight: 14 });
  const values = valueAxis(fmt);
  const last = view.series.length - 1;
  return {
    tooltip: {
      ...tooltipBox,
      trigger: 'axis',
      axisPointer: { type: area ? 'line' : 'shadow' },
      formatter: (params) => {
        const i = params[0]?.dataIndex;
        const rows = params.filter((p) => Number.isFinite(p.value)).map((p) => tipRow(`${p.marker}${p.seriesName}`, num(p.value, fmt)));
        return `${heading(view.labels[i])}${rows.join('')}${tipRow('Total', withCurrency(view.current[i], fmt, currency))}`;
      },
    },
    grid: flat ? { left: NAME_WIDTH, right: 14, top: 4, bottom: 22, containLabel: false } : { ...plotGrid, top: 12 },
    xAxis: flat ? values : names,
    yAxis: flat ? names : values,
    series: view.series.map((s, i) => (area ? {
      name: s.name, type: 'line', stack: 'total', data: s.values.map((v) => v ?? 0), symbol: 'none', cursor: 'pointer',
      lineStyle: { width: 1.5, color: s.color }, itemStyle: { color: s.color }, areaStyle: { color: s.color, opacity: 0.75 },
    } : bar(s.name, s.values, s.color, {
      stack: 'total', ...(flat ? { barWidth: BAR * 1.6 } : slimColumns(view, wide)),
      itemStyle: { color: s.color, borderColor: '#FFFFFF', borderWidth: 1, borderRadius: i < last ? 0 : flat ? [0, 3, 3, 0] : [4, 4, 0, 0] },
    }))),
  };
}

/** Each category as a point: the first measure to the right, the second one up. */
export function buildScatter(view, { name, secondName, second, fmt, secondFmt, currency, color = CY_COLOR }) {
  const axis = (axisFmt, title, extra) => valueAxis(axisFmt, {
    scale: true, name: title, nameLocation: 'middle', nameTextStyle: { ...label, color: GREY, fontWeight: 600 }, ...extra,
  });
  return {
    tooltip: {
      ...tooltipBox,
      trigger: 'item',
      formatter: (p) => `${heading(p.name)}${tipRow(name, withCurrency(p.value[0], fmt, currency))}${tipRow(secondName, withCurrency(p.value[1], secondFmt, currency))}`,
    },
    grid: { left: 26, right: 30, top: 14, bottom: 20, containLabel: true },
    xAxis: axis(fmt, name, { nameGap: 24, boundaryGap: ['12%', '12%'] }),
    yAxis: axis(secondFmt, secondName, { nameGap: 48, boundaryGap: ['5%', '30%'] }),
    series: [{
      type: 'scatter', symbolSize: 13, cursor: 'pointer',
      data: view.labels.map((n, i) => ({ name: n, value: [view.current[i], second[i]] })),
      itemStyle: { color, opacity: 0.85, borderColor: '#FFFFFF', borderWidth: 1.5 },
      label: { show: true, position: 'top', distance: 4, fontSize: FS, fontFamily: FONT, color: INK, formatter: (p) => wrapLabel(p.name, 18) },
      labelLayout: { hideOverlap: true },
    }],
  };
}

const TARGET_COLOR = '#0F2747';
/** Share of the target that was reached, e.g. "92.4%". */
export const achieved = (value, target) => (target ? `${((value / target) * 100).toFixed(1)}%` : '–');

/** Actual as a bar, its target as a mark across it, the share reached on the right. */
export function buildBullet(view, { name, secondName, second, fmt, currency, color = CY_COLOR }) {
  const largest = Math.max(...view.current.map((v) => v ?? 0), ...second.map((v) => v ?? 0));
  return {
    tooltip: {
      ...tooltipBox,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: ([{ dataIndex: i }]) => `${heading(view.labels[i])}${tipRow(name, withCurrency(view.current[i], fmt, currency))}`
        + `${tipRow(secondName, withCurrency(second[i], fmt, currency))}${tipRow('Reached', achieved(view.current[i], second[i]))}`,
    },
    grid: { left: NAME_WIDTH, right: 54, top: 2, bottom: 2, containLabel: false },
    xAxis: { type: 'value', show: false, ...(largest > 0 ? { max: largest * 1.06 } : {}) },
    yAxis: [namesLeft(view.labels), {
      type: 'category', inverse: true, position: 'right', data: view.labels.map((_, i) => i), axisLine: { show: false }, axisTick: { show: false },
      axisLabel: { ...label, interval: 0, fontWeight: 600, align: 'right', margin: 52, formatter: (i) => achieved(view.current[i], second[i]) },
    }],
    series: [
      bar(name, view.current, color, { barWidth: BAR * 1.4, itemStyle: { color, borderRadius: [0, 3, 3, 0] } }),
      { name: secondName, type: 'scatter', symbol: 'rect', symbolSize: [3, 26], data: second, itemStyle: { color: TARGET_COLOR }, z: 6 },
    ],
  };
}

export const bulletLegend = (name, secondName, color = CY_COLOR) => [{ name, color }, { name: secondName, color: TARGET_COLOR }];
