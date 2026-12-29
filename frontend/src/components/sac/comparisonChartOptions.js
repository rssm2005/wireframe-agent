/** ECharts options for current year vs prior year charts, in the style of the reference sales dashboards. */
import { formatAxisOrTooltipValue } from './sacChartOptions.js';

export const CY_COLOR = '#0A6ED1';
export const PY_COLOR = '#91C8F6';
export const LINE_COLOR = '#354A5F';
export const DONUT_COLORS = ['#0854A0', '#0A6ED1', '#91C8F6', '#354A5F', '#5B9BD5', '#B8D9F5'];
const UP = '#107E3E';
const DOWN = '#BB0000';
const FONT = "Arial, 'Helvetica Neue', sans-serif";
const GREY = '#6A6D70';

const label = { color: '#32363A', fontSize: 10.5, fontFamily: FONT };
const splitLine = { lineStyle: { color: '#E5E5E5' } };
const axisLine = { lineStyle: { color: '#89919A' } };
const short = (v, n) => (String(v).length > n ? `${String(v).slice(0, n - 1)}…` : String(v));
const growthColor = (g) => (g?.pct > 0 ? UP : g?.pct < 0 ? DOWN : GREY);

const legend = (names) => ({
  top: 0,
  left: 'center',
  itemWidth: 14,
  itemHeight: 8,
  data: names,
  textStyle: { fontSize: 10.5, color: '#32363A', fontFamily: FONT },
});

const tooltip = (view, fmt, trigger = 'axis') => ({
  trigger,
  confine: true,
  axisPointer: { type: 'shadow' },
  backgroundColor: '#FFFFFF',
  borderColor: '#D9D9D9',
  textStyle: { color: '#32363A', fontSize: 11.5, fontFamily: FONT },
  formatter: (params) => {
    const list = Array.isArray(params) ? params : [params];
    const i = list[0]?.dataIndex;
    const g = view.growth[i];
    const lines = list
      .filter((p) => p.value !== null && p.value !== undefined && p.value !== '-')
      .map((p) => `${p.marker}${p.seriesName}: <strong>${formatAxisOrTooltipValue(p.value, fmt)}</strong>`);
    if (g?.label) lines.push(`Growth: <strong style="color:${growthColor(g)}">${g.label}</strong>`);
    return `<strong>${view.labels[i]}</strong><br/>${lines.join('<br/>')}`;
  },
});

const valueAxis = (fmt) => ({
  type: 'value',
  axisLabel: { ...label, color: GREY, formatter: (v) => formatAxisOrTooltipValue(v, fmt, { compact: true, includeSymbol: false }) },
  splitLine,
  axisLine: { show: false },
  axisTick: { show: false },
});

const bar = (name, data, color, extra = {}) => ({
  name, data, type: 'bar', barMaxWidth: 26, barGap: '4%', barCategoryGap: '32%', itemStyle: { color }, cursor: 'pointer', ...extra,
});

const line = (name, data, color) => ({
  name, data, type: 'line', symbol: 'circle', symbolSize: 6, connectNulls: false,
  lineStyle: { width: 2.2, color }, itemStyle: { color },
});

/** Months or quarters on the x axis. style: 'column_line' (CY columns, PY line) | 'line' | 'column'. */
export function buildTrendComparison(view, { cyLabel, pyLabel, fmt, style = 'column_line', color = CY_COLOR, area = false }) {
  const current = style === 'line' ? line(cyLabel, view.current, color) : bar(cyLabel, view.current, color, { barMaxWidth: 34 });
  if (area) current.areaStyle = { opacity: 0.16, color };
  const series = [current];
  if (view.hasPrior) {
    if (style === 'column') series.unshift(bar(pyLabel, view.prior, PY_COLOR));
    else series.push(line(pyLabel, view.prior, style === 'line' ? '#5B738B' : LINE_COLOR));
  }
  return {
    tooltip: tooltip(view, fmt),
    legend: legend(series.map((s) => s.name)),
    grid: { left: 8, right: 14, top: 28, bottom: 4, containLabel: true },
    xAxis: { type: 'category', data: view.labels, axisLabel: { ...label, interval: 0 }, axisTick: { show: false }, axisLine, boundaryGap: true },
    yAxis: valueAxis(fmt),
    series,
  };
}

/** Categories as grouped columns with the growth % under each label. */
export function buildColumnComparison(view, { cyLabel, pyLabel, fmt, color = CY_COLOR }) {
  const series = [bar(cyLabel, view.current, color)];
  if (view.hasPrior) series.unshift(bar(pyLabel, view.prior, PY_COLOR));
  const maxChars = view.labels.length <= 3 ? 20 : view.labels.length === 4 ? 14 : 11;
  return {
    tooltip: tooltip(view, fmt),
    legend: legend(series.map((s) => s.name)),
    grid: { left: 8, right: 10, top: 28, bottom: 4, containLabel: true },
    xAxis: {
      type: 'category',
      data: view.labels,
      axisTick: { show: false },
      axisLine,
      axisLabel: {
        ...label,
        interval: 0,
        lineHeight: 16,
        formatter: (v, i) => {
          const g = view.growth[i];
          const tone = g?.pct > 0 ? 'up' : g?.pct < 0 ? 'down' : 'flat';
          return g?.label ? `${short(v, maxChars)}\n{${tone}|${g.label}}` : short(v, maxChars);
        },
        rich: {
          up: { color: UP, fontWeight: 700, fontSize: 11 },
          down: { color: DOWN, fontWeight: 700, fontSize: 11 },
          flat: { color: GREY, fontWeight: 700, fontSize: 11 },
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
    fontFamily: FONT,
    color: tone,
    formatter: (p) => formatAxisOrTooltipValue(p.value, fmt, { compact: true, includeSymbol: false }),
  });
  const base = { barMaxWidth: 13, barCategoryGap: '28%' };
  const series = [bar(cyLabel, view.current, color, { ...base, label: valueLabel('#32363A') })];
  if (view.hasPrior) series.push(bar(pyLabel, view.prior, PY_COLOR, { ...base, label: valueLabel(GREY) }));
  const yAxis = [{
    type: 'category', inverse: true, data: view.labels, axisLine, axisTick: { show: false },
    axisLabel: { ...label, interval: 0, formatter: (v) => short(v, 20) },
  }];
  if (view.hasPrior) {
    yAxis.push({
      type: 'category', inverse: true, position: 'right', data: view.labels.map((_, i) => i), name: 'YoY', nameLocation: 'start',
      nameGap: 6, nameTextStyle: { color: GREY, fontSize: 10.5, fontFamily: FONT, align: 'left' },
      axisLine: { show: false }, axisTick: { show: false },
      axisLabel: {
        interval: 0, fontSize: 11, fontWeight: 700, fontFamily: FONT, margin: 10,
        color: (_, i) => growthColor(view.growth[i]),
        formatter: (i) => view.growth[Number(i)]?.label || '–',
      },
    });
  }
  return {
    tooltip: tooltip(view, fmt),
    legend: { ...legend(series.map((s) => s.name)), top: 'auto', bottom: 0 },
    grid: { left: 8, right: view.hasPrior ? 8 : 48, top: view.hasPrior ? 20 : 6, bottom: 22, containLabel: true },
    // Leaves room for the value label after the longest bar.
    xAxis: { type: 'value', show: false, boundaryGap: ['0%', '14%'] },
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
      formatter: (p) => `<strong>${p.name}</strong><br/>${formatAxisOrTooltipValue(p.value, fmt)} (${p.percent}%)`,
    },
    title: { text: totalText, left: 'center', top: 'middle', textStyle: { color: '#0854A0', fontSize: 15, fontWeight: 700, fontFamily: FONT } },
    series: [{
      type: 'pie', radius: ['52%', '88%'], center: ['50%', '50%'], label: { show: false }, labelLine: { show: false }, cursor: 'pointer',
      itemStyle: { borderColor: '#FFFFFF', borderWidth: 2 },
      data: slices.map((s) => ({ name: s.name, value: s.value, itemStyle: { color: s.color } })),
    }],
  };
}
