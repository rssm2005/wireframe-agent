/** The SAC chart types offered in the recommendations and in Edit Mode, and what each needs to be drawn. */
import { timeGrain } from './dashboardViewModel.js';
import { resolveBusinessChartTitle } from './sacDashboardMapper.js';

export const CHART_TYPES = [
  { id: 'bar_column', label: 'Bar / Column' },
  { id: 'stacked_bar_column', label: 'Stacked Bar / Column' },
  { id: 'line', label: 'Line' },
  { id: 'area', label: 'Area' },
  { id: 'combination_column_line', label: 'Combination Column & Line' },
  { id: 'donut', label: 'Donut' },
  { id: 'pie', label: 'Pie' },
  { id: 'waterfall', label: 'Waterfall' },
  { id: 'heat_map', label: 'Heat Map' },
  { id: 'stacked_area', label: 'Stacked Area' },
  { id: 'scatterplot', label: 'Scatterplot' },
  { id: 'bullet', label: 'Bullet' },
  { id: 'table', label: 'Analytical Table' },
];

export const chartTypeLabel = (id) => CHART_TYPES.find((t) => t.id === id)?.label || id;

const STACKS = ['stacked_bar_column', 'stacked_area'];
export const usesSecondDimension = (type) => type === 'heat_map' || STACKS.includes(type);
export const usesSecondMeasure = (type) => ['scatterplot', 'bullet', 'combination_column_line'].includes(type);

/**
 * The chart with the fields its type needs: a second dimension or measure is added when missing, and
 * a time dimension is replaced where the type compares categories. Fields that were chosen are kept.
 */
export function completeChart(chart, { measures = [], dimensions = [], rows = [] } = {}) {
  const members = (d) => new Set(rows.map((r) => r?.[d.technical_name]).filter((v) => v !== null && v !== undefined && v !== '')).size;
  const isTime = (name) => Boolean(timeGrain(name, rows[0]?.[name]));
  // "1010" says less than "Germany", so names are preferred.
  const isCode = (d) => Number(!isTime(d.technical_name) && rows.every((r) => /^\d*$/.test(String(r?.[d.technical_name] ?? ''))));
  let dims = (chart.dimensions || []).filter(Boolean);
  if (['waterfall', 'scatterplot', 'bullet'].includes(chart.chart_type) && dims[0] && isTime(dims[0])) {
    const category = dims.find((d) => !isTime(d)) || dimensions.find((d) => !isTime(d.technical_name) && members(d) > 1)?.technical_name;
    if (category) dims = [category];
  }
  if (usesSecondDimension(chart.chart_type) && dims.length === 1) {
    const others = dimensions.filter((d) => d.technical_name !== dims[0] && members(d) > 1)
      .sort((a, b) => isCode(a) - isCode(b) || members(a) - members(b));
    // Stacks need parts, not months; a heat map reads best with time along one side.
    const pick = chart.chart_type === 'heat_map' && !isTime(dims[0]) ? others.find((d) => isTime(d.technical_name)) : others.find((d) => !isTime(d.technical_name));
    if (pick || others[0]) dims = [dims[0], (pick || others[0]).technical_name];
  }
  // Fields the type does not show are dropped, so they do not end up in the title either.
  if (!usesSecondDimension(chart.chart_type)) dims = dims.slice(0, 1);
  let second = ['donut', 'pie', 'waterfall', 'heat_map', 'stacked_area'].includes(chart.chart_type) ? null : chart.secondary_measure || null;
  if (usesSecondMeasure(chart.chart_type) && !second) {
    const others = measures.filter((m) => m.technical_name !== chart.measure && m.calculation?.mode !== 'NONE');
    const target = others.find((m) => /target|plan|budget/i.test(`${m.technical_name} ${m.label}`));
    second = (chart.chart_type === 'bullet' ? target : others[0])?.technical_name || null;
  }
  return { ...chart, dimensions: dims, secondary_measure: second };
}

/** Why a type cannot be drawn with the chosen fields; bars or a trend are shown instead. */
export function chartTypeHint(chart, { measures = [], dimensions = [] } = {}) {
  const mode = measures.find((m) => m.technical_name === chart.measure)?.calculation?.mode;
  const label = chartTypeLabel(chart.chart_type);
  if ([...STACKS, 'waterfall', 'donut', 'pie'].includes(chart.chart_type) && mode && mode !== 'SUM') {
    return `${label} needs a measure that can be added up. Bars or a trend are shown for a ratio or an average.`;
  }
  if (usesSecondDimension(chart.chart_type) && !(chart.dimensions?.[1] || (chart.chart_type !== 'heat_map' && chart.secondary_measure))) {
    return `${label} needs a second dimension${dimensions.length > 1 ? '. Please choose one' : ', which this model does not have'}.`;
  }
  if (usesSecondMeasure(chart.chart_type) && !chart.secondary_measure) {
    return `${label} needs a second measure${chart.chart_type === 'bullet' ? ' such as a target or budget' : ''}. Please choose one.`;
  }
  return '';
}

/** Title for the chosen fields, used after a field was changed so the old title does not stay behind. */
export function titleForFields(chart, classifiedModel) {
  // "by Sales Organization Name" reads better as "by Sales Organization".
  const single = (dimension) => resolveBusinessChartTitle(
    { title: resolveBusinessChartTitle({ chart_type: 'bar_column', measure: chart.measure, dimensions: [dimension].filter(Boolean) }, classifiedModel) },
  ).replace(/( by .+) Name$/, '$1');
  const [first, second] = chart.dimensions || [];
  if (!second) return single(first);
  const measure = single(null);
  const nameOf = (dimension) => {
    const title = single(dimension);
    return title.split(' by ')[1] || { Quarterly: 'Quarter', Yearly: 'Year' }[title.split(' ')[0]] || 'Month';
  };
  return `${measure} by ${nameOf(first)} and ${nameOf(second)}`;
}
