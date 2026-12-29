const NON_CHART_TYPES = new Set([
  'table',
  'scorecard',
  'reconciliation_table',
  'numeric_point',
  'kpi',
  'text',
]);

const MAX_PRIMARY = 2;

/**
 * Places charts in the two story rows. The LLM decides how many charts there are, so every
 * count is valid: the first two `primary` charts form row 1 and all others follow below.
 * Charts without a layer (added by hand) and extra primary ones go to the supporting rows,
 * so no chart disappears. Tables and other non-chart widgets are left out and reported.
 */
export function groupAnalyticalChartsByStoryLayer(
  items = [],
  {
    getChartType = (item) => item?.chart_type || item?.component_type || '',
    getStoryLayer = (item) => item?.story_layer || null,
  } = {},
) {
  const primaryCharts = [];
  const supportingCharts = [];
  let excluded = 0;

  for (const item of Array.isArray(items) ? items : []) {
    if (NON_CHART_TYPES.has(String(getChartType(item) || '').trim().toLowerCase())) excluded += 1;
    else if (String(getStoryLayer(item) || '').trim().toLowerCase() === 'primary' && primaryCharts.length < MAX_PRIMARY) primaryCharts.push(item);
    else supportingCharts.push(item);
  }

  return {
    primaryCharts,
    supportingCharts,
    diagnostics: {
      isComplete: excluded === 0,
      primaryCount: primaryCharts.length,
      supportingCount: supportingCharts.length,
      excludedNonChartCount: excluded,
      message: excluded ? `${excluded} table or KPI widget${excluded > 1 ? 's are' : ' is'} not shown in the chart area.` : null,
    },
  };
}

/** Columns of the supporting grid: one row for up to 3 charts, 2 x 2 for 4, rows of 3 beyond that. */
export function supportingColumns(count) {
  return count === 4 ? 2 : Math.min(3, Math.max(1, count));
}
