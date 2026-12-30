import { useState, useMemo } from 'react';
import axios from 'axios';
import { Pencil, Plus, Trash2, X } from 'lucide-react';
import {
  applyGlobalFilters,
  resolveModelSemantics,
  resolveModelDisplayName,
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
  MONTHS, buildBridgeView, buildChartView, buildKpiView, buildMatrixView, buildStackView, growth, monthOf, monthRangeLabel, monthlyGrowth, inPeriod, yearMonthOf, resolvePeriodFields, splitCurrentPrior, timeGrain, visibleDimensions,
} from '../../utils/dashboardViewModel';
import { scaleOption } from '../../utils/chartScale';
import { useDashboardScale } from '../../utils/dashboardScale';
import { groupAnalyticalChartsByStoryLayer, supportingColumns } from '../../utils/chartLayoutContract';
import { CHART_TYPES, chartTypeHint, chartTypeLabel, completeChart, titleForFields } from '../../utils/chartTypes';
import { heatRamp, paletteFrom, withDataLabels } from '../../utils/chartLook';
import {
  evaluateKpiWithStatus,
  evalKpiValue,
  evaluateFormula,
  resolveChartSeriesAggregation,
} from '../../utils/kpiEvaluation';
import {
  businessLabel,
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
import BlueprintViewer from './BlueprintViewer';
import KPIEditorDrawer from './KPIEditorDrawer';
import EChart from '../sac/EChart';

const isPicked = (val) => (Array.isArray(val) ? val.length > 0 : Boolean(val) && val !== 'ALL');

/** Rows for the active dashboard mode: 'exploratory' (synthetic preview) or 'actual' (local SAP rows). */
const sampleRowsOf = (an) => {
  return an?.synthetic_rows?.length
    ? an.synthetic_rows
    : (an?.exploratory_rows || []).filter((r) => r.__lineage === 'synthetic');
};

/** Added charts that saving has not already made part of the dashboard. */
const notYetIn = (widgets = [], added = []) => added.filter((a) => !widgets.some((w) => w.widget_id === a.widget_id));

/** Charts in the order chosen in Edit Mode; the first positions make up the top row. */
const inChosenOrder = (widgets, order) => {
  if (!order?.length) return widgets;
  const sorted = [
    ...order.map((id) => widgets.find((w) => w.widget_id === id)).filter(Boolean),
    ...widgets.filter((w) => !order.includes(w.widget_id)),
  ];
  const lead = Math.min(2, widgets.filter((w) => w.chart?.story_layer === 'primary').length);
  return sorted.map((w, i) => ({ ...w, chart: { ...w.chart, story_layer: i < lead ? 'primary' : 'supporting' } }));
};

/** A width or height set by the user; 'auto' and nothing mean the standard size. */
const chosenSize = (...values) => values.find((v) => v === 'auto' || Number(v) > 0) ?? 'auto';
const sizeOrNull = (...values) => { const v = chosenSize(...values); return v === 'auto' ? null : Number(v); };

/** Look chosen in Edit Mode. Earlier versions stored fixed defaults that were never shown; those are left out. */
const lookOf = (chart) => (chart?.styleOverrides && !('primarySeriesColor' in chart.styleOverrides) ? chart.styleOverrides : {});

const GeneratedDashboardsView = ({
  generatedDashboards = [],
  modelAnalyses = {},
  onBackToCompose,
  onUpdateDashboards = null,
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
  const [editingWidget, setEditingWidget] = useState(null); // { kw, scoredKpi }
  const [localKpiOverrides, setLocalKpiOverrides] = useState(initialView.edits?.localKpiOverrides || {});
  const [editingChart, setEditingChart] = useState(null); // { widget_id, draft }
  const [localChartOverrides, setLocalChartOverrides] = useState(initialView.edits?.localChartOverrides || {});
  const [chartOrderByDash, setChartOrderByDash] = useState(initialView.edits?.chartOrderByDash || {});
  const [chartSizesByDash, setChartSizesByDash] = useState(initialView.edits?.chartSizesByDash || {});
  const [removedChartIdsByDash, setRemovedChartIdsByDash] = useState(initialView.edits?.removedChartIdsByDash || {});
  const [addedChartsByDash, setAddedChartsByDash] = useState(initialView.edits?.addedChartsByDash || {});
  const [savedSnapshot, setSavedSnapshot] = useState({
    localChartOverrides: {},
    localKpiOverrides: {},
    chartOrderByDash: {},
    chartSizesByDash: {},
    removedChartIdsByDash: {},
    addedChartsByDash: {},
    localFilterOverridesByDash: {},
    ...initialView.edits,
  });
  const [localFilterOverridesByDash, setLocalFilterOverridesByDash] = useState(initialView.edits?.localFilterOverridesByDash || {});
  const [editingDashFilter, setEditingDashFilter] = useState(null);

  const addedModelIds = useMemo(() => Object.keys(modelAnalyses), [modelAnalyses]);
  const COLOR_SWATCHES = [CY_COLOR, '#16865B', '#D99A32', '#D14352', '#6366F1', '#0D9488', '#0B2545'];

  const getAnalysisForModel = (modelId) => {
    if (!modelId) return Object.values(modelAnalyses)[0];
    if (modelAnalyses[modelId]) return modelAnalyses[modelId];
    const k = Object.keys(modelAnalyses).find((key) => key.toLowerCase() === String(modelId).toLowerCase());
    return k ? modelAnalyses[k] : Object.values(modelAnalyses)[0];
  };

  const activeDash = generatedDashboards[activeIdx] || generatedDashboards[0];
  const primaryModelId = activeDash?.source_models?.[0] || '';
  const primaryAnalysis = getAnalysisForModel(primaryModelId);
  const activeModelLabels = useMemo(() => {
    const ids = activeDash?.source_models || [];
    const labels = ids.map((id) => resolveModelDisplayName(getAnalysisForModel(id)));
    return Array.from(new Set(labels)).filter(Boolean);
  }, [activeDash, modelAnalyses]); // eslint-disable-line react-hooks/exhaustive-deps

  const sem = useMemo(
    () => resolveModelSemantics(primaryAnalysis?.classified_model, { kpis: [] }),
    [primaryAnalysis],
  );
  const allPrimaryRows = useMemo(() => sampleRowsOf(primaryAnalysis), [primaryAnalysis]);
  const filterSlots = useMemo(() => {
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
  }, [allPrimaryRows, primaryAnalysis]);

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

  const acceptedFilterDefs = useMemo(() => {
    const rawAccepted = activeDash?.accepted_filters || [];
    if (!rawAccepted.length) return [];
    const dId = activeDash.dashboard_id;
    const overrides = localFilterOverridesByDash[dId] || {};
    const defs = rawAccepted.map((flt) => {
      const merged = { ...flt, ...(overrides[flt.filter_id] || {}) };
      const field = merged.derivedFromDateField || merged.technicalFieldName;
      const modelRows = merged.source_model_id
        ? sampleRowsOf(getAnalysisForModel(merged.source_model_id))
        : allPrimaryRows;
      const raw = modelRows.map((r) => r?.[field]).filter((v) => String(v ?? '').trim() !== '');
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
  }, [activeDash, localFilterOverridesByDash, allPrimaryRows]); // eslint-disable-line react-hooks/exhaustive-deps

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

        // Prevent filters from affecting unrelated models in multi-model dashboards
        const sameModel = !flt.source_model_id || !modelId || flt.source_model_id.toLowerCase() === String(modelId).toLowerCase();
        const hasField = flt.field && (flt.field in sampleRow);
        if (!sameModel && !hasField) return true;
        if (!hasField) return true;

        if (flt.controlType === 'date_range' && typeof val === 'object') {
          const sDigits = String(val.start || '').replace(/\D/g, '');
          const eDigits = String(val.end || '').replace(/\D/g, '');
          return inPeriod(row?.[flt.field], (d) => (!sDigits || d >= sDigits.slice(0, d.length)) && (!eDigits || d <= eDigits.slice(0, d.length)));
        }
        if (flt.grain === 'year_month') {
          return inPeriod(yearMonthOf(row?.[flt.field]), (d) => [val].flat().includes(d));
        }

        const cellVal = extractGranularVal(row?.[flt.field], flt.derivedGranularity);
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
  const primarySplit = splitForModel(primaryModelId);
  const shownRowCount = primarySplit.current.length + primarySplit.prior.length;

  const activeLinkedCount = countLinkedSelections(linkedSelections);

  const currency = detectCurrency(primarySplit.current.length ? primarySplit.current : allPrimaryRows, sem);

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

  const effectiveBlueprint = (() => {
    const baseBp = activeDash?.blueprint;
    if (!baseBp || typeof baseBp !== 'object') return null;
    const dId = activeDash.dashboard_id;
    const fOverrides = localFilterOverridesByDash[dId] || {};
    const updatedWidgets = (baseBp.widgets || []).map((w) => {
      const chOv = localChartOverrides[w.widgetId];
      if (chOv) {
        const stOv = chOv.styleOverrides || {};
        const nextTitle = chOv.title || w.displayTitle;
        const nextMeasures = [chOv.measure || w.dataBinding?.primaryMeasure, chOv.secondary_measure ?? w.dataBinding?.secondaryMeasure].filter(Boolean);
        const nextDims = chOv.dimensions || w.dataBinding?.selectedDimensions || [];
        return {
          ...w,
          widgetName: nextTitle,
          displayTitle: nextTitle,
          dataBinding: {
            ...(w.dataBinding || {}),
            primaryMeasure: nextMeasures[0] || null,
            secondaryMeasure: nextMeasures[1] || null,
            selectedDimensions: nextDims,
            aggregationMethod: chOv.aggregation || w.dataBinding?.aggregationMethod,
          },
          builderConfig: {
            ...(w.builderConfig || {}),
            chartType: chOv.chart_type || w.builderConfig?.chartType,
            primaryMeasure: nextMeasures[0] || null,
            secondaryMeasures: nextMeasures.slice(1),
            dimensions: nextDims,
            aggregation: chOv.aggregation || w.builderConfig?.aggregation,
            legend: {
              ...(w.builderConfig?.legend || {}),
              visible: chOv.legend_visible ?? w.builderConfig?.legend?.visible ?? true,
              position: chOv.legend_position || w.builderConfig?.legend?.position || 'top',
            },
          },
          styling: w.styling ? {
            ...w.styling,
            general: {
              ...(w.styling.general || {}),
              ...(stOv.backgroundColor ? { chartBackgroundColor: stOv.backgroundColor } : {}),
              ...(stOv.borderRadius !== undefined ? { borderRadius: stOv.borderRadius } : {}),
            },
            title: {
              ...(w.styling.title || {}),
              text: nextTitle,
              ...(stOv.titleColor ? { color: stOv.titleColor } : {}),
              ...(stOv.titleFontSize ? { fontSize: stOv.titleFontSize } : {}),
            },
            dataLabels: {
              ...(w.styling.dataLabels || {}),
              ...(stOv.dataLabelsVisible !== undefined ? { visible: stOv.dataLabelsVisible } : {}),
            },
            legend: {
              ...(w.styling.legend || {}),
              ...(stOv.legendPosition ? { position: stOv.legendPosition, visible: stOv.legendPosition !== 'none' } : {}),
            },
            series: (w.styling.series || []).map((s, idx) =>
              idx === 0 && (stOv.primarySeriesColor || chOv.color)
                ? { ...s, color: stOv.primarySeriesColor || chOv.color, borderColor: stOv.primarySeriesColor || chOv.color }
                : s,
            ),
          } : w.styling,
        };
      }
      const kpiOv = localKpiOverrides[w.widgetId]?.kpi;
      if (kpiOv) {
        return {
          ...w,
          widgetName: kpiOv.kpi_name || w.widgetName,
          displayTitle: kpiOv.kpi_name || w.displayTitle,
          dataBinding: {
            ...(w.dataBinding || {}),
            primaryMeasure: kpiOv.source_measure || w.dataBinding?.primaryMeasure,
            aggregationMethod: kpiOv.aggregation || w.dataBinding?.aggregationMethod,
            formula: kpiOv.formula ?? w.dataBinding?.formula,
          },
        };
      }
      return w;
    });
    const updatedFilters = (baseBp.dashboard?.globalFilters || []).map((f) =>
      f?.filter_id && fOverrides[f.filter_id] ? { ...f, ...fOverrides[f.filter_id] } : f,
    );
    return {
      ...baseBp,
      dashboard: {
        ...(baseBp.dashboard || {}),
        globalFilters: updatedFilters,
      },
      widgets: updatedWidgets,
    };
  })();

  const handleExportBlueprint = () => {
    const bp = effectiveBlueprint;
    if (!bp) return;
    const blob = new Blob([JSON.stringify(bp, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${activeDash.dashboard_id}_sac_blueprint_v${bp.blueprintVersion || '2.0.0'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const hasUnsavedChanges = useMemo(() => {
    const current = {
      localChartOverrides,
      localKpiOverrides,
      chartOrderByDash,
      chartSizesByDash,
      removedChartIdsByDash,
      addedChartsByDash,
      localFilterOverridesByDash,
    };
    return JSON.stringify(current) !== JSON.stringify(savedSnapshot);
  }, [
    localChartOverrides,
    localKpiOverrides,
    chartOrderByDash,
    chartSizesByDash,
    removedChartIdsByDash,
    addedChartsByDash,
    localFilterOverridesByDash,
    savedSnapshot,
  ]);

  const handleToggleEditMode = () => {
    if (!isEditMode) {
      setIsEditMode(true);
      return;
    }
    if (hasUnsavedChanges) {
      setShowUnsavedModal(true);
      return;
    }
    setEditingChart(null);
    setEditingWidget(null);
    setEditingDashFilter(null);
    setIsEditMode(false);
  };

  const handleSaveAndExit = () => {
    const nextSnapshot = {
      localChartOverrides,
      localKpiOverrides,
      chartOrderByDash,
      chartSizesByDash,
      removedChartIdsByDash,
      addedChartsByDash,
      localFilterOverridesByDash,
    };
    if (onUpdateDashboards) {
      onUpdateDashboards((prev) =>
        prev.map((d) => {
          const dId = d.dashboard_id;
          const removed = new Set(removedChartIdsByDash[dId] || []);
          const added = notYetIn(d.chart_widgets, addedChartsByDash[dId]);
          const baseCharts = [...(d.chart_widgets || []).filter((cw) => !removed.has(cw.widget_id)), ...added];
          const orderedCharts = inChosenOrder(baseCharts, chartOrderByDash[dId]);
          const updatedCharts = orderedCharts.map((cw) => {
            const ov = localChartOverrides[cw.widget_id];
            const sz = chartSizesByDash[dId]?.[cw.widget_id];
            return {
              ...cw,
              ...(sz ? { colSpan: sz.colSpan, height: sz.height } : {}),
              chart: ov ? { ...cw.chart, ...ov } : cw.chart,
            };
          });
          const updatedKpis = (d.kpi_widgets || []).map((kw) => {
            const kov = localKpiOverrides[kw.widget_id];
            return kov ? { ...kw, kpi: kov.kpi || kw.kpi } : kw;
          });
          const fOv = localFilterOverridesByDash[dId] || {};
          const updatedFilters = (d.accepted_filters || []).map((f) =>
            fOv[f.filter_id] ? { ...f, ...fOv[f.filter_id] } : f,
          );
          return { ...d, chart_widgets: updatedCharts, kpi_widgets: updatedKpis, accepted_filters: updatedFilters };
        }),
      );
    }
    setSavedSnapshot(nextSnapshot);
    setEditingChart(null);
    setEditingWidget(null);
    setEditingDashFilter(null);
    setShowUnsavedModal(false);
    setIsEditMode(false);
  };

  const handleSaveDashboard = () => {
    if (isEditMode) handleSaveAndExit(); // edits still open belong to what is saved
    onSaveDashboard({
      activeIdx,
      activeFilters,
      linkedSelections,
      generatedAt: generatedAt.toISOString(),
      edits: {
        localChartOverrides, localKpiOverrides, chartOrderByDash, chartSizesByDash, removedChartIdsByDash, addedChartsByDash, localFilterOverridesByDash,
      },
    });
  };

  const handleDiscardAndExit = () => {
    setLocalChartOverrides(savedSnapshot.localChartOverrides || {});
    setLocalKpiOverrides(savedSnapshot.localKpiOverrides || {});
    setChartOrderByDash(savedSnapshot.chartOrderByDash || {});
    setChartSizesByDash(savedSnapshot.chartSizesByDash || {});
    setRemovedChartIdsByDash(savedSnapshot.removedChartIdsByDash || {});
    setAddedChartsByDash(savedSnapshot.addedChartsByDash || {});
    setLocalFilterOverridesByDash(savedSnapshot.localFilterOverridesByDash || {});
    setEditingChart(null);
    setEditingWidget(null);
    setEditingDashFilter(null);
    setShowUnsavedModal(false);
    setIsEditMode(false);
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

  const openChartEditor = (cw) => {
    if (!isEditMode) return;
    const ch = { ...cw.chart, ...localChartOverrides[cw.widget_id] };
    const sz = chartSizesByDash[activeDash?.dashboard_id]?.[cw.widget_id] || {};
    const curIndex = visibleCharts.findIndex((item) => item.widget_id === cw.widget_id);
    const look = lookOf(ch);
    setEditingChart({
      widget_id: cw.widget_id,
      draft: {
        title: buildChartModel(cw).title || '',
        source_model_id: ch.source_model_id ?? cw.source_model_id ?? addedModelIds[0] ?? '',
        chart_type: ch.chart_type ?? 'bar_column',
        measure: ch.measure ?? '',
        secondary_measure: ch.secondary_measure ?? '',
        dimension: ch.dimensions?.[0] || '',
        dimension2: ch.dimensions?.[1] || '',
        aggregation: ch.aggregation ?? 'SUM',
        aggregation_chosen: Boolean(ch.aggregation_chosen),
        rankMode: ch.rankMode ?? 'all',
        colSpan: chosenSize(sz.colSpan, cw.colSpan),
        height: chosenSize(sz.height, cw.height),
        position: curIndex >= 0 ? curIndex + 1 : 1,
        color: ch.color || null,
        backgroundColor: look.backgroundColor,
        titleColor: look.titleColor,
        titleFontSize: look.titleFontSize,
        borderRadius: look.borderRadius,
        dataLabelsVisible: look.dataLabelsVisible,
        legendPosition: look.legendPosition,
      },
    });
  };

  const handleResizeChart = (widgetId, sizePatch) => {
    if (!isEditMode || !activeDash) return;
    const dId = activeDash.dashboard_id;
    setChartSizesByDash((prev) => ({
      ...prev,
      [dId]: {
        ...(prev[dId] || {}),
        [widgetId]: { ...(prev[dId]?.[widgetId] || {}), ...sizePatch },
      },
    }));
  };

  const handleRemoveChart = (widgetId) => {
    if (!isEditMode || !activeDash) return;
    const dId = activeDash.dashboard_id;
    setRemovedChartIdsByDash((prev) => ({
      ...prev,
      [dId]: [...new Set([...(prev[dId] || []), widgetId])],
    }));
  };

  const handleAddChart = () => {
    if (!isEditMode || !activeDash) return;
    const dId = activeDash.dashboard_id;
    const srcId = activeDash.source_models?.[0] || addedModelIds[0] || '';
    const cm = getAnalysisForModel(srcId)?.classified_model;
    const firstMeas = (cm?.measures || []).find((m) => !m.is_hidden && m.calculation?.mode !== 'NONE')?.technical_name || '';
    const firstDim = visibleDimensions(cm)[0]?.technical_name || '';
    const newId = `custom_widget_${Date.now()}`;
    const newWidget = {
      widget_id: newId,
      source_model_id: srcId,
      chart: {
        chart_id: newId,
        chart_type: 'bar_column',
        sac_display_name: 'Bar / Column',
        title: resolveBusinessChartTitle({ chart_type: 'bar_column', measure: firstMeas, dimensions: firstDim ? [firstDim] : [] }, cm) || 'New Custom Chart',
        measure: firstMeas,
        secondary_measure: null,
        dimensions: firstDim ? [firstDim] : [],
        aggregation: 'SUM',
      },
    };
    setAddedChartsByDash((prev) => ({
      ...prev,
      [dId]: [...(prev[dId] || []), newWidget],
    }));
  };

  const visibleCharts = (() => {
    if (!activeDash) return [];
    const dId = activeDash.dashboard_id;
    const removed = new Set(removedChartIdsByDash[dId] || []);
    const added = notYetIn(activeDash.chart_widgets, addedChartsByDash[dId]);
    const combined = [...(activeDash.chart_widgets || []).filter((cw) => !removed.has(cw.widget_id)), ...added];
    return inChosenOrder(combined, chartOrderByDash[dId]);
  })();

  /** Everything needed to draw one chart, shared by the screen and the PowerPoint export. */
  const buildChartModel = (cw, slot = 'supporting') => {
    const ov = localChartOverrides[cw.widget_id] || {};
    const ch = { ...cw.chart, ...ov };
    const sourceId = ch.source_model_id || cw.source_model_id;
    const mAn = getAnalysisForModel(sourceId);
    const split = splitForModel(sourceId);
    const rows = split.current;
    const title = ov.title !== undefined ? ch.title : resolveBusinessChartTitle(ch, mAn?.classified_model);
    const currencyCode = detectCurrency(rows, resolveModelSemantics(mAn?.classified_model, { kpis: [] }));
    const dim = ch.dimensions?.[0];
    const meas = ch.measure;
    const fields = Object.fromEntries((mAn?.classified_model?.fields || []).map((f) => [f.technical_name, f]));
    const base = { cw, ov, ch, mAn, split, rows, title, currencyCode, dim, meas, fields };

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
    const formatOf = (field) => resolveMeasureFormatSpec(
      field, fields[field], /\*\s*100\b/.test(fields[field]?.calculation?.formula || '') ? { ...ch, format_hint: 'percent' } : ch, currencyCode,
    );
    const fmt = formatOf(meas);
    // Only totals can be shown as shares of a whole or stacked on each other.
    const isTotal = (field) => ['SUM', 'COUNT'].includes(resolveChartSeriesAggregation(field, fields[field], ch).mode);
    // A measure that is also a KPI keeps the KPI's name and its view on whether a rise is good.
    const kpiOn = (field) => (activeDash.kpi_widgets || [])
      .find((kw) => kw.source_model_id === sourceId && kw.kpi?.source_measure === field && !kw.kpi.formula)?.kpi;
    const nameOf = (field) => kpiOn(field)?.kpi_name || businessLabel(field, fields[field]);
    const measLabel = nameOf(meas);
    const growthOptions = { isPercentMetric: fmt.kind === 'percent' };
    const view = aggregate && buildChartView({
      split, dimension: dim, aggregate, name: measLabel, growthOptions, rank: ch.rankMode || 'all', limit: ['scatterplot', 'bubble'].includes(type) ? 12 : 5,
    });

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
      ...base, kind, type, style, pair, view, extra, fmt, measLabel, growthOptions, secMeas, second, aggregateBy,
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
    const { mode } = resolveChartSeriesAggregation(meas, fields[meas], ch);
    const full = buildChartView({ split, dimension: dim, aggregate: model.aggregateBy(meas), limit: Infinity, name: measLabel, growthOptions });
    const items = full.labels.map((name, i) => ({
      name, value: full.current[i] ?? 0, prior: full.prior[i] ?? 0, raw: full.rawValues[i], growth: full.growth[i],
    }));
    let slices = items.filter((it) => it.value > 0);
    if (slices.length > 6 && mode === 'SUM') {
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
    const sizeCfg = chartSizesByDash[activeDash.dashboard_id]?.[cw.widget_id] || {};
    const ownHeight = sizeOrNull(sizeCfg.height, cw.height);
    const chartHeight = ownHeight ?? (defaultColSpan >= 5 ? 262 : 222);
    const rankMode = ch.rankMode || 'all';

    const pencilBtn = isEditMode ? (
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          openChartEditor(cw);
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
      const option = scaleOption(withDataLabels(build(view, opts), look.dataLabelsVisible, labelFmts), scale);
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
          option={scaleOption(model.kind === 'scatter' ? option : withDataLabels(option, look.dataLabelsVisible, [fmt]), scale)}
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
      const isAdditive = (ch.aggregation || 'SUM').toUpperCase() === 'SUM';
      const fieldMetaMap = fieldMetaMapChart;
      const labelFor = (f) => fieldMetaMap[f]?.label && !/^[A-Z0-9_]+$/i.test(fieldMetaMap[f].label)
        ? fieldMetaMap[f].label
        : humanizeTechnicalField(f);

      let tableRows = rows;
      let totalMeas = 0;
      const hasYoY = split.prior.length > 0;

      if (tableDims.length > 0 && isAdditive) {
        const groupedMap = new Map();
        rows.forEach((r) => {
          const key = tableDims.map((d) => String(r[d] ?? '—')).join(' | ');
          if (!groupedMap.has(key)) groupedMap.set(key, []);
          groupedMap.get(key).push(r);
        });
        totalMeas = sumField(rows, meas);
        tableRows = Array.from(groupedMap.values()).map((bucket) => {
          const out = {};
          tableDims.forEach((d) => { out[d] = bucket[0]?.[d] ?? '—'; });
          out[meas] = sumField(bucket, meas);
          if (secMeas) out[secMeas] = sumField(bucket, secMeas);
          out.__sharePct = totalMeas !== 0 ? (out[meas] / totalMeas) * 100 : 0;
          if (hasYoY) {
            const key = tableDims.map((d) => String(bucket[0]?.[d] ?? '—')).join(' | ');
            const priorRows = split.prior.filter((r) => tableDims.map((d) => String(r[d] ?? '—')).join(' | ') === key);
            out.__yoyPct = growth(displayTitle, out[meas], sumField(priorRows, meas)).pct;
          }
          return out;
        });
      }

      if (rankMode === 'top5') {
        tableRows = [...tableRows].sort((a, b) => (Number(b?.[meas]) || 0) - (Number(a?.[meas]) || 0)).slice(0, 5);
      } else if (rankMode === 'bottom5') {
        tableRows = [...tableRows].sort((a, b) => (Number(a?.[meas]) || 0) - (Number(b?.[meas]) || 0)).slice(0, 5);
      } else {
        tableRows = [...tableRows].sort((a, b) => (Number(b?.[meas]) || 0) - (Number(a?.[meas]) || 0)).slice(0, 10);
      }

      if (tableDims.length > 0 && isAdditive && tableRows.length > 1) {
        const totalRow = { __isTotal: true };
        tableDims.forEach((d, i) => { totalRow[d] = i === 0 ? 'Total' : ''; });
        totalRow[meas] = tableRows.reduce((s, r) => s + (Number(r[meas]) || 0), 0);
        if (secMeas) totalRow[secMeas] = tableRows.reduce((s, r) => s + (Number(r[secMeas]) || 0), 0);
        totalRow.__sharePct = totalMeas !== 0 ? (totalRow[meas] / totalMeas) * 100 : 100;
        tableRows = [...tableRows, totalRow];
      }

      const showSecInTable = Boolean(secMeas && defaultColSpan >= 6);
      const showShareInTable = Boolean(tableDims.length > 0 && isAdditive);
      const showYoyInTable = Boolean(hasYoY && tableDims.length > 0 && isAdditive && (defaultColSpan >= 6 || !showSecInTable));

      const cols = [
        ...tableDims.map((f) => ({ key: f, label: labelFor(f), align: 'left', numeric: false })),
        {
          key: meas,
          label: labelFor(meas),
          align: 'right',
          numeric: true,
          render: (v) => fmtCompactCurrency(v, mCrcy),
        },
        ...(showSecInTable ? [{
          key: secMeas,
          label: labelFor(secMeas),
          align: 'right',
          numeric: true,
          render: (v) => fmtNumber(v, 2),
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
          label: 'YoY %',
          align: 'right',
          numeric: true,
          render: (v) => {
            if (v === null || v === undefined || !Number.isFinite(v)) return '—';
            const cls = v > 0 ? 'pos' : v < 0 ? 'neg' : '';
            return <span className={`sac-cond-badge ${cls}`}>{v > 0 ? '+' : ''}{Number(v).toFixed(1)}%</span>;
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
    const k = localKpiOverrides[kw.widget_id]?.kpi || kw.kpi;
    const split = splitForModel(kw.source_model_id);
    const rows = split.current;
    const mAn = getAnalysisForModel(kw.source_model_id);
    const mObj = (mAn?.classified_model?.measures || []).find((m) => m.technical_name === k.source_measure);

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
    const fmtKpiNum = (v) => (
      isPct
        ? `${v.toFixed(1)}%`
        : (isCurrKpi
          ? fmtCompactCurrency(v, kpiCurrencyForFmt)
          : (Math.abs(v) >= 10000 ? fmtCompactCurrency(v, '') : fmtNumber(v, Number.isInteger(v) ? 0 : 1)))
    );

    const intel = k.intelligence_decision || null;
    const llmDir = localKpiOverrides[kw.widget_id]?.trend_direction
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
      kw, k, mObj, result, value, llmDir, intel,
      name: k.kpi_name,
      unit: isPct ? '' : kpiUnit,
      formatted: hasValue ? fmtKpiNum(value) : 'Unavailable',
      priorText: prior === null || prior === undefined ? 'No prior year data' : `PY ${fmtKpiNum(prior)}`,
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
      const type = localChartOverrides[cw.widget_id]?.chart_type ?? cw.chart?.chart_type ?? '';
      return type === 'table' ? '' : type; // the AI never suggests a table, so this one was chosen by the user
    },
    getStoryLayer: (cw) => localChartOverrides[cw.widget_id]?.story_layer ?? cw.chart?.story_layer ?? null,
  });
  const allCharts = [...layers.primaryCharts, ...layers.supportingCharts];
  const oneRow = scale.oneRow && allCharts.length === 3;
  const primaryCharts = oneRow ? [] : layers.primaryCharts;
  const supportingCharts = oneRow ? allCharts : layers.supportingCharts;
  const chartDiag = layers.diagnostics;
  // Two charts next to each other are as wide as those in the top row and are drawn the same way.
  const supportSlot = supportingColumns(supportingCharts.length) <= 2 ? 5 : 4;
  const spanOf = (cw) => sizeOrNull(chartSizesByDash[activeDash.dashboard_id]?.[cw.widget_id]?.colSpan, cw.colSpan);
  const ownWidths = allCharts.some(spanOf);
  const standardSpan = (cw) => 12 / (primaryCharts.includes(cw) ? primaryCharts.length : supportingColumns(supportingCharts.length));

  /** What each filter chip shows when nothing is picked, as in "Year: 2026 vs 2025". */
  const filterDefaultText = (flt) => {
    if (flt.grain === 'year' && primarySplit.cyYear) {
      return primarySplit.prior.length ? `${primarySplit.cyYear} vs ${primarySplit.cyYear - 1}` : String(primarySplit.cyYear);
    }
    if (flt.grain === 'year_month' && primarySplit.cyYear) return `${monthRangeLabel(primarySplit, primarySplit.fields)} ${primarySplit.cyYear}`;
    return flt.grain === 'month' ? monthRangeLabel(primarySplit, primarySplit.fields) : 'All';
  };
  const filterOptionText = (flt, value) => (flt.grain === 'year_month' ? `${MONTHS[monthOf(value) - 1]} ${String(value).slice(0, 4)}` : flt.grain === 'month' && monthOf(value) ? MONTHS[monthOf(value) - 1] : String(value));
  const filterText = (flt) => {
    const val = activeFilters[flt.id];
    if (flt.controlType === 'date_range' && (val?.start || val?.end)) return val?.start || val?.end ? `${val.start || '…'} to ${val.end || '…'}` : 'All';
    if (flt.grain === 'year' || !isPicked(val)) return filterDefaultText(flt);
    const list = [val].flat().map((v) => filterOptionText(flt, v));
    return list.length > 2 ? `${list.length} selected` : list.join(', ');
  };

  const fieldName = (field) => businessLabel(field, (primaryAnalysis?.classified_model?.fields || []).find((f) => f.technical_name === field));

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
        subtitle: primaryAnalysis?.dashboard_profile?.subtitle || '',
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

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, width: '100%', height: '100%', overflow: 'hidden' }}>
      <div className="sac-shell" style={{ '--text-scale': scale.text }}>
        <DashboardHeader
          pageTitle={activeDash.name}
          subtitle={primaryAnalysis?.dashboard_profile?.subtitle || ''}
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

        <div className="sac-workspace-row">
          <div className={`sac-canvas ${isEditMode ? '' : 'is-fit'}`}>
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
                  setEditingDashFilter({ ...flt });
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
                    const { k, result: evalResult, value: displayVal, formatted, unit: kpiUnit, priorText, change, arrow, llmDir, intel, mObj } = buildKpiModel(kw);
                    const unavailableHint = evalResult.status === 'unverified'
                      ? evalResult.reason
                      : (evalResult.status === 'zero_denominator'
                        ? 'The base amount is zero in these records'
                        : (evalResult.status === 'invalid' ? 'Invalid measure definition' : 'Measure unavailable'));

                    return (
                      <KPICard
                        key={kw.widget_id}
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
                        onEdit={isEditMode ? () => setEditingWidget({
                          kw,
                          scoredKpi: localKpiOverrides[kw.widget_id] || {
                            kpi: k,
                            decimal_precision: 2,
                            trend_direction: llmDir || 'higher_is_better',
                            comparison_logic: intel?.comparison_metric || 'Period-over-period',
                            // The editor labels this figure as actual data, so it must come from the actual rows.
                            actual_value: evalKpiValue(getAnalysisForModel(kw.source_model_id)?.actual_rows || [], k, mObj),
                          },
                        }) : null}
                      />
                    );
                  })}
                </KPIGrid>
              )}

              {isEditMode && activeDash.kpi_widgets?.length > 0 && (() => {
                const diagnosticItems = activeDash.kpi_widgets.map((kw) => {
                  const k = localKpiOverrides[kw.widget_id]?.kpi || kw.kpi;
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
                            <div key={cw.widget_id} className="sac-dashboard-chart-cell" style={{ '--span': span }}>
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
                          <div key={cw.widget_id} className="sac-dashboard-chart-cell">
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
                          <div key={cw.widget_id} className="sac-dashboard-chart-cell">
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
                          onClick={handleAddChart}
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
        </div>
      </div>

      {showBlueprint && (
        <BlueprintViewer blueprint={effectiveBlueprint} onClose={() => setShowBlueprint(false)} />
      )}

      {isEditMode && editingWidget && (
        <KPIEditorDrawer
          key={editingWidget.kw.widget_id}
          open={true}
          scoredKpi={editingWidget.scoredKpi}
          classifiedModel={modelAnalyses[editingWidget.kw.source_model_id]?.classified_model}
          actualRecords={modelAnalyses[editingWidget.kw.source_model_id]?.actual_rows || []}
          onSave={(updated) => {
            if (!isEditMode) return;
            setLocalKpiOverrides((prev) => ({ ...prev, [editingWidget.kw.widget_id]: updated }));
            setEditingWidget(null);
          }}
          onCancel={() => setEditingWidget(null)}
        />
      )}

      {isEditMode && editingChart && (() => {
        const d = editingChart.draft;
        const srcAnalysis = getAnalysisForModel(d.source_model_id);
        const srcModel = srcAnalysis?.classified_model;
        const srcMeasures = (srcModel?.measures || []).filter((m) => !m.is_hidden && m.calculation?.mode !== 'NONE');
        const srcDims = visibleDimensions(srcModel);
        const updateDraft = (patch) => setEditingChart((prev) => ({ ...prev, draft: { ...prev.draft, ...patch } }));
        const srcFields = { measures: srcMeasures, dimensions: srcDims, rows: sampleRowsOf(srcAnalysis) };
        const asChart = (x) => ({ chart_type: x.chart_type, measure: x.measure, secondary_measure: x.secondary_measure || null, dimensions: [...new Set([x.dimension, x.dimension2])].filter(Boolean) });
        // Fields the type needs are filled in, and the title follows the fields until the user types one.
        const updateFields = (patch) => {
          const chosen = asChart({ ...d, ...patch });
          const next = 'chart_type' in patch ? completeChart(chosen, srcFields) : chosen;
          const before = asChart(d);
          const sameFields = next.measure === before.measure && next.dimensions.join() === before.dimensions.join();
          updateDraft({
            ...patch,
            secondary_measure: next.secondary_measure || '',
            dimension: next.dimensions[0] || '',
            dimension2: next.dimensions[1] || '',
            ...(sameFields || d.titleTyped ? {} : { title: titleForFields(next, srcModel) }),
          });
        };
        const typeHint = chartTypeHint(asChart(d), srcFields);
        // A ratio is always calculated the way the data model says; only totals can be aggregated differently.
        const additive = ['SUM', undefined].includes(srcMeasures.find((m) => m.technical_name === d.measure)?.calculation?.mode);

        return (
          <div
            onClick={() => setEditingChart(null)}
            style={{
              position: 'fixed',
              inset: 0,
              background: 'rgba(15, 23, 42, 0.5)',
              backdropFilter: 'blur(2px)',
              zIndex: 1100,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '16px',
            }}
          >
            <div
              onClick={(e) => e.stopPropagation()}
              style={{
                width: '94vw',
                maxWidth: '520px',
                background: '#FFFFFF',
                borderRadius: '12px',
                boxShadow: '0 20px 44px rgba(15, 23, 42, 0.25)',
                border: '1px solid #DCE7F3',
                overflow: 'hidden',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '14px 18px', borderBottom: '1px solid #E2ECF5', background: '#F8FBFF' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                  <h3 style={{ margin: 0, fontSize: '1rem', color: '#163A5F' }}>Edit Chart Configuration</h3>
                  <div style={{ display: 'inline-flex', background: '#E2ECF5', borderRadius: '6px', padding: '2px' }}>
                    {['builder', 'styling'].map((tabKey) => (
                      <button
                        key={tabKey}
                        type="button"
                        onClick={() => updateDraft({ activeTab: tabKey })}
                        style={{
                          border: 'none',
                          borderRadius: '4px',
                          padding: '4px 10px',
                          fontSize: '0.72rem',
                          fontWeight: 600,
                          cursor: 'pointer',
                          background: (d.activeTab || 'builder') === tabKey ? '#1769C2' : 'transparent',
                          color: (d.activeTab || 'builder') === tabKey ? '#FFFFFF' : '#20364D',
                        }}
                      >
                        {tabKey === 'builder' ? 'Builder' : 'Styling'}
                      </button>
                    ))}
                  </div>
                </div>
                <button type="button" onClick={() => setEditingChart(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#64748B' }}>
                  <X size={18} />
                </button>
              </div>

              {(d.activeTab || 'builder') === 'styling' && (
                <div style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: '12px', maxHeight: '72vh', overflowY: 'auto' }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Background Color (HEX)</label>
                      <input
                        type="color"
                        value={d.backgroundColor || '#FFFFFF'}
                        onChange={(e) => updateDraft({ backgroundColor: e.target.value })}
                        style={{ width: '100%', height: '32px', border: '1px solid #CBD5E1', borderRadius: '4px', padding: '2px', cursor: 'pointer' }}
                      />
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Title Color (HEX)</label>
                      <input
                        type="color"
                        value={d.titleColor || '#0F2747'}
                        onChange={(e) => updateDraft({ titleColor: e.target.value })}
                        style={{ width: '100%', height: '32px', border: '1px solid #CBD5E1', borderRadius: '4px', padding: '2px', cursor: 'pointer' }}
                      />
                    </div>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Title Font Size (px)</label>
                      <select
                        className="demo-search"
                        style={{ width: '100%' }}
                        value={d.titleFontSize || 14}
                        onChange={(e) => updateDraft({ titleFontSize: Number(e.target.value) })}
                      >
                        <option value={12}>12px (Compact)</option>
                        <option value={14}>14px (Standard)</option>
                        <option value={16}>16px (Large)</option>
                      </select>
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Legend Position</label>
                      <select
                        className="demo-search"
                        style={{ width: '100%' }}
                        value={d.legendPosition || 'top'}
                        onChange={(e) => updateDraft({ legendPosition: e.target.value })}
                      >
                        <option value="top">Top</option>
                        <option value="bottom">Bottom</option>
                        <option value="right">Right</option>
                        <option value="none">Hidden</option>
                      </select>
                    </div>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', alignItems: 'center' }}>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Border Radius (px)</label>
                      <select
                        className="demo-search"
                        style={{ width: '100%' }}
                        value={d.borderRadius ?? 10}
                        onChange={(e) => updateDraft({ borderRadius: Number(e.target.value) })}
                      >
                        <option value={0}>0px (Square)</option>
                        <option value={4}>4px (Slight)</option>
                        <option value={10}>10px (Standard)</option>
                        <option value={18}>18px (Round)</option>
                      </select>
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Data Labels</label>
                      <select
                        className="demo-search"
                        style={{ width: '100%' }}
                        value={d.dataLabelsVisible === undefined ? 'auto' : d.dataLabelsVisible ? 'show' : 'hide'}
                        onChange={(e) => updateDraft({ dataLabelsVisible: { show: true, hide: false }[e.target.value] })}
                      >
                        <option value="auto">Automatic</option>
                        <option value="show">Show</option>
                        <option value="hide">Hide</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '6px' }}>Primary Series Color</label>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                      {COLOR_SWATCHES.map((hex) => (
                        <button
                          key={hex}
                          type="button"
                          onClick={() => updateDraft({ color: hex })}
                          aria-label={`Select color ${hex}`}
                          style={{
                            width: '24px',
                            height: '24px',
                            borderRadius: '50%',
                            background: hex,
                            border: (d.color || CY_COLOR) === hex ? '2px solid #0F172A' : '2px solid transparent',
                            cursor: 'pointer',
                          }}
                        />
                      ))}
                      <input
                        type="color"
                        value={d.color || CY_COLOR}
                        onChange={(e) => updateDraft({ color: e.target.value })}
                        title="Custom color"
                        style={{ width: '32px', height: '26px', border: '1px solid #CBD5E1', borderRadius: '4px', padding: 0, cursor: 'pointer' }}
                      />
                    </div>
                  </div>
                </div>
              )}

              {(d.activeTab || 'builder') === 'builder' && (
              <div style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: '12px', maxHeight: '72vh', overflowY: 'auto' }}>
                <div>
                  <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Chart Title</label>
                  <input
                    type="text"
                    className="demo-search"
                    style={{ width: '100%' }}
                    value={d.title}
                    onChange={(e) => updateDraft({ title: e.target.value, titleTyped: true })}
                  />
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Source CDS View (Added Models)</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.source_model_id}
                      onChange={(e) => {
                        const nextSrc = e.target.value;
                        const nextCm = getAnalysisForModel(nextSrc)?.classified_model;
                        const nextMeas = (nextCm?.measures || []).filter((m) => !m.is_hidden && m.calculation?.mode !== 'NONE');
                        const nextDims = visibleDimensions(nextCm);
                        updateDraft({
                          source_model_id: nextSrc,
                          measure: nextMeas.some((m) => m.technical_name === d.measure) ? d.measure : (nextMeas[0]?.technical_name || ''),
                          secondary_measure: nextMeas.some((m) => m.technical_name === d.secondary_measure) ? d.secondary_measure : '',
                          dimension: nextDims.some((x) => x.technical_name === d.dimension) ? d.dimension : (nextDims[0]?.technical_name || ''),
                          dimension2: nextDims.some((x) => x.technical_name === d.dimension2) ? d.dimension2 : '',
                        });
                      }}
                    >
                      {addedModelIds.map((mid) => (
                        <option key={mid} value={mid}>{resolveModelDisplayName(getAnalysisForModel(mid))}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Chart Type</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.chart_type}
                      onChange={(e) => updateFields({ chart_type: e.target.value })}
                    >
                      {CHART_TYPES.map((c) => (
                        <option key={c.id} value={c.id}>{c.label}</option>
                      ))}
                    </select>
                    {typeHint && <div className="sac-rec-hint">{typeHint}</div>}
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Primary Measure</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.measure}
                      onChange={(e) => updateFields({ measure: e.target.value })}
                    >
                      {srcMeasures.map((m) => (
                        <option key={m.technical_name} value={m.technical_name}>{m.label || m.technical_name}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Secondary Measure</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.secondary_measure}
                      onChange={(e) => updateFields({ secondary_measure: e.target.value })}
                    >
                      <option value="">None</option>
                      {srcMeasures.map((m) => (
                        <option key={m.technical_name} value={m.technical_name}>{m.label || m.technical_name}</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Dimension</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.dimension}
                      onChange={(e) => updateFields({ dimension: e.target.value })}
                    >
                      {srcDims.map((x) => (
                        <option key={x.technical_name} value={x.technical_name}>{x.label || x.technical_name}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Second Dimension (heat map, stacked)</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.dimension2 || ''}
                      onChange={(e) => updateFields({ dimension2: e.target.value })}
                    >
                      <option value="">None</option>
                      {srcDims.map((x) => (
                        <option key={x.technical_name} value={x.technical_name}>{x.label || x.technical_name}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Aggregation</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.aggregation}
                      onChange={(e) => updateDraft({ aggregation: e.target.value, aggregation_chosen: true })}
                    >
                      {(additive ? ['SUM', 'AVG', 'COUNT', 'MIN', 'MAX'] : [...new Set([d.aggregation, 'COUNT'])]).map((a) => (
                        <option key={a} value={a}>{a}</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Ranking</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.rankMode || 'all'}
                      onChange={(e) => updateDraft({ rankMode: e.target.value })}
                    >
                      <option value="all">{d.chart_type === 'table' ? 'Top 10' : 'All Categories'}</option>
                      <option value="top5">Top 5</option>
                      <option value="bottom5">Bottom 5</option>
                    </select>
                  </div>

                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Position</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.position || 1}
                      onChange={(e) => updateDraft({ position: Number(e.target.value) })}
                    >
                      {visibleCharts.map((_, idx) => (
                        <option key={idx + 1} value={idx + 1}>Position {idx + 1}</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Width</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.colSpan}
                      onChange={(e) => updateDraft({ colSpan: e.target.value })}
                    >
                      <option value="auto">Standard</option>
                      <option value={4}>1/3 Width</option>
                      <option value={6}>1/2 Width</option>
                      <option value={8}>2/3 Width</option>
                      <option value={12}>Full Width</option>
                    </select>
                  </div>

                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Height</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.height}
                      onChange={(e) => updateDraft({ height: e.target.value })}
                    >
                      <option value="auto">Fit to window</option>
                      <option value={220}>Compact (220px)</option>
                      <option value={260}>Medium (260px)</option>
                      <option value={320}>Tall (320px)</option>
                      <option value={380}>Extra Tall (380px)</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '6px' }}>Series Color</label>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                    {COLOR_SWATCHES.map((hex) => (
                      <button
                        key={hex}
                        type="button"
                        onClick={() => updateDraft({ color: hex })}
                        aria-label={`Select color ${hex}`}
                        style={{
                          width: '24px',
                          height: '24px',
                          borderRadius: '50%',
                          background: hex,
                          border: (d.color || CY_COLOR) === hex ? '2px solid #0F172A' : '2px solid transparent',
                          cursor: 'pointer',
                        }}
                      />
                    ))}
                    <input
                      type="color"
                      value={d.color || CY_COLOR}
                      onChange={(e) => updateDraft({ color: e.target.value })}
                      title="Custom color"
                      style={{ width: '32px', height: '26px', border: '1px solid #CBD5E1', borderRadius: '4px', padding: 0, cursor: 'pointer' }}
                    />
                  </div>
                </div>
              </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', padding: '12px 18px', borderTop: '1px solid #E2ECF5', background: '#F8FAFC' }}>
                <button
                  type="button"
                  className="sac-topn-btn"
                  style={{ color: '#D14352', borderColor: '#FECACA', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                  onClick={() => {
                    if (!isEditMode) return;
                    handleRemoveChart(editingChart.widget_id);
                    setEditingChart(null);
                  }}
                >
                  <Trash2 size={12} /> Remove Chart
                </button>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <button
                    type="button"
                    className="sac-topn-btn"
                    onClick={() => {
                      // Also undoes a look that was saved earlier.
                      setLocalChartOverrides((prev) => ({ ...prev, [editingChart.widget_id]: { color: null, styleOverrides: {}, rankMode: 'all' } }));
                      handleResizeChart(editingChart.widget_id, { colSpan: 'auto', height: 'auto' });
                      setEditingChart(null);
                    }}
                  >
                    Reset
                  </button>
                  <button type="button" className="sac-topn-btn" onClick={() => setEditingChart(null)}>
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="btn-generate"
                    style={{ padding: '6px 14px', fontSize: '0.82rem' }}
                    onClick={() => {
                      if (!isEditMode) return;
                      setLocalChartOverrides((prev) => ({
                        ...prev,
                        [editingChart.widget_id]: {
                          title: d.title,
                          businessTitle: d.title,
                          source_model_id: d.source_model_id,
                          chart_type: d.chart_type,
                          measure: d.measure,
                          secondary_measure: d.secondary_measure || null,
                          dimensions: [...new Set([d.dimension, d.dimension2])].filter(Boolean),
                          aggregation: d.aggregation,
                          aggregation_chosen: d.aggregation_chosen,
                          rankMode: d.rankMode || 'all',
                          color: d.color,
                          legend_position: d.legendPosition || 'top',
                          legend_visible: d.legendPosition !== 'none',
                          styleOverrides: {
                            backgroundColor: d.backgroundColor,
                            titleColor: d.titleColor,
                            titleFontSize: d.titleFontSize,
                            borderRadius: d.borderRadius,
                            dataLabelsVisible: d.dataLabelsVisible,
                            legendPosition: d.legendPosition,
                          },
                          sac_display_name: chartTypeLabel(d.chart_type),
                        },
                      }));
                      handleResizeChart(editingChart.widget_id, {
                        colSpan: d.colSpan,
                        height: d.height,
                      });
                      if (d.position && activeDash) {
                        const dId = activeDash.dashboard_id;
                        const ids = visibleCharts.map((cw) => cw.widget_id);
                        const fromIdx = ids.indexOf(editingChart.widget_id);
                        const toIdx = Math.max(0, Math.min(ids.length - 1, Number(d.position) - 1));
                        if (fromIdx >= 0 && fromIdx !== toIdx) {
                          const next = [...ids];
                          const [moved] = next.splice(fromIdx, 1);
                          next.splice(toIdx, 0, moved);
                          setChartOrderByDash((prev) => ({ ...prev, [dId]: next }));
                        }
                      }
                      setEditingChart(null);
                    }}
                  >
                    Apply Changes
                  </button>
                </div>
              </div>
            </div>
          </div>
        );
      })()}

      {isEditMode && editingDashFilter && (
        <div
          onClick={() => setEditingDashFilter(null)}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.5)',
            backdropFilter: 'blur(2px)',
            zIndex: 1200,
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
              maxWidth: '450px',
              background: '#FFFFFF',
              borderRadius: '10px',
              boxShadow: '0 20px 44px rgba(15, 23, 42, 0.25)',
              border: '1px solid #DCE7F3',
              overflow: 'hidden',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 16px', borderBottom: '1px solid #E2ECF5', background: '#F8FBFF' }}>
              <h3 style={{ margin: 0, fontSize: '0.96rem', color: '#163A5F' }}>Edit Dashboard Filter</h3>
              <button type="button" onClick={() => setEditingDashFilter(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#64748B' }}>
                <X size={16} />
              </button>
            </div>
            <div style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <div>
                <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Filter Title</label>
                <input
                  type="text"
                  className="demo-search"
                  style={{ width: '100%' }}
                  value={editingDashFilter.displayLabel || ''}
                  onChange={(e) => setEditingDashFilter((p) => ({ ...p, displayLabel: e.target.value }))}
                />
              </div>
              <div>
                <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Description</label>
                <input
                  type="text"
                  className="demo-search"
                  style={{ width: '100%' }}
                  value={editingDashFilter.description || ''}
                  onChange={(e) => setEditingDashFilter((p) => ({ ...p, description: e.target.value }))}
                />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                <div>
                  <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Control Type</label>
                  <select
                    className="demo-search"
                    style={{ width: '100%' }}
                    value={editingDashFilter.controlType}
                    onChange={(e) => setEditingDashFilter((p) => ({ ...p, controlType: e.target.value, filterType: e.target.value }))}
                  >
                    <option value="year_selector">Year Selector</option>
                    <option value="month_selector">Month Selector</option>
                    <option value="date_range">Date Range Picker</option>
                    <option value="multi_select_dropdown">Multi-Select Dropdown</option>
                    <option value="searchable_multi_select">Searchable Multi-Select</option>
                    <option value="searchable_lazy_select">Searchable Lazy Selector</option>
                    <option value="geo_selector">Geographic Selector</option>
                    <option value="boolean_toggle">Boolean Toggle</option>
                  </select>
                </div>
                <div>
                  <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Selection Mode</label>
                  <select
                    className="demo-search"
                    style={{ width: '100%' }}
                    value={editingDashFilter.selectionMode}
                    onChange={(e) => setEditingDashFilter((p) => ({ ...p, selectionMode: e.target.value }))}
                  >
                    <option value="single">Single</option>
                    <option value="multi">Multi-Select</option>
                    <option value="range">Range</option>
                  </select>
                </div>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.78rem', fontWeight: 600, color: '#172B45', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={editingDashFilter.enabled !== false}
                  onChange={(e) => setEditingDashFilter((p) => ({ ...p, enabled: e.target.checked }))}
                />
                <span>Filter Enabled on Dashboard</span>
              </label>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', padding: '10px 16px', borderTop: '1px solid #E2ECF5', background: '#F8FAFC' }}>
              <button type="button" className="sac-topn-btn" onClick={() => setEditingDashFilter(null)}>Cancel</button>
              <button
                type="button"
                className="btn-generate"
                style={{ padding: '6px 14px', fontSize: '0.8rem' }}
                onClick={() => {
                  if (!isEditMode || !activeDash) return;
                  const dId = activeDash.dashboard_id;
                  setLocalFilterOverridesByDash((prev) => ({
                    ...prev,
                    [dId]: {
                      ...(prev[dId] || {}),
                      [editingDashFilter.filter_id]: {
                        displayLabel: editingDashFilter.displayLabel,
                        description: editingDashFilter.description,
                        controlType: editingDashFilter.controlType,
                        filterType: editingDashFilter.controlType,
                        selectionMode: editingDashFilter.selectionMode,
                        enabled: editingDashFilter.enabled !== false,
                      },
                    },
                  }));
                  setEditingDashFilter(null);
                }}
              >
                Apply Filter Changes
              </button>
            </div>
          </div>
        </div>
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
