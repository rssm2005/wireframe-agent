const NON_CHART_TYPES = new Set([
  'table',
  'scorecard',
  'reconciliation_table',
  'numeric_point',
  'kpi',
  'text',
]);

/**
 * Single authoritative grouping contract for the global 2+3 analytical chart layout.
 * Strictly groups by explicit `story_layer` ('primary' | 'supporting') — never by array position.
 * Excludes tables and other non-chart widget types, never silently reclassifies invalid layers,
 * and emits an explicit shortfall diagnostic whenever 2 primary + 3 supporting are not met.
 */
export function groupAnalyticalChartsByStoryLayer(
  items = [],
  {
    getChartType = (item) => item?.chart_type || item?.component_type || '',
    getStoryLayer = (item) => item?.story_layer || null,
  } = {},
) {
  const safeItems = Array.isArray(items) ? items : [];
  const primaryAll = [];
  const supportingAll = [];
  const excludedNonChart = [];
  const unassigned = [];

  for (const item of safeItems) {
    const rawType = String(getChartType(item) || '').trim().toLowerCase();
    if (NON_CHART_TYPES.has(rawType)) {
      excludedNonChart.push(item);
      continue;
    }
    const layer = String(getStoryLayer(item) || '').trim().toLowerCase();
    if (layer === 'primary') {
      primaryAll.push(item);
    } else if (layer === 'supporting') {
      supportingAll.push(item);
    } else {
      unassigned.push(item);
    }
  }

  const primaryCharts = primaryAll.slice(0, 2);
  const supportingCharts = supportingAll.slice(0, 3);
  const overflowCount = Math.max(0, primaryAll.length - 2) + Math.max(0, supportingAll.length - 3);
  const totalShown = primaryCharts.length + supportingCharts.length;
  const isComplete = primaryCharts.length === 2 && supportingCharts.length === 3;

  const issues = [];
  if (primaryCharts.length < 2) issues.push(`${primaryCharts.length}/2 primary`);
  if (supportingCharts.length < 3) issues.push(`${supportingCharts.length}/3 supporting`);
  if (unassigned.length > 0) issues.push(`${unassigned.length} missing story_layer`);
  if (excludedNonChart.length > 0) issues.push(`${excludedNonChart.length} non-chart excluded`);
  if (overflowCount > 0) issues.push(`${overflowCount} overflow`);

  const message = isComplete
    ? null
    : `Incomplete analytical chart set (${totalShown}/5 charts: ${issues.join(', ')}).`;

  return {
    primaryCharts,
    supportingCharts,
    diagnostics: {
      isComplete,
      primaryCount: primaryCharts.length,
      supportingCount: supportingCharts.length,
      excludedNonChartCount: excludedNonChart.length,
      unassignedCount: unassigned.length,
      overflowCount,
      message,
    },
  };
}
