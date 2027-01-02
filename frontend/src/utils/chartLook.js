/** What a user can change about the look of a chart in Edit Mode. */
import { DONUT_COLORS, FONT, FS, INK, num } from '../components/sac/comparisonChartOptions.js';
import { HEAT_COLORS } from '../components/sac/analysisChartOptions.js';

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const mix = (hex, other, share) => {
  const [a, b] = [rgb(hex), rgb(other)];
  return `#${a.map((v, i) => Math.round(v + (b[i] - v) * share).toString(16).padStart(2, '0')).join('')}`.toUpperCase();
};

/** Slice and stack colours that start with the chosen one. The default closest to it makes way, so no two look alike. */
export function paletteFrom(color) {
  if (!color) return DONUT_COLORS;
  const distance = (c) => Math.hypot(...rgb(c).map((v, i) => v - rgb(color)[i]));
  const closest = DONUT_COLORS.reduce((best, c, i) => (distance(c) < distance(DONUT_COLORS[best]) ? i : best), 0);
  const rest = DONUT_COLORS.map((c, i) => (i === closest ? DONUT_COLORS[0] : c)).slice(1);
  return [color, ...rest];
}

/** Heat map shades from light to dark in the chosen colour. */
export const heatRamp = (color) => (
  color ? [mix(color, '#FFFFFF', 0.88), mix(color, '#FFFFFF', 0.62), mix(color, '#FFFFFF', 0.32), color, mix(color, '#000000', 0.38)] : HEAT_COLORS
);

/** Figures on the marks: `show` true or false; undefined keeps what suits the chart. */
export function withDataLabels(option, show, fmts = []) {
  if (show === undefined || show === null) return option;
  const horizontal = [option.yAxis].flat()[0]?.type === 'category';
  return {
    ...option,
    series: option.series.map((s, i) => {
      if (s.type === 'custom') return s; // the waterfall draws its own labels
      if (!show) return { ...s, label: { ...s.label, show: false } };
      if (s.label?.show) return s;
      const inside = Boolean(s.stack);
      const label = s.type === 'pie'
        ? { show: true, position: 'inside', color: '#FFFFFF', fontWeight: 600, fontSize: FS, fontFamily: FONT, formatter: (p) => (p.percent >= 6 ? `${Math.round(p.percent)}%` : '') }
        : {
          show: true, position: inside ? 'inside' : horizontal ? 'right' : 'top', fontSize: FS - 1, fontWeight: 600, fontFamily: FONT, color: INK,
          textBorderColor: '#FFFFFF', textBorderWidth: 2,
          formatter: (p) => (Number.isFinite(p.value) ? num(p.value, fmts[i] || fmts[0]) : ''),
        };
      return { ...s, label, labelLayout: { hideOverlap: true } };
    }),
  };
}

/** Gridlines and axis labels switched off in Edit Mode; undefined keeps what suits the chart. */
export function withAxes(option, { gridlines, axisLabels } = {}) {
  if (gridlines === undefined && axisLabels === undefined) return option;
  const change = (axis) => {
    if (!axis) return axis;
    const one = (a) => (a.type !== 'value' ? a : {
      ...a,
      ...(gridlines === undefined ? {} : { ...(gridlines ? { show: true } : {}), splitLine: { ...a.splitLine, show: gridlines } }),
      ...(axisLabels === undefined ? {} : { ...(axisLabels ? { show: true } : {}), axisLabel: { ...a.axisLabel, show: axisLabels } }),
    });
    return Array.isArray(axis) ? axis.map(one) : one(axis);
  };
  return { ...option, xAxis: change(option.xAxis), yAxis: change(option.yAxis) };
}
