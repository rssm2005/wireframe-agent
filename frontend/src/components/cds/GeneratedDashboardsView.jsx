import { useState } from 'react';
import axios from 'axios';
import { Pencil, Plus, Redo2, Undo2, X } from 'lucide-react';
import {
  applyGlobalFilters,
  resolveModelSemantics,
  resolveBusinessChartTitle,
  humanizeTechnicalField,
  sumField,
  avgField,
  countDistinct,
  detectCurrency,
  fmtCompactCurrency,
  fmtNumber,
} from '../../utils/sacDashboardMapper';
import {
  clearLinkedField,
  countLinkedSelections,
  filterRowsByLinkedSelections,
} from '../../utils/linkedAnalysisManager';
import {
  MONTHS, applyWidgetFilters, sortChartView, buildBridgeView, buildChartView, buildKpiView, buildMatrixView, buildStackView, growth, monthOf, monthRangeLabel, monthlyGrowth, inPeriod, yearMonthOf, resolvePeriodFields, splitCurrentPrior, timeGrain, visibleDimensions,
} from '../../utils/dashboardViewModel';
import { scaleOption } from '../../utils/chartScale';
import { useDashboardScale } from '../../utils/dashboardScale';
import { groupAnalyticalChartsByStoryLayer, supportingColumns } from '../../utils/chartLayoutContract';
import { titleForFields } from '../../utils/chartTypes';
import { matchingField, modelLabel } from '../../utils/combinedDashboard';
import { applyEdits, change, put, redo, startHistory, undo } from '../../utils/dashboardEdits';
import { chartDraft, draftProblem, filterDraft, kpiDraft, usableMeasures, withDraft } from '../../utils/editDrafts';
import { checkFormula, FORMULA_MEASURE, formulaField } from '../../utils/formula';
import { buildStoryBlueprint } from '../../utils/storyBlueprint';
import { heatRamp, paletteFrom, withAxes, withDataLabels } from '../../utils/chartLook';
import {
  evaluateKpiWithStatus,
  evalKpiValue,
  evaluateFormula,
  resolveChartSeriesAggregation,
} from '../../utils/kpiEvaluation';
import {
  businessLabel,
  formatSapPeriodLabel,
  resolveChartExecutionStatus,
} from '../../utils/semanticLabels';
import {
  resolveMeasureFormatSpec,
  formatAxisOrTooltipValue,
} from '../sac/sacChartOptions';
import {
  CY_COLOR, buildColumnComparison, buildMeasureCombo, sameUnit, buildRankedComparison, buildShareDonut, buildTrendComparison,
  fitsUnderColumns, legendFor, stableColors,
} from '../sac/comparisonChartOptions';
import {
  achieved, bridgeColor, bridgeLabel, bridgeLegend, buildBullet, buildHeatMap, buildScatter, buildStacked, buildWaterfall, bulletLegend, heatStyle,
} from '../sac/analysisChartOptions';
import DashboardHeader from '../sac/DashboardHeader';
import GlobalFilterBar from '../sac/GlobalFilterBar';
import AcceptedFilterBar from './AcceptedFilterBar';
import KPIGrid from '../sac/KPIGrid';
import KPICard from '../sac/KPICard';
import KPIDiagnosticPanel from './KPIDiagnosticPanel';
import ChartCard from '../sac/ChartCard';
import AnalyticalTable from '../sac/AnalyticalTable';
import StoryBlueprintViewer from './StoryBlueprintViewer';
import { KpiEditor } from './KPIEditorDrawer';
import ChartEditor from '../edit/ChartEditor';
import FilterEditor from '../edit/FilterEditor';
import '../edit/editPanel.css';
import EChart from '../sac/EChart';

const isPicked = (val) => (Array.isArray(val) ? val.length > 0 : Boolean(val) && val !== 'ALL');

/** Rows for the active dashboard mode: 'exploratory' (synthetic preview) or 'actual' (local SAP rows). */
const sampleRowsOf = (an) => {
  return an?.synthetic_rows?.length
    ? an.synthetic_rows
    : (an?.exploratory_rows || []).filter((r) => r.__lineage === 'synthetic');
};

/** The values of one field as [value, text], for picking. */
const valuesOfField = (rows, field) => [...new Set(rows.map((r) => String(r?.[field] ?? '').trim()).filter(Boolean))]
  .sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).map((v) => [v, formatSapPeriodLabel(v, field)]);

/** A width or height set by the user; 'auto' and nothing mean the standard size. */
const chosenSize = (...values) => values.find((v) => v === 'auto' || Number(v) > 0) ?? 'auto';
const sizeOrNull = (...values) => { const v = chosenSize(...values); return v === 'auto' ? null : Number(v); };

/** Look chosen in Edit Mode. Earlier versions stored fixed defaults that were never shown; those are left out. */
const lookOf = (chart) => (chart?.styleOverrides && !('primarySeriesColor' in chart.styleOverrides) ? chart.styleOverrides : {});

const GeneratedDashboardsView = ({
  generatedDashboards = [],
  modelAnalyses = {},
  onBackToCompose,
  onEditsSaved = null, // (edits) => void: kept by the workspace, so they survive going back to the AI steps
  onSaveDashboard = null, // (view) => void: `view` is what this component holds beside the dashboards
  onOpenSaved = null,
  initialView = {},
  apiBase = '',
}) => {
  const [activeIdx, setActiveIdx] = useState(initialView.activeIdx || 0);
  const scale = useDashboardScale();
  const [isEditMode, setIsEditMode] = useState(false);
  const [showUnsavedModal, setShowUnsavedModal] = useState(false);
  const [generatedAt] = useState(() => (initialView.generatedAt ? new Date(initialView.generatedAt) : new Date()));
  const [exportError, setExportError] = useState('');
  const [activeFilters, setActiveFilters] = useState(initialView.activeFilters || {});
  const [linkedSelections, setLinkedSelections] = useState(initialView.linkedSelections || {});
  const [showBlueprint, setShowBlueprint] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [history, setHistory] = useState(() => startHistory(initialView.edits));
  const [savedEdits, setSavedEdits] = useState(history.now);
  const [editing, setEditing] = useState(null); // { kind: 'chart' | 'kpi' | 'filter', id, draft, added }

  const addedModelIds = Object.keys(modelAnalyses);
  const getAnalysisForModel = (modelId) => {
    if (!modelId) return Object.values(modelAnalyses)[0];
    if (modelAnalyses[modelId]) return modelAnalyses[modelId];
    const k = Object.keys(modelAnalyses).find((key) => key.toLowerCase() === String(modelId).toLowerCase());
    return k ? modelAnalyses[k] : Object.values(modelAnalyses)[0];
  };

  const generatedDash = generatedDashboards[activeIdx] || generatedDashboards[0];
  const dashId = generatedDash?.dashboard_id;
  const modelOf = (id) => getAnalysisForModel(id)?.classified_model;
  const committedDash = applyEdits(generatedDash, history.now);
  // While a panel is open the dashboard already shows what is being edited.
  const activeDash = editing ? applyEdits(generatedDash, withDraft(history.now, editing, { dashId, ids: editing.ids, modelOf })) : committedDash;
  const primaryModelId = activeDash?.source_models?.[0] || '';
  const primaryAnalysis = getAnalysisForModel(primaryModelId);
  const activeModelLabels = (() => {
    const ids = activeDash?.source_models || [];
    const labels = ids.map((id) => modelLabel(getAnalysisForModel(id), id));
    return Array.from(new Set(labels)).filter(Boolean);
  })();
  const severalModels = (activeDash?.source_models || []).length > 1;
  const sourceName = (modelId) => modelLabel(getAnalysisForModel(modelId), modelId);

  const sem = resolveModelSemantics(primaryAnalysis?.classified_model, { kpis: [] });
  const allPrimaryRows = sampleRowsOf(primaryAnalysis);
  const filterSlots = (() => {
    const dims = (primaryAnalysis?.classified_model?.dimensions || []).filter((d) => !d.is_hidden);
    const seenFields = new Set();
    const seenLabels = new Set();
    const candidates = [];

    for (const d of dims) {
      const field = d.technical_name;
      if (!field || seenFields.has(field)) continue;
      const rawLabel = (d.label || field).trim();
      const normLabel = rawLabel.toLowerCase().replace(/[^a-z0-9]/g, '');
      if (seenLabels.has(normLabel)) continue;

      const opts = Array.from(
        new Set(
          allPrimaryRows
            .map((r) => r?.[field])
            .filter((v) => v !== null && v !== undefined && String(v).trim() !== '')
            .map(String),
        ),
      ).sort();
      if (opts.length === 0) continue;

      seenFields.add(field);
      seenLabels.add(normLabel);
      candidates.push({
        id: field,
        label: rawLabel,
        field,
        options: opts,
        disabled: false,
      });
    }

    // Prioritize filters with multiple distinct values first, then take up to 5
    candidates.sort((a, b) => (b.options.length > 1 ? 1 : 0) - (a.options.length > 1 ? 1 : 0));
    return candidates.slice(0, 5);
  })();

  const extractGranularVal = (rawVal, gran) => {
    if (rawVal === null || rawVal === undefined) return '';
    const s = String(rawVal).trim();
    if (!s) return '';
    if (gran === 'year_month') return yearMonthOf(s) || s;
    if (gran === 'year') {
      const m = s.match(/(\d{4})/);
      return m ? m[1] : s;
    }
    if (gran === 'month') {
      const iso = s.match(/^\d{4}-(\d{2})/);
      if (iso) return iso[1];
      const compact = s.match(/^\d{4}(\d{2})/);
      if (compact) return compact[1];
      const digits = s.replace(/\D/g, '');
      if (digits.length === 2 || digits.length === 1) return digits.padStart(2, '0');
      return s;
    }
    return s;
  };

  const acceptedFilterDefs = (() => {
    const rawAccepted = activeDash?.accepted_filters || [];
    if (!rawAccepted.length) return [];
    const defs = rawAccepted.map((merged) => {
      const field = merged.derivedFromDateField || merged.technicalFieldName;
      const modelRows = merged.source_model_id
        ? sampleRowsOf(getAnalysisForModel(merged.source_model_id))
        : allPrimaryRows;
      const linkedRows = Object.entries(merged.linked_fields || {}).filter(([id]) => activeDash.source_models?.includes(id))
        .flatMap(([id, f]) => sampleRowsOf(getAnalysisForModel(id)).map((r) => r?.[f]));
      const raw = [...modelRows.map((r) => r?.[field]), ...linkedRows].filter((v) => String(v ?? '').trim() !== '');
      // Dates and periods such as 2025-03 or 2025003 are offered as months: "Mar 2025".
      const granularity = merged.derivedGranularity || (raw.length && raw.every((v) => yearMonthOf(v)) ? 'year_month' : null);
      const opts = Array.from(new Set(raw.map((v) => extractGranularVal(v, granularity)).filter((v) => v !== ''))).sort();
      return {
        ...merged,
        id: merged.filter_id,
        label: merged.displayLabel,
        field,
        options: opts,
        grain: granularity || (/^\d{1,3}$/.test(opts[0] || '') || timeGrain(field, opts[0]) === 'year' ? timeGrain(field, opts[0]) : null),
      };
    });
    // Year and month lead the filter bar, because they drive the CY vs PY comparison.
    const order = (f) => (f.grain === 'year' ? 0 : /month/.test(f.grain || '') ? 1 : 2);
    return defs.sort((a, b) => order(a) - order(b));
  })();

  // A year filter picks the current year. The year before it stays available for the comparison.
  const yearFilterIds = new Set([
    ...acceptedFilterDefs.filter((f) => f.grain === 'year').map((f) => f.id),
    ...(acceptedFilterDefs.length ? [] : filterSlots.filter((f) => timeGrain(f.field) === 'year').map((f) => f.id)),
  ]);
  const pickedYears = [
    ...Array.from(yearFilterIds).flatMap((id) => (isPicked(activeFilters[id]) ? [activeFilters[id]].flat() : [])),
    ...Object.entries(linkedSelections).filter(([f]) => timeGrain(f) === 'year').flatMap(([, v]) => v),
    ...acceptedFilterDefs.flatMap((f) => {
      const val = activeFilters[f.id];
      if (f.grain === 'year_month' && f.controlType !== 'date_range' && isPicked(val)) return [val].flat().map((v) => String(v).slice(0, 4));
      if (f.controlType === 'date_range' && (val?.start || val?.end)) {
        const from = Number(String(val.start || '1990').slice(0, 4));
        const to = Number(String(val.end || new Date().getFullYear() + 1).slice(0, 4));
        return Array.from({ length: Math.max(0, to - from + 1) }, (_, i) => String(from + i));
      }
      return [];
    }),
  ];

  const applyAcceptedFiltersToRows = (rows, modelId) => {
    if (!acceptedFilterDefs.length) {
      const others = Object.fromEntries(Object.entries(activeFilters).filter(([id]) => !yearFilterIds.has(id)));
      return applyGlobalFilters(rows, filterSlots, others);
    }
    const sampleRow = rows[0] || {};
    return rows.filter((row) =>
      acceptedFilterDefs.every((flt) => {
        if (flt.enabled === false || yearFilterIds.has(flt.id)) return true;
        const val = activeFilters[flt.id];
        if (val === null || val === undefined || val === '' || val === 'ALL') return true;
        if (Array.isArray(val) && val.length === 0) return true;
        if (typeof val === 'object' && !Array.isArray(val) && !val.start && !val.end) return true;

        // A filter works on its own model and on the models it is linked to. Older dashboards have no links; there the same field name counts.
        const sameModel = !flt.source_model_id || !modelId || flt.source_model_id.toLowerCase() === String(modelId).toLowerCase();
        const field = sameModel || !flt.linked_fields ? flt.field : flt.linked_fields[modelId];
        if (!field || !(field in sampleRow)) return true;

        if (flt.controlType === 'date_range' && typeof val === 'object') {
          const sDigits = String(val.start || '').replace(/\D/g, '');
          const eDigits = String(val.end || '').replace(/\D/g, '');
          return inPeriod(row?.[field], (d) => (!sDigits || d >= sDigits.slice(0, d.length)) && (!eDigits || d <= eDigits.slice(0, d.length)));
        }
        if (flt.grain === 'year_month') {
          return inPeriod(yearMonthOf(row?.[field]), (d) => [val].flat().includes(d));
        }

        const cellVal = extractGranularVal(row?.[field], flt.derivedGranularity);
        if (Array.isArray(val)) return val.includes(cellVal);
        return cellVal === String(val);
      }),
    );
  };

  /** Filtered rows of one model, split into current and prior year. */
  const splitForModel = (modelId) => {
    const an = getAnalysisForModel(modelId);
    const sample = sampleRowsOf(an);
    // Picking the prior year needs one more year to compare with; it exists for the synthetic data only.
    const base = pickedYears.length ? [...sample, ...(an?.synthetic_baseline_rows || [])] : sample;
    const linked = Object.fromEntries(Object.entries(linkedSelections).filter(([f]) => timeGrain(f) !== 'year'));
    const rows = filterRowsByLinkedSelections(applyAcceptedFiltersToRows(base, modelId), linked);
    const fields = resolvePeriodFields(an?.classified_model, base);
    return { ...splitCurrentPrior(rows, fields, pickedYears), fields };
  };
  /** The same for one widget, with its own filters and without the prior year when that is switched off. */
  const splitForWidget = (modelId, { widget_filters: own, show_prior: showPrior }) => {
    const split = splitForModel(modelId);
    return { ...split, current: applyWidgetFilters(split.current, own), prior: showPrior === false ? [] : applyWidgetFilters(split.prior, own) };
  };
  const primarySplit = splitForModel(primaryModelId);
  const shownRowCount = primarySplit.current.length + primarySplit.prior.length;

  const dashSubtitle = activeDash?.subtitle ?? (severalModels ? `Sources: ${activeModelLabels.join(', ')}` : primaryAnalysis?.dashboard_profile?.subtitle || '');
  const activeLinkedCount = countLinkedSelections(linkedSelections);

  const currencyOf = (modelId) => detectCurrency(sampleRowsOf(getAnalysisForModel(modelId)), resolveModelSemantics(modelOf(modelId), { kpis: [] }));
  // Models with different currencies: no currency for the whole page, every card shows its own.
  const currencies = new Set((activeDash?.source_models || []).map(currencyOf));
  const currency = currencies.size > 1 ? '' : detectCurrency(primarySplit.current.length ? primarySplit.current : allPrimaryRows, sem);

  const captureDashboardCanvas = async () => {
    const html2canvas = (await import('html2canvas')).default;
    const node = document.querySelector('.sac-canvas');
    if (!node) return null;
    const shell = document.querySelector('.sac-shell');
    const row = document.querySelector('.sac-workspace-row');
    const rootWrapper = shell ? shell.parentElement : null;

    const origNodeOverflow = node.style.overflow;
    const origNodeHeight = node.style.height;
    const origShellOverflow = shell ? shell.style.overflow : '';
    const origShellHeight = shell ? shell.style.height : '';
    const origRowOverflow = row ? row.style.overflow : '';
    const origRowHeight = row ? row.style.height : '';
    const origRootOverflow = rootWrapper ? rootWrapper.style.overflow : '';
    const origRootHeight = rootWrapper ? rootWrapper.style.height : '';

    node.style.overflow = 'visible';
    node.style.height = 'auto';
    if (shell) { shell.style.overflow = 'visible'; shell.style.height = 'auto'; }
    if (row) { row.style.overflow = 'visible'; row.style.height = 'auto'; }
    if (rootWrapper) { rootWrapper.style.overflow = 'visible'; rootWrapper.style.height = 'auto'; }

    await new Promise((r) => setTimeout(r, 180));
    try {
      return await html2canvas(node, {
        scale: 2,
        useCORS: true,
        backgroundColor: '#F4F8FD',
        scrollX: 0,
        scrollY: 0,
        width: node.scrollWidth,
        height: node.scrollHeight,
        windowWidth: node.scrollWidth,
        windowHeight: node.scrollHeight,
      });
    } finally {
      node.style.overflow = origNodeOverflow;
      node.style.height = origNodeHeight;
      if (shell) { shell.style.overflow = origShellOverflow; shell.style.height = origShellHeight; }
      if (row) { row.style.overflow = origRowOverflow; row.style.height = origRowHeight; }
      if (rootWrapper) { rootWrapper.style.overflow = origRootOverflow; rootWrapper.style.height = origRootHeight; }
    }
  };

  const handleExportPdf = async () => {
    setIsExporting(true);
    try {
      const { jsPDF } = await import('jspdf');
      const canvas = await captureDashboardCanvas();
      if (!canvas) return;
      const imgData = canvas.toDataURL('image/jpeg', 0.94);
      // Fit entire dashboard onto a single A4 landscape page
      const pageW = 841.89;
      const pageH = 595.28;
      const margin = 16;
      const maxW = pageW - margin * 2;
      const maxH = pageH - margin * 2;
      const ratio = Math.min(maxW / canvas.width, maxH / canvas.height);
      const drawW = canvas.width * ratio;
      const drawH = canvas.height * ratio;
      const x = (pageW - drawW) / 2;
      const y = (pageH - drawH) / 2;

      const pdf = new jsPDF({
        orientation: 'landscape',
        unit: 'pt',
        format: 'a4',
      });
      pdf.setFillColor(244, 248, 253);
      pdf.rect(0, 0, pageW, pageH, 'F');
      pdf.addImage(imgData, 'JPEG', x, y, drawW, drawH, undefined, 'FAST');
      pdf.save(`${activeDash.dashboard_id || 'sac_dashboard'}.pdf`);
    } finally {
      setIsExporting(false);
    }
  };

  const hasUnsavedChanges = JSON.stringify(history.now) !== JSON.stringify(savedEdits);

  const leaveEditMode = () => {
    setEditing(null);
    setShowUnsavedModal(false);
    setIsEditMode(false);
  };
  const handleToggleEditMode = () => {
    if (!isEditMode) setIsEditMode(true);
    else if (hasUnsavedChanges) setShowUnsavedModal(true);
    else leaveEditMode();
  };
  const handleSaveAndExit = () => {
    onEditsSaved?.(history.now);
    setSavedEdits(history.now);
    leaveEditMode();
  };

  const handleSaveDashboard = () => {
    if (isEditMode) handleSaveAndExit(); // edits still open belong to what is saved
    onSaveDashboard({
      activeIdx,
      activeFilters,
      linkedSelections,
      generatedAt: generatedAt.toISOString(),
      edits: history.now,
    });
  };

  const handleDiscardAndExit = () => {
    setHistory(startHistory(savedEdits));
    leaveEditMode();
  };

  const handleContinueEditing = () => {
    setShowUnsavedModal(false);
  };

  // One click selects everything behind a category, e.g. all dates of a month in both years.
  const toggleLinkedCategory = (field, values) => {
    if (!field || !values?.length) return;
    setLinkedSelections((prev) => {
      const cur = prev[field] || [];
      const isOn = values.every((v) => cur.includes(v));
      const next = isOn ? cur.filter((v) => !values.includes(v)) : Array.from(new Set([...cur, ...values]));
      return next.length ? { ...prev, [field]: next } : clearLinkedField(prev, field);
    });
  };
  const linkedLabels = (field, values) => Array.from(new Set(
    values.map((v) => (timeGrain(field, v) === 'month' && monthOf(v) ? MONTHS[monthOf(v) - 1] : v)),
  )).join(', ');

  const visibleCharts = activeDash?.chart_widgets || [];
  const idsOf = (kind) => (committedDash?.[kind === 'chart' ? 'chart_widgets' : 'kpi_widgets'] || []).map((w) => w.widget_id);

  const openEditor = (kind, item, added = null) => {
    const ids = kind === 'filter' ? [] : [...idsOf(kind), ...(added ? [item.widget_id] : [])];
    const position = ids.indexOf(item.widget_id) + 1;
    const draft = kind === 'chart' ? chartDraft(item, { title: added ? item.chart.title : buildChartModel(item).title, look: lookOf(item.chart), position })
      : kind === 'kpi' ? kpiDraft(item, { position }) : filterDraft({ source_model_id: primaryModelId, ...item });
    setEditing({ kind, id: kind === 'filter' ? item.filter_id : item.widget_id, draft, added, ids, kpi: item.kpi });
  };
  const closeEditor = () => setEditing(null);
  const applyEditor = () => {
    setHistory((h) => change(h, withDraft(h.now, editing, { dashId, ids: editing.ids, modelOf })));
    closeEditor();
  };
  const edit = (next) => setHistory((h) => change(h, next(h.now)));
  const removeEdited = () => {
    const { kind, id, added } = editing;
    if (!added) {
      edit((e) => {
        if (kind === 'filter') return put(e, 'localFilterOverridesByDash', dashId, { ...(e.localFilterOverridesByDash[dashId] || {}), [id]: { removed: true } });
        const key = kind === 'chart' ? 'removedChartIdsByDash' : 'removedKpiIdsByDash';
        return put(e, key, dashId, [...(e[key][dashId] || []), id]);
      });
    }
    closeEditor();
  };
  // Back to what was generated, including changes saved earlier.
  const resetEdited = () => {
    const { kind, id } = editing;
    const drop = (map = {}) => Object.fromEntries(Object.entries(map).filter(([k]) => k !== id));
    edit((e) => {
      if (kind === 'chart') return { ...put(e, 'chartSizesByDash', dashId, drop(e.chartSizesByDash[dashId])), localChartOverrides: drop(e.localChartOverrides) };
      if (kind === 'kpi') return { ...e, localKpiOverrides: drop(e.localKpiOverrides) };
      return put(e, 'localFilterOverridesByDash', dashId, drop(e.localFilterOverridesByDash[dashId]));
    });
    closeEditor();
  };
  const addWidget = (kind, from = null) => {
    const taken = [history.now.addedChartsByDash, history.now.addedKpisByDash, history.now.addedFiltersByDash].flatMap((m) => m[dashId] || []).map((w) => w.widget_id || w.filter_id);
    let n = 1;
    while (taken.includes(`custom_${kind}_${n}`)) n += 1;
    const id = `custom_${kind}_${n}`;
    const modelId = from?.source_model_id || primaryModelId;
    const cm = modelOf(modelId);
    const measure = usableMeasures(cm)[0];
    const dimension = visibleDimensions(cm)[0]?.technical_name;
    if (kind === 'filter') {
      const used = new Set(acceptedFilterDefs.map((f) => f.field));
      const dim = visibleDimensions(cm).find((d) => !used.has(d.technical_name)) || visibleDimensions(cm)[0];
      const base = { filter_id: id, source_model_id: modelId, technicalFieldName: dim?.technical_name, displayLabel: dim?.label || dim?.technical_name, controlType: 'multi_select_dropdown', selectionMode: 'multi', enabled: true };
      const added = { ...base, linked_fields: linksFor(base) };
      openEditor(kind, added, added);
      return;
    }
    const widget = { widget_id: id, kind, source_model_id: modelId };
    if (kind === 'kpi') {
      widget.kpi = from ? { ...from.kpi, kpi_id: id } : {
        kpi_id: id, kpi_name: measure ? businessLabel(measure.technical_name, measure) : 'New KPI', source_measure: measure?.technical_name, source_measures: [measure?.technical_name],
        aggregation: measure?.calculation?.mode || 'SUM', formula: measure?.calculation?.formula || null, currency_field: measure?.currency_field || null, unit: measure?.unit || null,
        format_hint: { currency: 'currency', ratio: 'percent', duration: 'duration' }[measure?.semantic_type] || 'number',
      };
    } else {
      widget.chart = from ? { ...from.chart, chart_id: id, story_layer: 'supporting' } : {
        chart_id: id, chart_type: 'bar_column', measure: measure?.technical_name || '', secondary_measure: null, dimensions: dimension ? [dimension] : [], aggregation: measure?.calculation?.mode || 'SUM',
        title: titleForFields({ measure: measure?.technical_name, dimensions: [dimension].filter(Boolean) }, cm),
      };
    }
    openEditor(kind, widget, widget);
  };
  const duplicateEdited = () => {
    const { kind, id } = editing;
    const source = (kind === 'chart' ? activeDash.chart_widgets : activeDash.kpi_widgets).find((w) => w.widget_id === id);
    applyEditor();
    addWidget(kind, source);
  };
  /** The fields of the other models a filter works on as well. */
  function linksFor(filter) {
    const from = getAnalysisForModel(filter.source_model_id);
    return Object.fromEntries(addedModelIds.filter((id) => id !== filter.source_model_id)
      .map((id) => [id, matchingField(filter, from, getAnalysisForModel(id))]).filter(([, f]) => f));
  }

  /** Everything needed to draw one chart, shared by the screen and the PowerPoint export. */
  const buildChartModel = (cw, slot = 'supporting') => {
    const { chart: ch, source_model_id: sourceId } = cw;
    const mAn = getAnalysisForModel(sourceId);
    const split = splitForWidget(sourceId, ch);
    const rows = split.current;
    const title = ch.title_set ? ch.title : resolveBusinessChartTitle(ch, mAn?.classified_model);
    const currencyCode = detectCurrency(rows, resolveModelSemantics(mAn?.classified_model, { kpis: [] }));
    const dim = ch.dimensions?.[0];
    const fields = Object.fromEntries((mAn?.classified_model?.fields || []).map((f) => [f.technical_name, f]));
    // A formula is drawn like a measure of the model.
    if (ch.formula) fields[FORMULA_MEASURE] = formulaField({ formula: ch.formula, label: ch.formula_label, format: ch.formula_format }, mAn?.classified_model?.fields || []);
    const meas = ch.formula ? FORMULA_MEASURE : ch.measure;
    const base = { cw, ch, mAn, split, rows, title, currencyCode, dim, meas, fields };

    if (fields[FORMULA_MEASURE]?.formulaError) return { ...base, kind: 'empty', message: fields[FORMULA_MEASURE].formulaError };
    const spec = meas ? resolveChartSeriesAggregation(meas, fields[meas], ch) : null;
    const blocked = !rows.length || !meas || (ch.chart_type !== 'table' && spec.mode === 'UNVERIFIED');
    if (blocked) {
      const exec = resolveChartExecutionStatus({
        totalModelRows: sampleRowsOf(mAn).length,
        filteredRows: rows.length,
        measure: meas,
        dimension: dim,
        measureExists: Boolean(fields[meas]),
        dimensionExists: !dim || Boolean(fields[dim]),
        ...(rows.length && spec ? { primaryAggMode: spec.mode, primaryAggReason: spec.reason } : {}),
      });
      return { ...base, kind: 'empty', message: exec.message };
    }

    const aggregateBy = (field) => {
      const { mode, formula } = resolveChartSeriesAggregation(field, fields[field], ch);
      if (mode === 'UNVERIFIED') return null;
      if (mode === 'FORMULA') return (b) => evaluateFormula(b, formula);
      if (mode === 'AVG') return (b) => avgField(b, field);
      if (mode === 'MIN' || mode === 'MAX') {
        return (b) => {
          const values = b.map((x) => Number(x?.[field])).filter(Number.isFinite);
          return values.length ? Math[mode.toLowerCase()](...values) : null;
        };
      }
      if (mode === 'COUNT') return (b) => b.length;
      if (mode === 'COUNT_DISTINCT') return (b) => countDistinct(b, field);
      return (b) => sumField(b, field);
    };
    const aggregate = aggregateBy(meas);
    const type = ch.chart_type || 'bar_column';
    // These show one measure; a second one would turn them into another chart.
    const oneMeasure = ['donut', 'pie', 'heat_map', 'waterfall', 'stacked_area'].includes(type);
    const secMeas = !oneMeasure && ch.secondary_measure && ch.secondary_measure !== meas && aggregateBy(ch.secondary_measure) ? ch.secondary_measure : null;
    // A second dimension counts when both have several members in the model; a filter must not change the chart type.
    const several = (f) => new Set(sampleRowsOf(mAn).map((r) => r?.[f])).size > 1;
    const dim2 = [ch.dimensions?.[1]].find((f) => f && f !== dim && fields[f] && several(f) && several(dim)) || null;
    const formatOf = (field) => ({ ...(field === meas ? ch.number_format : null), ...resolveMeasureFormatSpec(
      field, fields[field], /\*\s*100\b/.test(fields[field]?.calculation?.formula || '') ? { ...ch, format_hint: 'percent' } : ch, currencyCode,
    ) });
    const fmt = formatOf(meas);
    // Only totals can be shown as shares of a whole or stacked on each other.
    const isTotal = (field) => {
      const { mode, additive } = resolveChartSeriesAggregation(field, fields[field], ch);
      return ['SUM', 'COUNT'].includes(mode) || Boolean(additive);
    };
    // A measure that is also a KPI keeps the KPI's name and its view on whether a rise is good.
    const kpiOn = (field) => (activeDash.kpi_widgets || [])
      .find((kw) => kw.source_model_id === sourceId && kw.kpi?.source_measure === field && !kw.kpi.formula)?.kpi;
    const nameOf = (field) => kpiOn(field)?.kpi_name || businessLabel(field, fields[field]);
    const measLabel = nameOf(meas);
    const growthOptions = { isPercentMetric: fmt.kind === 'percent' };
    const view = aggregate && sortChartView(buildChartView({
      split, dimension: dim, aggregate, name: measLabel, growthOptions, rank: ch.rankMode || 'all', rankCount: ch.rankCount || 5, limit: ['scatterplot', 'bubble'].includes(type) ? 12 : 5,
    }), ch.sortBy);

    // Without what it needs (a second dimension or measure, totals), a chart falls back to bars or a trend.
    const plainKind = () => {
      if (view.grain) return 'trend';
      return slot === 'primary' || !fitsUnderColumns(view.labels) ? 'ranked' : 'columns';
    };
    const stacks = ['stacked_bar_column', 'stacked_area', 'combination_stacked_column_line'].includes(type);
    let kind;
    if (type === 'table') kind = 'table';
    else if (type === 'heat_map' && dim2) kind = 'heatmap';
    else if (type === 'waterfall' && !view.grain && isTotal(meas)) kind = 'waterfall';
    else if (stacks && !secMeas && dim2 && isTotal(meas)) kind = 'stacked';
    else if (['scatterplot', 'bubble'].includes(type) && secMeas && !view.grain) kind = 'scatter';
    else if (type === 'bullet' && secMeas && !view.grain && sameUnit(fmt, formatOf(secMeas))) kind = 'bullet';
    else if (secMeas) kind = 'combo';
    else if (['donut', 'pie'].includes(type)) {
      // Shares need non-negative parts, so returns that push a slice below zero are drawn as bars.
      kind = isTotal(meas) && split.current.length && view.current.every((v) => (v ?? 0) >= 0) ? 'donut' : 'ranked';
    } else kind = plainKind();

    const shape = { split, aggregate };
    const wide = slot === 'primary';
    let extra = null;
    if (kind === 'heatmap') {
      // Time runs from left to right.
      const [colDim, rowDim] = timeGrain(dim2, rows[0]?.[dim2]) && !view.grain ? [dim2, dim] : [dim, dim2];
      extra = { ...buildMatrixView({ ...shape, rowDim, colDim, maxCols: wide ? 6 : 4 }), colDim };
    } else if (kind === 'waterfall') {
      extra = buildBridgeView({ ...shape, dimension: dim, limit: wide ? 6 : 3 });
    } else if (kind === 'stacked') {
      extra = buildStackView({ ...shape, dimension: dim, stackBy: dim2, limit: 6, parts: wide ? 5 : 3 });
      const names = extra.series.map((x) => x.name);
      const colors = stableColors(names, donutOrder({ mAn, dim: dim2, meas, split, aggregateBy }), paletteFrom(ch.color));
      extra.series.forEach((x, i) => { x.color = x.name === 'Other' ? '#A9B8CB' : colors[i]; });
      if (extra.series.some((x) => x.values.some((v) => v < 0))) kind = plainKind();
    }

    // Both measures on the same axis labels; a missing bucket stays empty.
    let second = null;
    if (['combo', 'scatter', 'bullet'].includes(kind)) {
      const other = buildChartView({ split, dimension: dim, aggregate: aggregateBy(secMeas), limit: Infinity });
      const at = new Map(other.labels.map((l, i) => [l, other.current[i]]));
      second = {
        name: nameOf(secMeas),
        values: view.labels.map((l) => at.get(l) ?? null),
        fmt: formatOf(secMeas),
      };
    }
    // Only zeros here: say so instead of drawing an empty axis.
    const drawn = [...(view?.current || []), ...(view?.prior || []), ...(second?.values || [])];
    if (kind !== 'table' && drawn.length && drawn.every((v) => !v)) {
      return { ...base, kind: 'empty', message: `${measLabel} is zero in all records shown` };
    }
    // How a second measure is drawn: as a line, as columns beside the first, or stacked on it.
    const pair = type === 'stacked_bar_column' && isTotal(meas) && isTotal(secMeas) ? 'stack' : /combination|line|area/.test(type) || !sameUnit(fmt, second?.fmt) ? 'line' : 'side';
    const style = type === 'line' || type === 'area' ? 'line' : type === 'bar_column' ? 'column' : 'column_line';

    // The header already names the dashboard currency.
    const unit = fmt.kind === 'currency' ? (currencyCode === currency ? '' : currencyCode) : fmt.kind === 'percent' ? '%' : fmt.unit || '';
    const shownNote = {
      donut: `Share of total${type === 'pie' ? ` ${formatAxisOrTooltipValue((view?.current || []).reduce((a, v) => a + (v || 0), 0), fmt, { includeSymbol: false })}` : ''}, ${split.cyLabel}`,
      heatmap: `${measLabel}, ${split.cyLabel} · darker = higher`,
      waterfall: extra?.start > 0 ? `Scale starts at ${formatAxisOrTooltipValue(extra.start, fmt, { includeSymbol: false })}` : '',
      stacked: split.cyLabel,
      bullet: '% of target',
      scatter: split.cyLabel,
    }[kind] || '';
    const cutNote = kind !== 'waterfall' && view && view.total > view.shown ? `${ch.rankMode === 'bottom5' ? 'Bottom' : 'Top'} ${view.shown} of ${view.total}` : '';
    return {
      ...base, kind, type, style, pair, view, extra, fmt, measLabel, growthOptions, secMeas, second, aggregateBy, formatOf, isTotal,
      note: [{ AVG: 'Average per record', MIN: 'Lowest record', MAX: 'Highest record' }[ch.aggregation_chosen && spec.mode], shownNote, kind === 'bullet' ? '' : unit, kind === 'heatmap' ? '' : cutNote].filter(Boolean).join(' · '),
    };
  };

  /** Slice names by size without any filter, so filtering never repaints a slice. */
  const donutOrder = ({ mAn, dim, meas, split, aggregateBy }) => buildChartView({
    split: splitCurrentPrior(sampleRowsOf(mAn), split.fields), dimension: dim, aggregate: aggregateBy(meas), limit: Infinity,
  }).labels;

  /** Largest five slices plus the rest, with share and growth. */
  const donutSlices = (model) => {
    const { split, dim, ch, fields, meas, measLabel, growthOptions } = model;
    const { mode, additive } = resolveChartSeriesAggregation(meas, fields[meas], ch);
    const full = buildChartView({ split, dimension: dim, aggregate: model.aggregateBy(meas), limit: Infinity, name: measLabel, growthOptions });
    const items = full.labels.map((name, i) => ({
      name, value: full.current[i] ?? 0, prior: full.prior[i] ?? 0, raw: full.rawValues[i], growth: full.growth[i],
    }));
    let slices = items.filter((it) => it.value > 0);
    if (slices.length > 6 && (mode === 'SUM' || additive)) {
      const rest = slices.slice(5);
      const add = (key) => rest.reduce((a, r) => a + r[key], 0);
      const other = buildKpiView({
        name: measLabel, split: { current: [add('value')], prior: [add('prior')] }, evalFn: ([v]) => v, ...growthOptions,
      });
      slices = [...slices.slice(0, 5), { name: `Other (${rest.length})`, value: add('value'), raw: rest.flatMap((r) => r.raw), growth: other.growth }];
    }
    const total = slices.reduce((a, x) => a + x.value, 0);
    const colors = stableColors(slices.map((x) => x.name), donutOrder(model), paletteFrom(ch.color));
    return { total, slices: slices.map((x, i) => ({ ...x, color: colors[i], share: total ? (x.value / total) * 100 : 0 })) };
  };

  const renderChartWidget = (cw, defaultColSpan = 6) => {
    const model = buildChartModel(cw, defaultColSpan >= 5 ? 'primary' : 'supporting');
    const { ch, split, rows, title: displayTitle, currencyCode: mCrcy, dim, meas, fields: fieldMetaMapChart } = model;
    const chartColor = ch.color || CY_COLOR;
    const look = lookOf(ch);
    const canCrossFilter = Boolean(dim);
    const ownHeight = sizeOrNull(cw.height);
    const chartHeight = ownHeight ?? (defaultColSpan >= 5 ? 262 : 222);
    const rankMode = ch.rankMode || 'all';

    const pencilBtn = isEditMode ? (
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          openEditor('chart', cw);
        }}
        title="Edit chart configuration"
        aria-label={`Edit ${ch.title || 'chart'}`}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          width: '24px',
          height: '24px',
          borderRadius: '4px',
          border: '1px solid #BFDBFE',
          background: '#EFF6FF',
          color: '#1769C2',
          cursor: 'pointer',
          padding: 0,
        }}
      >
        <Pencil size={12} />
      </button>
    ) : null;

    const cardProps = {
      title: displayTitle,
      subtitle: [ch.card_subtitle, severalModels && sourceName(cw.source_model_id)].filter(Boolean).join(' · '),
      look,
      height: chartHeight,
      // Outside edit mode the rows share the free height, so the whole page fits the window.
      fill: !isEditMode && !ownHeight,
      isEditMode,
      headerExtra: pencilBtn,
      unitNote: model.kind === 'waterfall' ? '' : model.note,
      interactive: canCrossFilter,
      selected: [dim, model.kind === 'heatmap' && model.extra.colDim].some((f) => f && linkedSelections[f]?.length),
    };

    if (model.kind === 'empty') {
      return <ChartCard key={cw.widget_id} {...cardProps} interactive={false} empty={true} emptyMessage={model.message} />;
    }

    if (['trend', 'ranked', 'columns', 'combo'].includes(model.kind)) {
      const { view, fmt, type, style, second } = model;
      const opts = {
        cyLabel: split.cyLabel, pyLabel: split.pyLabel, fmt, currency: mCrcy, color: chartColor, style, area: type === 'area',
        pair: model.pair,
        name: model.measLabel, secondName: second?.name, second: second?.values, secondFmt: second?.fmt,
        wide: defaultColSpan >= 5,
      };
      const build = {
        ranked: buildRankedComparison, columns: buildColumnComparison, trend: buildTrendComparison, combo: buildMeasureCombo,
      }[model.kind];
      const labelFmts = second ? [fmt, second.fmt] : [fmt, fmt];
      const option = scaleOption(withAxes(withDataLabels(build(view, opts), look.dataLabelsVisible, labelFmts), look), scale);
      return (
        <ChartCard
          key={cw.widget_id}
          {...cardProps}
          sacType={type}
          legend={legendFor(model.kind, view, opts)}
          option={option}
          onChartClick={canCrossFilter ? (p) => toggleLinkedCategory(dim, view.rawValues[p?.dataIndex]) : null}
        />
      );
    }

    if (['heatmap', 'waterfall', 'stacked', 'scatter', 'bullet'].includes(model.kind)) {
      const { view, extra, fmt, second, growthOptions } = model;
      const opts = {
        cyLabel: split.cyLabel, pyLabel: split.pyLabel, fmt, currency: mCrcy, color: chartColor, wide: defaultColSpan >= 5, text: scale.text,
        name: model.measLabel, secondName: second?.name, second: second?.values, secondFmt: second?.fmt, area: model.type === 'stacked_area',
        colors: heatRamp(ch.color), labels: look.dataLabelsVisible !== false,
        growthOf: (value, prior) => growth(model.measLabel, value, prior, growthOptions),
      };
      const [option, legend, clickDim, raws] = {
        heatmap: () => [buildHeatMap(extra, opts), null, extra.colDim, (p) => extra.colRaws[p.value?.[0]]],
        waterfall: () => [buildWaterfall(extra, opts), bridgeLegend(extra, fmt), dim, (p) => extra.rawValues[p.dataIndex]],
        stacked: () => [
          buildStacked(extra, opts), extra.series.map(({ name, color }) => ({ name, color })), dim, (p) => extra.rawValues[p.dataIndex],
        ],
        scatter: () => [buildScatter(view, opts), null, dim, (p) => view.rawValues[p.dataIndex]],
        bullet: () => [buildBullet(view, opts), bulletLegend(model.measLabel, second?.name, chartColor), dim, (p) => view.rawValues[p.dataIndex]],
      }[model.kind]();
      return (
        <ChartCard
          key={cw.widget_id}
          {...cardProps}
          sacType={model.type}
          legend={legend}
          minHeight={model.kind === 'heatmap' ? Math.round((model.extra.rows.length * 28 + 26) * scale.text) : undefined}
          option={scaleOption(withAxes(model.kind === 'scatter' ? option : withDataLabels(option, look.dataLabelsVisible, [fmt]), look), scale)}
          onChartClick={canCrossFilter ? (p) => {
            const picked = raws(p);
            if (picked?.length) toggleLinkedCategory(clickDim, picked);
          } : null}
        />
      );
    }

    if (model.kind === 'donut') {
      const { slices, total } = donutSlices(model);
      const { fmt } = model;
      return (
        <ChartCard key={cw.widget_id} {...cardProps} sacType={model.type}>
          <div className="sac-donut-split">
            <div className="sac-donut-plot">
              <EChart
                option={scaleOption(withDataLabels(buildShareDonut(slices, formatAxisOrTooltipValue(total, fmt, { includeSymbol: false }), fmt, mCrcy, model.type === 'pie'), look.dataLabelsVisible), scale)}
                onEvents={{ click: (p) => toggleLinkedCategory(dim, slices[p?.dataIndex]?.raw) }}
              />
            </div>
            <div className="sac-donut-legend is-wide">
              {slices.map((x) => (
                <button key={x.name} type="button" className="sac-donut-leg-row" onClick={() => toggleLinkedCategory(dim, x.raw)}>
                  <span className="sac-leg-swatch" style={{ background: x.color }} />
                  <span className="sac-leg-text">
                    <span className="sac-leg-name" title={x.name}>{x.name}</span>
                    <span className="sac-leg-val">{x.share.toFixed(1)}% · {formatAxisOrTooltipValue(x.value, fmt, { includeSymbol: false })}</span>
                  </span>
                  <span className={`sac-leg-growth ${x.growth.status}`}>{x.growth.label}</span>
                </button>
              ))}
            </div>
          </div>
        </ChartCard>
      );
    }

    if (ch.chart_type === 'table') {
      const { secMeas } = model;
      const maxDimCols = defaultColSpan <= 4 ? 1 : 2;
      const tableDims = (ch.dimensions || []).slice(0, maxDimCols);
      const fieldMetaMap = fieldMetaMapChart;
      const labelFor = (f) => (f === FORMULA_MEASURE || (fieldMetaMap[f]?.label && !/^[A-Z0-9_]+$/i.test(fieldMetaMap[f].label))
        ? fieldMetaMap[f].label
        : humanizeTechnicalField(f));
      const valueOf = model.aggregateBy(meas);
      const secondOf = secMeas && model.aggregateBy(secMeas);
      const isAdditive = model.isTotal(meas);
      const hasYoY = split.prior.length > 0;
      const keyOf = (r) => tableDims.map((d) => String(r[d] ?? '—')).join(' | ');
      const groupRows = (list) => {
        const map = new Map();
        list.forEach((r) => map.set(keyOf(r), [...(map.get(keyOf(r)) || []), r]));
        return map;
      };
      const priorGroups = groupRows(split.prior);
      const totalMeas = valueOf?.(rows) ?? 0;
      const line = (bucket, prior) => ({
        [meas]: valueOf?.(bucket) ?? null,
        ...(secMeas ? { [secMeas]: secondOf(bucket) } : {}),
        ...(isAdditive && totalMeas ? { __sharePct: (valueOf(bucket) / totalMeas) * 100 } : {}),
        ...(hasYoY ? { __yoyPct: growth(displayTitle, valueOf?.(bucket), prior?.length ? valueOf?.(prior) : null, model.growthOptions).pct } : {}),
      });
      const byName = (a, b) => String(a[tableDims[0]]).localeCompare(String(b[tableDims[0]]), undefined, { numeric: true });
      const all = [...groupRows(rows)].map(([key, bucket]) => ({ ...Object.fromEntries(tableDims.map((d) => [d, bucket[0]?.[d] ?? '—'])), ...line(bucket, priorGroups.get(key)) }));
      const highest = (a, b) => (b[meas] ?? -Infinity) - (a[meas] ?? -Infinity);
      const tableRows = all.sort((a, b) => (rankMode === 'bottom5' ? -1 : 1) * highest(a, b)).slice(0, rankMode === 'all' ? 10 : ch.rankCount || 5);
      const order = { value_asc: (a, b) => -highest(a, b), name_asc: byName, name_desc: (a, b) => -byName(a, b) }[ch.sortBy];
      if (order) tableRows.sort(order);
      if (tableDims.length > 0 && tableRows.length > 1) {
        // The last line is calculated from the records behind the lines shown, so a ratio is right there as well.
        const shown = new Set(tableRows.map(keyOf));
        const behind = (list) => list.filter((r) => shown.has(keyOf(r)));
        tableRows.push({ __isTotal: true, ...Object.fromEntries(tableDims.map((d, i) => [d, i === 0 ? 'Total' : ''])), ...line(behind(rows), behind(split.prior)) });
      }

      const showSecInTable = Boolean(secMeas && defaultColSpan >= 6);
      const showShareInTable = Boolean(tableDims.length > 0 && isAdditive);
      const showYoyInTable = Boolean(hasYoY && tableDims.length > 0 && (defaultColSpan >= 6 || !showSecInTable));

      const cols = [
        ...tableDims.map((f) => ({ key: f, label: labelFor(f), align: 'left', numeric: false })),
        {
          key: meas,
          label: labelFor(meas),
          align: 'right',
          numeric: true,
          render: (v) => formatAxisOrTooltipValue(v, model.fmt, { includeSymbol: false }),
        },
        ...(showSecInTable ? [{
          key: secMeas,
          label: labelFor(secMeas),
          align: 'right',
          numeric: true,
          render: (v) => formatAxisOrTooltipValue(v, model.formatOf(secMeas), { includeSymbol: false }),
        }] : []),
        ...(showShareInTable ? [{
          key: '__sharePct',
          label: 'Share %',
          align: 'right',
          numeric: true,
          render: (v) => (v !== undefined && v !== null ? `${Number(v).toFixed(1)}%` : '—'),
        }] : []),
        ...(showYoyInTable ? [{
          key: '__yoyPct',
          label: model.fmt.kind === 'percent' ? 'YoY pp' : 'YoY %',
          align: 'right',
          numeric: true,
          render: (v) => {
            const unit = model.fmt.kind === 'percent' ? ' pp' : '%';
            if (v === null || v === undefined || !Number.isFinite(v)) return '—';
            const cls = v > 0 ? 'pos' : v < 0 ? 'neg' : '';
            return <span className={`sac-cond-badge ${cls}`}>{v > 0 ? '+' : ''}{Number(v).toFixed(1)}{unit}</span>;
          },
        }] : []),
      ];

      return (
        <AnalyticalTable
          key={cw.widget_id}
          title={displayTitle}
          height={ownHeight ? chartHeight : 'auto'}
          columns={cols}
          rows={tableRows}
          headerExtra={pencilBtn}
        />
      );
    }

    return null;
  };

  /** Value, prior year and growth of one KPI, shared by the screen and the PowerPoint export. */
  const buildKpiModel = (kw) => {
    const k = kw.kpi;
    const split = splitForWidget(kw.source_model_id, k);
    const rows = split.current;
    const mAn = getAnalysisForModel(kw.source_model_id);
    const mObj = k.formula_text ? formulaField({ formula: k.formula_text, label: k.kpi_name, format: k.formula_format, unit: k.unit }, mAn?.classified_model?.fields || []) : (mAn?.classified_model?.measures || []).find((m) => m.technical_name === k.source_measure);

    const isCurrencyMeasureName = /(ineur|inusd|ingbp|ininr|incompanycodecurrency|intransactioncurrency)$/i.test(String(k.source_measure || ''));
    const isExplicitPctFormula = Boolean(k.formula && String(k.formula).replace(/\s+/g, '').includes('*100'));
    const isPct = (k.format_hint === 'percent' || isExplicitPctFormula) && !(isCurrencyMeasureName && !isExplicitPctFormula);
    const isPctKpi = isPct || mObj?.semantic_type === 'ratio' || String(k.kpi_name || '').includes('%');
    const isQtyKpi = !isPctKpi && (k.format_hint === 'quantity' || mObj?.semantic_type === 'quantity' || Boolean(k.unit_field || mObj?.unit_field));
    const isCurrKpi = !isPctKpi && !isQtyKpi && (k.format_hint === 'currency' || mObj?.semantic_type === 'currency' || Boolean(k.currency_field || mObj?.currency_field));

    let kpiUnit = '';
    if (isPctKpi) {
      kpiUnit = '%';
    } else if (isCurrKpi) {
      const fixedUnit = String(k.unit || mObj?.unit || '').trim().toUpperCase();
      if (fixedUnit && fixedUnit.length <= 6) {
        kpiUnit = fixedUnit;
      } else {
        const cField = k.currency_field || mObj?.currency_field;
        const distinctCurrs = cField
          ? Array.from(new Set(rows.map((r) => String(r?.[cField] || '').trim().toUpperCase()).filter(Boolean)))
          : [];
        // Preserve single verified document currency; omit badge instead of showing MIXED/UNKNOWN
        kpiUnit = distinctCurrs.length === 1 ? distinctCurrs[0] : '';
      }
    } else if (isQtyKpi) {
      const fixedUnit = String(k.unit || mObj?.unit || '').trim().toUpperCase();
      const uField = k.unit_field || mObj?.unit_field;
      const distinctUnits = uField
        ? Array.from(new Set(rows.map((r) => String(r?.[uField] || '').trim().toUpperCase()).filter(Boolean)))
        : [];
      kpiUnit = fixedUnit || (distinctUnits.length === 1 ? distinctUnits[0] : '');
    } else if (k.unit && k.unit.length <= 6) {
      kpiUnit = String(k.unit).toUpperCase();
    }

    const kpiCurrencyForFmt = isCurrKpi ? (kpiUnit || currency) : '';
    const kind = isPct ? 'percent' : isCurrKpi ? 'currency' : 'number';
    const fmtKpiNum = (v) => (k.number_format ? formatAxisOrTooltipValue(v, { kind, currency: kpiCurrencyForFmt, ...k.number_format }, { includeSymbol: false }) : (
      isPct
        ? `${v.toFixed(1)}%`
        : (isCurrKpi
          ? fmtCompactCurrency(v, kpiCurrencyForFmt)
          : (Math.abs(v) >= 10000 ? fmtCompactCurrency(v, '') : fmtNumber(v, Number.isInteger(v) ? 0 : 1)))
    ));

    const intel = k.intelligence_decision || null;
    const llmDir = kw.edited?.trend_direction
      || (intel?.business_direction && intel.business_direction !== 'unclassified' ? intel.business_direction : null);
    const result = evaluateKpiWithStatus(rows, k, mObj);
    const { value, prior, growth: change } = buildKpiView({
      name: k.kpi_name,
      split,
      evalFn: (set) => evalKpiValue(set, k, mObj),
      isPercentMetric: isPct,
    });
    const hasValue = value !== null && value !== undefined;
    return {
      kw, k, mObj, split, kind, currency: isCurrKpi ? kpiUnit : '', result, value, llmDir, intel,
      name: k.kpi_name,
      unit: isPct ? '' : kpiUnit,
      formatted: hasValue ? fmtKpiNum(value) : 'Unavailable',
      priorText: k.show_prior === false ? '' : prior === null || prior === undefined ? 'No prior year data' : `PY ${fmtKpiNum(prior)}`,
      change,
      // A change that rounds to zero gets a level arrow, so it never contradicts "0.0%".
      arrow: hasValue && change.label ? {
        history: monthlyGrowth(split, (set) => evalKpiValue(set, k, mObj), isPct),
        direction: Math.sign(Number.parseFloat(change.label)),
      } : null,
    };
  };

  // Customers never see a chart that has no calculation; Edit Mode shows it with the reason.
  const canCalculate = (cw) => {
    const { ch, fields, meas } = buildChartModel(cw);
    return ch.chart_type === 'table' || !fields[meas] || resolveChartSeriesAggregation(meas, fields[meas], ch).mode !== 'UNVERIFIED';
  };
  const layers = groupAnalyticalChartsByStoryLayer(isEditMode ? visibleCharts : visibleCharts.filter(canCalculate), {
    getChartType: (cw) => {
      const type = cw.chart?.chart_type ?? '';
      return type === 'table' ? '' : type; // the AI never suggests a table, so this one was chosen by the user
    },
    getStoryLayer: (cw) => cw.chart?.story_layer ?? null,
  });
  const allCharts = [...layers.primaryCharts, ...layers.supportingCharts];
  const oneRow = scale.oneRow && allCharts.length === 3;
  const primaryCharts = oneRow ? [] : layers.primaryCharts;
  const supportingCharts = oneRow ? allCharts : layers.supportingCharts;
  const chartDiag = layers.diagnostics;
  // Two charts next to each other are as wide as those in the top row and are drawn the same way.
  const supportSlot = supportingColumns(supportingCharts.length) <= 2 ? 5 : 4;
  const spanOf = (cw) => sizeOrNull(cw.colSpan);
  const ownWidths = allCharts.some(spanOf);
  const standardSpan = (cw) => 12 / (primaryCharts.includes(cw) ? primaryCharts.length : supportingColumns(supportingCharts.length));

  /** What each filter chip shows when nothing is picked, as in "Year: 2026 vs 2025". */
  const filterDefaultText = (flt) => {
    // With several models, the period of the one that has data for most months.
    const splits = (activeDash?.source_models || []).map(splitForModel).filter((x) => x.cyYear && x.cyYear === primarySplit.cyYear);
    const monthsIn = (x) => new Set(x.current.map((r) => monthOf(r?.[x.fields?.monthField])).filter(Boolean)).size;
    const widest = splits.reduce((a, b) => (monthsIn(b) > monthsIn(a) ? b : a), primarySplit);
    if (flt.grain === 'year' && primarySplit.cyYear) {
      return primarySplit.prior.length ? `${primarySplit.cyYear} vs ${primarySplit.cyYear - 1}` : String(primarySplit.cyYear);
    }
    if (flt.grain === 'year_month' && primarySplit.cyYear) return `${monthRangeLabel(widest, widest.fields)} ${primarySplit.cyYear}`;
    return flt.grain === 'month' ? monthRangeLabel(widest, widest.fields) : 'All';
  };
  const filterOptionText = (flt, value) => (flt.grain === 'year_month' ? `${MONTHS[monthOf(value) - 1]} ${String(value).slice(0, 4)}` : flt.grain === 'month' && monthOf(value) ? MONTHS[monthOf(value) - 1] : String(value));
  const filterText = (flt) => {
    const val = activeFilters[flt.id];
    if (flt.controlType === 'date_range' && (val?.start || val?.end)) return val?.start || val?.end ? `${val.start || '…'} to ${val.end || '…'}` : 'All';
    if (flt.grain === 'year' || !isPicked(val)) return filterDefaultText(flt);
    const list = [val].flat().map((v) => filterOptionText(flt, v));
    return list.length > 2 ? `${list.length} selected` : list.join(', ');
  };

  const fieldName = (field) => businessLabel(field, (activeDash?.source_models || []).flatMap((id) => modelOf(id)?.fields || []).find((f) => f.technical_name === field));

  const insightText = (() => {
    const lead = activeDash?.kpi_widgets?.length ? buildKpiModel(activeDash.kpi_widgets[0]) : null;
    const parts = [];
    if (lead?.change.label) {
      const { pct, label: change } = lead.change;
      const verb = pct > 0 ? 'grew' : 'declined';
      parts.push(pct ? `${lead.name} ${verb} ${change.replace(/^[+-]/, '')} year over year` : `${lead.name} remained flat year over year`);
    }
    const ranked = [...primaryCharts, ...supportingCharts]
      .map((cw) => buildChartModel(cw, 'primary'))
      .find((m) => ['ranked', 'columns', 'donut'].includes(m.kind) && ['all', undefined].includes(m.ch.rankMode));
    if (ranked && ranked.fields[ranked.meas]?.additivity === 'additive') {
      const total = sumField(ranked.split.current, ranked.meas);
      const top = ranked.view.current[0];
      if (total > 0 && top > 0 && ranked.view.labels.length > 1) {
        parts.push(`${ranked.view.labels[0]} contributed ${((top / total) * 100).toFixed(1)}% of ${ranked.measLabel}, the largest share by ${businessLabel(ranked.dim, ranked.fields[ranked.dim])}`);
      }
    }
    return parts.join('. ');
  })();

  /** The dashboard as it is now, with every change, as a build plan for SAP Analytics Cloud. */
  const storyBlueprint = () => {
    const calc = (field, ch, fields) => {
      const { mode, formula } = resolveChartSeriesAggregation(field, fields[field], ch);
      return mode === 'FORMULA' ? { formula } : { aggregation: mode };
    };
    const time = (modelId, dims) => Object.fromEntries(dims.map((f) => [f, timeGrain(f, sampleRowsOf(getAnalysisForModel(modelId)).find((r) => r?.[f])?.[f])]).filter(([, g]) => g));
    const drawnAs = ({ kind, type }) => ({
      ranked: 'bar_column', columns: 'bar_column', heatmap: 'heat_map', scatter: 'scatterplot', stacked: type === 'stacked_area' ? type : 'stacked_bar_column',
      trend: ['line', 'area', 'bar_column'].includes(type) ? type : 'combination_column_line', combo: type === 'stacked_bar_column' || type === 'bar_column' ? type : 'combination_column_line',
    }[kind] || type);
    return buildStoryBlueprint({
      dash: { id: dashId, name: activeDash.name, subtitle: dashSubtitle },
      models: activeDash.source_models.map((id) => ({ id, label: sourceName(id), fields: modelOf(id)?.fields || [] })),
      kpis: activeDash.kpi_widgets.map((kw) => {
        const m = buildKpiModel(kw);
        const { k } = m;
        const formula = k.formula && checkFormula(k.formula, modelOf(kw.source_model_id)?.fields || []).formula;
        return {
          id: kw.widget_id, title: m.name, modelId: kw.source_model_id,
          measures: [{ field: k.source_measure, label: m.name, unit: m.kind === 'percent' ? '%' : m.unit, currency: m.currency, ...(formula ? { formula } : { aggregation: m.result.aggregationUsed || k.aggregation || 'SUM' }) }],
          comparison: k.show_prior !== false && m.split.prior.length > 0, filters: k.widget_filters, style: k.look,
          format: { kind: m.kind, currency: m.currency, unit: m.kind === 'percent' ? '%' : m.unit, ...k.number_format },
        };
      }),
      charts: allCharts.map((cw) => {
        const m = buildChartModel(cw, 'primary');
        const { ch, fields, meas } = m;
        const look = lookOf(ch);
        const dims = ['heatmap', 'stacked', 'table', 'empty'].includes(m.kind) ? ch.dimensions || [] : (ch.dimensions || []).slice(0, 1);
        const currencyCode = m.fmt?.kind === 'currency' ? m.currencyCode : '';
        return {
          id: cw.widget_id, title: m.title, subtitle: ch.card_subtitle, modelId: cw.source_model_id,
          type: m.kind === 'empty' ? ch.chart_type : drawnAs(m),
          measures: [meas, m.secMeas].filter(Boolean).map((f) => ({
            field: f, label: f === FORMULA_MEASURE ? ch.formula_label : businessLabel(f, fields[f]), currency: m.formatOf?.(f).kind === 'currency' ? m.currencyCode : '', ...calc(f, ch, fields),
          })),
          dimensions: dims, timeDimension: time(cw.source_model_id, dims),
          comparison: m.kind !== 'table' && Boolean(m.view?.hasPrior) && ['trend', 'ranked', 'columns', 'donut', 'waterfall'].includes(m.kind),
          sort: m.view?.grain ? { by: 'time', direction: 'asc' } : { by: /^name/.test(ch.sortBy || '') ? 'name' : 'value', direction: /asc$/.test(ch.sortBy || '') ? 'asc' : 'desc' },
          top: m.view && !m.view.grain && m.view.total > m.view.shown ? { direction: ch.rankMode === 'bottom5' ? 'bottom' : 'top', count: m.view.shown } : null,
          filters: ch.widget_filters,
          format: { kind: m.fmt?.kind, unit: m.fmt?.kind === 'percent' ? '%' : m.fmt?.unit, currency: currencyCode, ...ch.number_format },
          style: { color: ch.color || CY_COLOR, legendPosition: look.legendPosition || 'top', gridlines: look.gridlines === false ? 'none' : 'horizontal_only', ...look },
          span: spanOf(cw) || standardSpan(cw), height: sizeOrNull(cw.height),
        };
      }),
      filters: acceptedFilterDefs.filter((f) => f.enabled !== false).map((f) => ({
        id: f.filter_id, title: f.label, modelId: f.source_model_id || primaryModelId, field: f.field, granularity: f.grain, controlType: f.controlType,
        selection: { single: 'single', range: 'range' }[f.selectionMode] || 'multiple',
        linked: f.linked_fields || Object.fromEntries(activeDash.source_models.filter((id) => id !== f.source_model_id && modelOf(id)?.fields.some((x) => x.technical_name === f.field)).map((id) => [id, f.field])),
      })),
      createdAt: generatedAt,
    });
  };
  const handleExportBlueprint = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(storyBlueprint(), null, 2)], { type: 'application/json;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${dashId}_blueprint.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportPpt = async () => {
    setIsExporting(true);
    setExportError('');
    try {
      const plain = (cw, slot) => {
        const m = buildChartModel(cw, slot);
        const out = { title: m.title, note: m.note || '', kind: m.kind, color: m.ch.color || CY_COLOR, message: m.message || '', categories: [], series: [], growth: [] };
        const growthOf = (list) => list.map((g) => ({ label: g.label, status: g.status }));
        if (m.kind === 'donut') {
          const { slices } = donutSlices(m);
          return { ...out, style: m.type === 'pie' ? 'pie' : 'column', categories: slices.map((x) => x.name), colors: slices.map((x) => x.color), series: [{ name: m.split.cyLabel, values: slices.map((x) => x.value) }], growth: growthOf(slices.map((x) => x.growth)) };
        }
        if (['trend', 'ranked', 'columns'].includes(m.kind)) {
          return {
            ...out,
            style: m.style,
            categories: m.view.labels,
            series: [
              { name: m.split.cyLabel, values: m.view.current },
              ...(m.view.hasPrior ? [{ name: m.split.pyLabel, values: m.view.prior }] : []),
            ],
            growth: growthOf(m.view.growth),
          };
        }
        if (m.kind === 'empty') return out;
        const label = (v) => formatAxisOrTooltipValue(v, m.fmt, { includeSymbol: false });
        if (m.kind === 'heatmap') {
          const all = m.extra.cells.flat().map((c) => c.value).filter((v) => v !== null);
          const [min, max] = [Math.min(...all), Math.max(...all)];
          return {
            ...out,
            categories: m.extra.cols,
            series: m.extra.rows.map((name, i) => ({ name, values: m.extra.cells[i].map((c) => c.value) })),
            cells: m.extra.cells.map((row) => row.map((c) => (c.value === null ? { text: '' } : { text: label(c.value), ...heatStyle(c.value, min, max, heatRamp(m.ch.color)) }))),
          };
        }
        if (m.kind === 'waterfall') {
          const { steps, start } = m.extra;
          return {
            ...out,
            axis_min: start,
            categories: steps.map((x) => x.label),
            series: [
              { name: 'From', values: steps.map((x) => (x.kind === 'change' ? x.from : 0)) },
              { name: 'To', values: steps.map((x) => x.to) },
            ],
            colors: steps.map((x) => bridgeColor(x, m.ch.color || undefined)),
            growth: steps.map((x) => ({ label: bridgeLabel(x, m.fmt), status: '' })),
          };
        }
        if (m.kind === 'stacked') {
          return { ...out, style: m.type === 'stacked_area' ? 'line' : 'stack', categories: m.extra.labels, series: m.extra.series, colors: m.extra.series.map((x) => x.color) };
        }
        if (m.kind === 'scatter' || m.kind === 'bullet') {
          return {
            ...out,
            categories: m.view.labels,
            series: [{ name: m.measLabel, values: m.view.current }, { name: m.second.name, values: m.second.values }],
            growth: m.kind === 'bullet' ? m.view.current.map((v, i) => ({ label: achieved(v, m.second.values[i]), status: '' })) : [],
          };
        }
        return {
          ...out,
          kind: 'combo',
          style: m.pair === 'line' ? 'column_line' : m.pair,
          categories: m.view.labels,
          series: [
            { name: m.measLabel, values: m.view.current },
            ...(m.second ? [{ name: m.second.name, values: m.second.values }] : []),
          ],
        };
      };
      const defs = acceptedFilterDefs.length ? acceptedFilterDefs.filter((f) => f.enabled !== false) : filterSlots;
      const payload = {
        title: activeDash.name,
        currency,
        filters: defs.map((f) => ({ label: f.displayLabel || f.label, value: filterText(f), highlighted: ['year', 'month', 'year_month'].includes(f.grain) })),
        kpis: (activeDash.kpi_widgets || []).slice(0, 7).map((kw) => {
          const m = buildKpiModel(kw);
          return { title: m.name, value: m.formatted, unit: m.unit, prior: m.priorText, growth: m.change.label, status: m.change.status };
        }),
        charts: [...primaryCharts.map((cw) => plain(cw, 'primary')), ...supportingCharts.map((cw) => plain(cw, supportSlot > 4 ? 'primary' : 'supporting'))],
        subtitle: dashSubtitle,
        insight: insightText ? `${insightText}.` : '',
        primary_count: primaryCharts.length,
        data_label: 'Synthetic sample data, not actual business figures',
      };
      const res = await axios.post(`${apiBase}/api/v2/dashboard-view.pptx`, payload, { responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${activeDash.dashboard_id || 'sac_dashboard'}.pptx`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setExportError(`PowerPoint export failed: ${err.message}`);
    } finally {
      setIsExporting(false);
    }
  };

  if (!activeDash) return null;

  const cellClass = (cw) => `sac-dashboard-chart-cell ${editing?.id === cw.widget_id ? 'is-editing' : ''}`;
  const renderEditor = () => {
    const { kind, id, draft, added } = editing;
    const model = modelOf(draft.source_model_id);
    const shared = {
      draft,
      onChange: (patch) => setEditing((prev) => prev && ({ ...prev, draft: { ...prev.draft, ...patch } })),
      models: addedModelIds.map((m) => ({ id: m, label: sourceName(m) })),
      modelOf,
      rowsOf: (m) => sampleRowsOf(getAnalysisForModel(m)),
      valuesOf: (m, field) => valuesOfField(sampleRowsOf(getAnalysisForModel(m)), field),
      count: editing.ids.length,
      problem: draftProblem(editing, model),
      onApply: applyEditor,
      onCancel: closeEditor,
      onRemove: removeEdited,
    };
    const key = `${kind}-${id}`;
    if (kind === 'filter') return <FilterEditor key={key} {...shared} onReset={added ? null : resetEdited} matchFor={linksFor} />;
    const more = { ...shared, onReset: added ? null : resetEdited, onDuplicate: added ? null : duplicateEdited };
    if (kind === 'kpi') {
      const kw = activeDash.kpi_widgets.find((w) => w.widget_id === id);
      const m = kw && buildKpiModel(kw);
      return <KpiEditor key={key} {...more} formulaResult={m && m.value !== null ? [m.formatted, m.unit].filter(Boolean).join(' ') : ''} />;
    }
    const cw = visibleCharts.find((w) => w.widget_id === id);
    const m = cw && buildChartModel(cw);
    const total = m?.aggregateBy?.(m.meas)?.(m.rows);
    return <ChartEditor key={key} {...more} formulaResult={Number.isFinite(total) ? [formatAxisOrTooltipValue(total, m.fmt, { includeSymbol: false }), m.fmt.kind === 'currency' ? m.currencyCode : '', 'in total'].filter(Boolean).join(' ') : ''} />;
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, width: '100%', height: '100%', overflow: 'hidden' }}>
      <div className="sac-shell" style={{ '--text-scale': scale.text }}>
        <DashboardHeader
          pageTitle={activeDash.name}
          subtitle={dashSubtitle}
          currency={currency}
          modelId={activeModelLabels.join(' + ')}
          isEditMode={isEditMode}
          onToggleEditMode={handleToggleEditMode}
          onBackToWorkflow={() => (hasUnsavedChanges ? setShowUnsavedModal(true) : onBackToCompose())}
          onSave={onSaveDashboard && handleSaveDashboard}
          onOpenSaved={onOpenSaved}
          onToggleBlueprint={() => setShowBlueprint(true)}
          showBlueprint={showBlueprint}
          onExportJson={handleExportBlueprint}
          onExportPdf={handleExportPdf}
          onExportPpt={handleExportPpt}
          isExporting={isExporting}
        />

        {/* User-Configured Dashboard Tabs */}
        {generatedDashboards.length > 1 && <nav className="sac-nav-strip" aria-label="Generated Dashboards">
          <div className="sac-nav-tabs">
            {generatedDashboards.map((d, i) => (
              <button
                key={d.dashboard_id}
                type="button"
                className={`sac-nav-tab ${i === activeIdx ? 'active' : ''}`}
                onClick={() => setActiveIdx(i)}
              >
                {d.name}
              </button>
            ))}
          </div>
        </nav>}

        {isEditMode && (
          <div className="edit-toolbar" role="toolbar" aria-label="Edit dashboard">
            <input
              type="text"
              aria-label="Dashboard name"
              value={activeDash.name}
              onChange={(e) => edit((x) => put(x, 'dashboardSettings', dashId, { ...(x.dashboardSettings[dashId] || {}), name: e.target.value.slice(0, 80) }))}
            />
            {[['kpi', 'KPI'], ['chart', 'Chart'], ['filter', 'Filter']].map(([kind, text]) => (
              <button key={kind} type="button" className="edit-btn" disabled={Boolean(editing)} onClick={() => addWidget(kind)}><Plus size={14} /> {text}</button>
            ))}
            <button type="button" className="edit-icon" title="Undo" aria-label="Undo" disabled={!history.past.length || Boolean(editing)} onClick={() => setHistory(undo)}><Undo2 size={16} /></button>
            <button type="button" className="edit-icon" title="Redo" aria-label="Redo" disabled={!history.next.length || Boolean(editing)} onClick={() => setHistory(redo)}><Redo2 size={16} /></button>
            {(() => {
              const [k, c] = [activeDash.kpi_widgets.length, visibleCharts.length];
              const good = k >= 5 && k <= 6 && c === 4;
              return <span className={`edit-count ${good ? '' : 'is-off'}`}>{k} KPIs, {c} charts{good ? '' : ' (recommended: 5 to 6 KPIs, 4 charts)'}</span>;
            })()}
          </div>
        )}

        <div className="sac-workspace-row">
          <div className={`sac-canvas ${isEditMode ? '' : 'is-fit'} ${isEditMode && editing ? 'has-panel' : ''}`}>
            {acceptedFilterDefs.length > 0 ? (
              <AcceptedFilterBar
                filterDefs={acceptedFilterDefs}
                activeFilters={activeFilters}
                onChangeFilter={(fId, val) => setActiveFilters((p) => ({ ...p, [fId]: val }))}
                onClearFilters={() => {
                  setActiveFilters({});
                  setLinkedSelections({});
                }}
                isEditMode={isEditMode}
                onEditFilter={(flt) => {
                  if (!isEditMode) return;
                  openEditor('filter', activeDash.accepted_filters.find((f) => f.filter_id === flt.filter_id));
                }}
                defaultText={filterDefaultText}
                optionText={filterOptionText}
                apiBase={apiBase}
              />
            ) : (
              <GlobalFilterBar
                slots={filterSlots}
                activeFilters={activeFilters}
                onChangeFilter={(slotId, val) => setActiveFilters((p) => ({ ...p, [slotId]: val }))}
                onClearFilters={() => {
                  setActiveFilters({});
                  setLinkedSelections({});
                }}
                filteredCount={shownRowCount}
                totalCount={allPrimaryRows.length}
              />
            )}

            {activeLinkedCount > 0 && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '6px',
                  padding: '6px 10px',
                  background: '#EAF3FC',
                  border: '1px solid #C8DDF0',
                  borderRadius: '6px',
                  fontSize: '0.72rem',
                  color: '#12345A',
                  marginBottom: '8px',
                }}
              >
                <span style={{ fontWeight: 700 }}>Linked Analysis:</span>
                {Object.entries(linkedSelections).map(([fld, vals]) => (
                  <span
                    key={fld}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '4px',
                      background: '#FFFFFF',
                      border: '1px solid #1769C2',
                      borderRadius: '4px',
                      padding: '2px 6px',
                      fontWeight: 600,
                    }}
                  >
                    {fieldName(fld)}: {linkedLabels(fld, vals)}
                    <button
                      type="button"
                      onClick={() => setLinkedSelections((p) => clearLinkedField(p, fld))}
                      style={{ border: 'none', background: 'none', cursor: 'pointer', color: '#1769C2', padding: 0, fontWeight: 700 }}
                      aria-label={`Clear linked filter ${fld}`}
                    >
                      ×
                    </button>
                  </span>
                ))}
                <button
                  type="button"
                  onClick={() => setLinkedSelections({})}
                  style={{
                    marginLeft: 'auto',
                    border: '1px solid #1769C2',
                    background: '#FFFFFF',
                    color: '#1769C2',
                    borderRadius: '4px',
                    padding: '2px 8px',
                    fontSize: '0.68rem',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  Clear All Linked
                </button>
              </div>
            )}

            {exportError && (
              <div role="alert" className="error-banner">
                <span>{exportError}</span>
                <button type="button" onClick={() => setExportError('')} aria-label="Dismiss"><X size={12} /></button>
              </div>
            )}

            <div className="sac-page-content">
              {activeDash.kpi_widgets?.length > 0 && (
                <KPIGrid count={Math.min(7, activeDash.kpi_widgets.length)}>
                  {activeDash.kpi_widgets.map((kw) => {
                    const { k, result: evalResult, value: displayVal, formatted, unit: kpiUnit, priorText, change, arrow } = buildKpiModel(kw);
                    const unavailableHint = evalResult.status === 'unverified'
                      ? evalResult.reason
                      : (evalResult.status === 'zero_denominator'
                        ? 'The base amount is zero in these records'
                        : (evalResult.status === 'invalid' ? 'Invalid measure definition' : 'Measure unavailable'));

                    return (
                      <div key={kw.widget_id} className={`sac-kpi-cell ${severalModels ? 'has-source' : ''} ${editing?.id === kw.widget_id ? 'is-editing' : ''}`}>
                      <KPICard
                        title={k.kpi_name}
                        value={formatted}
                        unit={kpiUnit === currency ? '' : kpiUnit}
                        comparison={priorText}
                        delta={change.label}
                        growthArrow={arrow}
                        tone={change.status === 'favorable' ? 'positive' : change.status === 'unfavorable' ? 'negative' : 'neutral'}
                        unavailable={displayVal === null}
                        unavailableHint={unavailableHint}
                        isEditMode={isEditMode}
                        source={severalModels ? sourceName(kw.source_model_id) : ''}
                        look={k.look}
                        onEdit={isEditMode ? () => openEditor('kpi', kw) : null}
                      />
                      </div>
                    );
                  })}
                </KPIGrid>
              )}

              {isEditMode && activeDash.kpi_widgets?.length > 0 && (() => {
                const diagnosticItems = activeDash.kpi_widgets.map((kw) => {
                  const k = kw.kpi;
                  const rows = splitForModel(kw.source_model_id).current;
                  const mAn = getAnalysisForModel(kw.source_model_id);
                  const mObj = (mAn?.classified_model?.measures || []).find((m) => m.technical_name === k.source_measure);
                  const ev = evaluateKpiWithStatus(rows, k, mObj);
                  const fr = k.formula_resolution || null;
                  return {
                    kpiName: k.kpi_name,
                    formula: fr?.formula || k.formula || (k.aggregation ? `${k.aggregation}(${k.source_measure})` : null),
                    dependencies: fr?.dependencies?.length ? fr.dependencies : (k.source_measures?.length ? k.source_measures : [k.source_measure].filter(Boolean)),
                    method: fr?.calculation_method || ev.aggregationUsed || 'unresolved',
                    status: fr?.verification_status === 'invalid' ? 'invalid' : ev.status,
                    reason: fr?.rejection_reason || ev.reason || '',
                  };
                });
                return (
                  <KPIDiagnosticPanel items={diagnosticItems} />
                );
              })()}

              {(
                  <div className="sac-analytical-chart-rows">
                    {!isEditMode && primaryCharts.length + supportingCharts.length === 0 && (
                      <div className="sac-card sac-no-charts">
                        <strong>No charts to show yet</strong>
                        <span>The AI did not suggest a chart that fits this model&apos;s fields. Go to AI Steps and analyse the model again, or switch to Edit Mode and add a chart.</span>
                      </div>
                    )}
                    {!chartDiag.isComplete && chartDiag.message && (
                      <div
                        data-testid="chart-contract-diagnostic"
                        style={{
                          padding: '6px 10px',
                          background: '#FEF9EC',
                          border: '1px solid #F3D999',
                          borderRadius: '6px',
                          fontSize: '0.72rem',
                          color: '#7A5410',
                        }}
                      >
                        {chartDiag.message}
                      </div>
                    )}
                    {ownWidths && (
                      <div className="sac-chart-grid">
                        {allCharts.map((cw) => {
                          const span = spanOf(cw) || standardSpan(cw);
                          return (
                            <div key={cw.widget_id} className={cellClass(cw)} style={{ '--span': span }}>
                              {renderChartWidget(cw, span >= 6 ? 6 : 4)}
                            </div>
                          );
                        })}
                      </div>
                    )}
                    {!ownWidths && primaryCharts.length > 0 && (
                      <div
                        className={`sac-primary-chart-row${primaryCharts.length === 1 ? ' single-chart' : ''}`}
                        data-testid="primary-chart-row"
                      >
                        {primaryCharts.map((cw, idx) => (
                          <div key={cw.widget_id} className={cellClass(cw)}>
                            {renderChartWidget(cw, idx === 0 ? 7 : 5)}
                          </div>
                        ))}
                      </div>
                    )}
                    {!ownWidths && supportingCharts.length > 0 && (
                      <div
                        className="sac-supporting-chart-row"
                        style={{ '--support-cols': supportingColumns(supportingCharts.length) }}
                        data-testid="supporting-chart-row"
                      >
                        {supportingCharts.map((cw) => (
                          <div key={cw.widget_id} className={cellClass(cw)}>
                            {renderChartWidget(cw, supportSlot)}
                          </div>
                        ))}
                      </div>
                    )}
                    {isEditMode && (
                      <div className="sac-dashboard-chart-cell">
                        <button
                          type="button"
                          className="sac-add-chart-tile"
                          style={{ width: '100%', minHeight: '64px', flexDirection: 'row' }}
                          onClick={() => addWidget('chart')}
                        >
                          <Plus size={22} />
                          <span>Add Chart</span>
                        </button>
                      </div>
                    )}
                  </div>
              )}

              {insightText && (
                <div className="sac-insight-banner">
                  <span className="sac-insight-label">Key insight</span>
                  <span>{insightText}.</span>
                  <span className="sac-updated">{currency && <span className="sac-updated-currency">All values in {currency} · </span>}Sample data · Updated {generatedAt.toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</span>
                </div>
              )}
            </div>
          </div>
          {isEditMode && editing && renderEditor()}
        </div>
      </div>

      {showBlueprint && (
        <StoryBlueprintViewer blueprint={storyBlueprint()} onDownload={handleExportBlueprint} onClose={() => setShowBlueprint(false)} />
      )}

      {showUnsavedModal && (
        <div
          onClick={handleContinueEditing}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.5)',
            backdropFilter: 'blur(2px)',
            zIndex: 1300,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '16px',
          }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              width: '92vw',
              maxWidth: '430px',
              background: '#FFFFFF',
              borderRadius: '10px',
              boxShadow: '0 20px 44px rgba(15, 23, 42, 0.28)',
              border: '1px solid #DCE7F3',
              overflow: 'hidden',
            }}
          >
            <div style={{ padding: '14px 18px', borderBottom: '1px solid #E2ECF5', background: '#F8FBFF' }}>
              <h3 style={{ margin: 0, fontSize: '0.98rem', color: '#163A5F' }}>Unsaved Dashboard Changes</h3>
            </div>
            <div style={{ padding: '16px 18px', fontSize: '0.84rem', color: '#334155', lineHeight: 1.5 }}>
              You have unsaved edits to the dashboard layout or chart configurations. Would you like to save your changes before switching to View Mode?
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', padding: '12px 18px', borderTop: '1px solid #E2ECF5', background: '#F8FAFC' }}>
              <button
                type="button"
                className="sac-topn-btn"
                onClick={handleContinueEditing}
              >
                Continue Editing
              </button>
              <button
                type="button"
                className="sac-topn-btn"
                style={{ color: '#D14352', borderColor: '#FECACA' }}
                onClick={handleDiscardAndExit}
              >
                Discard
              </button>
              <button
                type="button"
                className="btn-generate"
                style={{ padding: '6px 14px', fontSize: '0.82rem' }}
                onClick={handleSaveAndExit}
              >
                Save
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default GeneratedDashboardsView;
