/** ECharts options for current year vs prior year charts, elevated for enterprise readability. */
import { formatAxisOrTooltipValue } from './sacChartOptions.js';

export const CY_COLOR = '#1769B0';
export const PY_COLOR = '#93C5F2';
export const LINE_COLOR = '#1E3A5F';
export const DONUT_COLORS = ['#12345A', '#1769B0', '#2788D8', '#66A9DF', '#93C5F2', '#CBE2F7'];
const UP = '#16865B';
const DOWN = '#D14352';
const FONT = "'Inter', 'IBM Plex Sans', system-ui, -apple-system, sans-serif";
const GREY = '#64748B';

const label = { color: '#334155', fontSize: 10.5, fontFamily: FONT, fontWeight: 500 };
const splitLine = { lineStyle: { color: '#E8F0F8', type: 'dashed' } };
const axisLine = { lineStyle: { color: '#CBD5E1', width: 1 } };
const short = (v, n) => {
  const s = String(v ?? '').trim();
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
};
const growthColor = (g) => (g?.pct > 0 ? UP : g?.pct < 0 ? DOWN : GREY);

const legend = (names) => ({
  top: 0,
  left: 'center',
  itemWidth: 12,
  itemHeight: 8,
  itemGap: 16,
  data: names,
  textStyle: { fontSize: 10.5, fontWeight: 500, color: '#334155', fontFamily: FONT },
});

const tooltip = (view, fmt, trigger = 'axis') => ({
  trigger,
  confine: true,
  axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(23,105,176,0.06)' } },
  backgroundColor: '#FFFFFF',
  borderColor: '#DCE6F1',
  borderWidth: 1,
  padding: [10, 14],
  textStyle: { color: '#172B45', fontSize: 11.5, fontFamily: FONT },
  extraCssText: 'border-left: 3px solid #1769B0; box-shadow: 0 10px 26px rgba(16,45,79,0.14); border-radius: 6px;',
  formatter: (params) => {
    const list = Array.isArray(params) ? params : [params];
    const i = list[0]?.dataIndex;
    const g = view.growth[i];
    const header = `<div style="font-weight:700;color:#12345A;margin-bottom:6px;padding-bottom:4px;border-bottom:1px solid #E8F0F8">${view.labels[i]}</div>`;
    const lines = list
      .filter((p) => p.value !== null && p.value !== undefined && p.value !== '-')
      .map((p) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:16px;margin:2px 0"><span>${p.marker}${p.seriesName}</span><strong style="font-variant-numeric:tabular-nums;color:#102D4F">${formatAxisOrTooltipValue(p.value, fmt)}</strong></div>`);
    if (g?.label) {
      lines.push(`<div style="display:flex;justify-content:space-between;align-items:center;gap:16px;margin-top:5px;padding-top:4px;border-top:1px dashed #E2E8F0;font-size:11px"><span style="color:#64748B">YoY Growth</span><strong style="color:${growthColor(g)};font-variant-numeric:tabular-nums">${g.label}</strong></div>`);
    }
    return header + lines.join('');
  },
});

const valueAxis = (fmt) => ({
  type: 'value',
  axisLabel: { ...label, color: GREY, fontWeight: 400, formatter: (v) => formatAxisOrTooltipValue(v, fmt, { compact: true, includeSymbol: false }) },
  splitLine,
  axisLine: { show: false },
  axisTick: { show: false },
});

const bar = (name, data, color, extra = {}) => ({
  name,
  data,
  type: 'bar',
  barMaxWidth: 26,
  barGap: '8%',
  barCategoryGap: '34%',
  itemStyle: { color, borderRadius: [3, 3, 0, 0] },
  emphasis: { itemStyle: { shadowBlur: 8, shadowColor: 'rgba(23,105,176,0.22)' } },
  cursor: 'pointer',
  ...extra,
});

const line = (name, data, color) => ({
  name,
  data,
  type: 'line',
  symbol: 'circle',
  symbolSize: 6.5,
  connectNulls: false,
  emphasis: { scale: 1.45 },
  lineStyle: { width: 2.4, color },
  itemStyle: { color, borderColor: '#FFFFFF', borderWidth: 1.5 },
});

/** Months or quarters on the x axis. style: 'column_line' (CY columns, PY line) | 'line' | 'column'. */
export function buildTrendComparison(view, { cyLabel, pyLabel, fmt, style = 'column_line', color = CY_COLOR, area = false }) {
  const current = style === 'line' ? line(cyLabel, view.current, color) : bar(cyLabel, view.current, color, { barMaxWidth: 32 });
  if (area) current.areaStyle = { opacity: 0.14, color };
  const series = [current];
  if (view.hasPrior) {
    if (style === 'column') series.unshift(bar(pyLabel, view.prior, PY_COLOR));
    else series.push(line(pyLabel, view.prior, style === 'line' ? '#64748B' : LINE_COLOR));
  }
  const many = view.labels.length > 8;
  return {
    tooltip: tooltip(view, fmt),
    legend: legend(series.map((s) => s.name)),
    grid: { left: 10, right: 16, top: 32, bottom: many ? 12 : 6, containLabel: true },
    xAxis: {
      type: 'category',
      data: view.labels,
      axisLabel: { ...label, interval: many ? 'auto' : 0, hideOverlap: many, rotate: many ? 24 : 0 },
      axisTick: { show: false },
      axisLine,
      boundaryGap: style !== 'line',
    },
    yAxis: valueAxis(fmt),
    series,
  };
}

/** Categories as grouped columns with wrapped labels, clean data labels (<=6 cats), and YoY % below. */
export function buildColumnComparison(view, { cyLabel, pyLabel, fmt, color = CY_COLOR }) {
  const count = view.labels.length;
  const maxLabelLen = Math.max(0, ...view.labels.map((l) => String(l ?? '').length));
  const needsRotate = count > 4 && maxLabelLen > 10;
  const showTopLabel = count <= 5;
  const topLabel = {
    show: showTopLabel,
    position: 'top',
    distance: 4,
    fontSize: 9.5,
    fontWeight: 600,
    fontFamily: FONT,
    color: '#1E293B',
    formatter: (p) => formatAxisOrTooltipValue(p.value, fmt, { compact: true, includeSymbol: false }),
  };
  const series = [bar(cyLabel, view.current, color, { label: topLabel })];
  if (view.hasPrior) series.unshift(bar(pyLabel, view.prior, PY_COLOR));
  const maxChars = count <= 3 ? 20 : count <= 4 ? 14 : 12;
  return {
    tooltip: tooltip(view, fmt),
    legend: legend(series.map((s) => s.name)),
    grid: { left: 10, right: 12, top: showTopLabel ? 36 : 32, bottom: needsRotate ? 18 : 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: view.labels,
      axisTick: { show: false },
      axisLine,
      axisLabel: {
        ...label,
        interval: 0,
        rotate: needsRotate ? 22 : 0,
        lineHeight: 15,
        margin: 8,
        formatter: (v, i) => {
          const g = view.growth[i];
          const tone = g?.pct > 0 ? 'up' : g?.pct < 0 ? 'down' : 'flat';
          return g?.label ? `${short(v, maxChars)}\n{${tone}|${g.label}}` : short(v, maxChars);
        },
        rich: {
          up: { color: UP, fontWeight: 700, fontSize: 10.5, fontFamily: FONT },
          down: { color: DOWN, fontWeight: 700, fontSize: 10.5, fontFamily: FONT },
          flat: { color: GREY, fontWeight: 600, fontSize: 10.5, fontFamily: FONT },
        },
      },
    },
    yAxis: valueAxis(fmt),
    series,
  };
}

/** Ranked horizontal bars with a YoY % column on the right. */
export function buildRankedComparison(view, { cyLabel, pyLabel, fmt, color = CY_COLOR }) {
  const valueLabel = (tone) => ({
    show: view.labels.length <= 8,
    position: 'right',
    fontSize: 9.5,
    fontWeight: 500,
    fontFamily: FONT,
    color: tone,
    formatter: (p) => formatAxisOrTooltipValue(p.value, fmt, { compact: true, includeSymbol: false }),
  });
  const base = {
    barMaxWidth: 14,
    barCategoryGap: '28%',
    itemStyle: { borderRadius: [0, 3, 3, 0] },
  };
  const series = [
    bar(cyLabel, view.current, color, { ...base, itemStyle: { color, borderRadius: [0, 3, 3, 0] }, label: valueLabel('#1E293B') }),
  ];
  if (view.hasPrior) {
    series.push(
      bar(pyLabel, view.prior, PY_COLOR, { ...base, itemStyle: { color: PY_COLOR, borderRadius: [0, 3, 3, 0] }, label: valueLabel(GREY) }),
    );
  }
  const yAxis = [{
    type: 'category',
    inverse: true,
    data: view.labels,
    axisLine,
    axisTick: { show: false },
    axisLabel: { ...label, interval: 0, formatter: (v) => short(v, 22) },
  }];
  if (view.hasPrior) {
    yAxis.push({
      type: 'category',
      inverse: true,
      position: 'right',
      data: view.labels.map((_, i) => i),
      name: 'YoY',
      nameLocation: 'start',
      nameGap: 6,
      nameTextStyle: { color: GREY, fontSize: 10, fontWeight: 600, fontFamily: FONT, align: 'left' },
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        interval: 0,
        fontSize: 10.5,
        fontWeight: 700,
        fontFamily: FONT,
        margin: 12,
        color: (_, i) => growthColor(view.growth[i]),
        formatter: (i) => view.growth[Number(i)]?.label || '–',
      },
    });
  }
  return {
    tooltip: tooltip(view, fmt),
    legend: { ...legend(series.map((s) => s.name)), top: 'auto', bottom: 0 },
    grid: { left: 10, right: view.hasPrior ? 10 : 52, top: view.hasPrior ? 22 : 8, bottom: 26, containLabel: true },
    xAxis: { type: 'value', show: false, boundaryGap: ['0%', '18%'] },
    yAxis,
    series,
  };
}

/** Donut without legend: the card draws share and growth beside it. */
export function buildShareDonut(slices, totalText, fmt) {
  return {
    tooltip: {
      trigger: 'item',
      confine: true,
      backgroundColor: '#FFFFFF',
      borderColor: '#DCE6F1',
      borderWidth: 1,
      padding: [10, 14],
      textStyle: { color: '#172B45', fontSize: 11.5, fontFamily: FONT },
      extraCssText: 'border-left: 3px solid #1769B0; box-shadow: 0 10px 26px rgba(16,45,79,0.14); border-radius: 6px;',
      formatter: (p) => `<div style="font-weight:700;color:#12345A;margin-bottom:3px">${p.name}</div><div style="font-variant-numeric:tabular-nums"><strong>${formatAxisOrTooltipValue(p.value, fmt)}</strong> <span style="color:#64748B">(${p.percent}%)</span></div>`,
    },
    title: {
      text: totalText,
      left: 'center',
      top: 'middle',
      textStyle: { color: '#102D4F', fontSize: 15, fontWeight: 700, fontFamily: FONT },
    },
    series: [{
      type: 'pie',
      radius: ['58%', '86%'],
      center: ['50%', '50%'],
      label: { show: false },
      labelLine: { show: false },
      cursor: 'pointer',
      emphasis: { scale: true, scaleSize: 4 },
      itemStyle: { borderColor: '#FFFFFF', borderWidth: 2 },
      data: slices.map((s) => ({ name: s.name, value: s.value, itemStyle: { color: s.color } })),
    }],
  };
}
