/** What is stored of the workspace, and how it is turned back into workspace state. */

const setsToLists = (byModel, ids) => Object.fromEntries(ids.filter((id) => byModel[id]).map((id) => [id, [...byModel[id]]]));
const listsToSets = (byModel) => Object.fromEntries(Object.entries(byModel || {}).map(([id, list]) => [id, new Set(list)]));

// Actual SAP records are left out here already, so they are not even sent for saving (the backend checks again).
const withoutActualData = (analysis) => {
  const kept = { ...analysis };
  ['actual_rows', 'exploratory_rows', 'understanding', 'privacy'].forEach((key) => delete kept[key]);
  return kept;
};

export function toSavedState({ dashboards, modelAnalyses, selectedModelIds, acceptedKpis, acceptedCharts, acceptedFilters, view }) {
  const ids = selectedModelIds.filter((id) => modelAnalyses[id]);
  return {
    dashboards,
    selected_model_ids: ids,
    analyses: Object.fromEntries(ids.map((id) => [id, withoutActualData(modelAnalyses[id])])),
    accepted_kpis: setsToLists(acceptedKpis, ids),
    accepted_charts: setsToLists(acceptedCharts, ids),
    accepted_filters: setsToLists(acceptedFilters, ids),
    view,
  };
}

export function fromSavedState(state) {
  return {
    dashboards: state.dashboards || [],
    modelAnalyses: state.analyses || {},
    selectedModelIds: state.selected_model_ids || [],
    acceptedKpis: listsToSets(state.accepted_kpis),
    acceptedCharts: listsToSets(state.accepted_charts),
    acceptedFilters: listsToSets(state.accepted_filters),
    view: state.view || {},
  };
}

/** A message people can act on. */
export function savedDashboardError(err) {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string' && detail !== 'Not Found') return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg.replace(/^Value error, /, '');
  return 'The backend did not answer. Check that it is running and restart it if you just updated the app.';
}
