import { useState, useMemo } from 'react';
import { Pencil, Plus, Trash2, X } from 'lucide-react';
import {
  applyGlobalFilters,
  resolveModelSemantics,
  resolveModelDisplayName,
  resolveBusinessChartTitle,
  humanizeTechnicalField,
  groupRowsBy,
  sumField,
  avgField,
  countDistinct,
  detectCurrency,
  fmtCompactCurrency,
  fmtNumber,
  SAC_THEME,
} from '../../utils/sacDashboardMapper';
import {
  toggleLinkedSelection,
  clearLinkedField,
  countLinkedSelections,
  filterRowsByLinkedSelections,
} from '../../utils/linkedAnalysisManager';
import { getKPIStatus } from '../../utils/kpiSemantics';
import { evaluateComparison, resolveKpiComparisonAndHistory } from '../../utils/comparativeAnalytics';
import { groupAnalyticalChartsByStoryLayer } from '../../utils/chartLayoutContract';
import {
  evaluateKpiWithStatus,
  evalKpiValue,
  resolveChartSeriesAggregation,
} from '../../utils/kpiEvaluation';
import {
  resolveFieldDisplayLabel,
  formatSapPeriodLabel,
  resolveChartExecutionStatus,
} from '../../utils/semanticLabels';
import {
  buildColumnOption,
  buildLineOption,
  buildComboOption,
  buildHorizontalBarOption,
  buildStacked100BarOption,
  buildDonutOption,
  buildWaterfallOption,
  resolveMeasureFormatSpec,
  formatAxisOrTooltipValue,
} from '../sac/sacChartOptions';
import DashboardHeader from '../sac/DashboardHeader';
import GlobalFilterBar from '../sac/GlobalFilterBar';
import AcceptedFilterBar from './AcceptedFilterBar';
import KPIGrid from '../sac/KPIGrid';
import KPICard from '../sac/KPICard';
import KPIDiagnosticPanel from './KPIDiagnosticPanel';
import ChartCard from '../sac/ChartCard';
import AnalyticalTable from '../sac/AnalyticalTable';
import DashboardFooter from '../sac/DashboardFooter';
import BlueprintViewer from './BlueprintViewer';
import KPIEditorDrawer from './KPIEditorDrawer';
import ReactECharts from 'echarts-for-react';

const GeneratedDashboardsView = ({
  generatedDashboards = [],
  modelAnalyses = {},
  onBackToCompose,
  onUpdateDashboards = null,
}) => {
  const [activeIdx, setActiveIdx] = useState(0);
  const [isEditMode, setIsEditMode] = useState(false);
  const [showUnsavedModal, setShowUnsavedModal] = useState(false);
  const [lineageMode, setLineageMode] = useState('exploratory'); // actual | exploratory
  const [activeFilters, setActiveFilters] = useState({});
  const [linkedSelections, setLinkedSelections] = useState({});
  const [showBlueprint, setShowBlueprint] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [editingWidget, setEditingWidget] = useState(null); // { kw, scoredKpi }
  const [localKpiOverrides, setLocalKpiOverrides] = useState({});
  const [editingChart, setEditingChart] = useState(null); // { widget_id, draft }
  const [localChartOverrides, setLocalChartOverrides] = useState({});
  const [chartOrderByDash, setChartOrderByDash] = useState({});
  const [chartSizesByDash, setChartSizesByDash] = useState({});
  const [removedChartIdsByDash, setRemovedChartIdsByDash] = useState({});
  const [addedChartsByDash, setAddedChartsByDash] = useState({});
  const [draggedWidgetId, setDraggedWidgetId] = useState(null);
  const [dragOverWidgetId, setDragOverWidgetId] = useState(null);
  const [savedSnapshot, setSavedSnapshot] = useState({
    localChartOverrides: {},
    localKpiOverrides: {},
    chartOrderByDash: {},
    chartSizesByDash: {},
    removedChartIdsByDash: {},
    addedChartsByDash: {},
    localFilterOverridesByDash: {},
  });
  const [localFilterOverridesByDash, setLocalFilterOverridesByDash] = useState({});
  const [editingDashFilter, setEditingDashFilter] = useState(null);

  const addedModelIds = useMemo(() => Object.keys(modelAnalyses), [modelAnalyses]);
  const CHART_TYPE_CHOICES = [
    { id: 'bar_column', label: 'Bar / Column' },
    { id: 'stacked_bar_column', label: 'Stacked Bar / Column' },
    { id: 'line', label: 'Line' },
    { id: 'area', label: 'Area' },
    { id: 'combination_column_line', label: 'Combination Column & Line' },
    { id: 'donut', label: 'Donut' },
    { id: 'pie', label: 'Pie' },
    { id: 'waterfall', label: 'Waterfall' },
    { id: 'table', label: 'Analytical Table' },
  ];
  const COLOR_SWATCHES = ['#1769C2', '#16865B', '#D99A32', '#D14352', '#6366F1', '#0D9488', '#0B2545'];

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
  const allPrimaryRows = useMemo(
    () => (
      lineageMode === 'actual'
        ? (primaryAnalysis?.actual_rows || [])
        : (primaryAnalysis?.synthetic_rows?.length
            ? primaryAnalysis.synthetic_rows
            : (primaryAnalysis?.exploratory_rows || []).filter((r) => r.__lineage === 'synthetic'))
    ),
    [primaryAnalysis, lineageMode],
  );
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
    return rawAccepted.map((flt) => {
      const merged = { ...flt, ...(overrides[flt.filter_id] || {}) };
      const field = merged.derivedFromDateField || merged.technicalFieldName;
      const modelRows = getAnalysisForModel(merged.source_model_id)?.[lineageMode === 'actual' ? 'actual_rows' : 'synthetic_rows'] || allPrimaryRows;
      const opts = Array.from(
        new Set(
          modelRows
            .map((r) => extractGranularVal(r?.[field], merged.derivedGranularity))
            .filter((v) => v !== ''),
        ),
      ).sort();
      return {
        ...merged,
        id: merged.filter_id,
        label: merged.displayLabel,
        field,
        options: opts,
      };
    });
  }, [activeDash, localFilterOverridesByDash, lineageMode, allPrimaryRows]); // eslint-disable-line react-hooks/exhaustive-deps

  const applyAcceptedFiltersToRows = (rows, modelId) => {
    if (!acceptedFilterDefs.length) {
      return applyGlobalFilters(rows, filterSlots, activeFilters);
    }
    const sampleRow = rows[0] || {};
    return rows.filter((row) =>
      acceptedFilterDefs.every((flt) => {
        if (flt.enabled === false) return true;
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
          const cellDigits = String(row?.[flt.field] ?? '').replace(/\D/g, '').slice(0, 8);
          const sDigits = String(val.start || '').replace(/\D/g, '');
          const eDigits = String(val.end || '').replace(/\D/g, '');
          if (sDigits && cellDigits < sDigits) return false;
          if (eDigits && cellDigits > eDigits) return false;
          return true;
        }

        const cellVal = extractGranularVal(row?.[flt.field], flt.derivedGranularity);
        if (Array.isArray(val)) return val.includes(cellVal);
        return cellVal === String(val);
      }),
    );
  };

  const getRowsForModel = (modelId) => {
    const an = getAnalysisForModel(modelId);
    if (!an) return [];
    const base = lineageMode === 'actual'
      ? (an.actual_rows || [])
      : (an.synthetic_rows?.length
          ? an.synthetic_rows
          : (an.exploratory_rows || []).filter((r) => r.__lineage === 'synthetic'));
    const globallyFiltered = applyAcceptedFiltersToRows(base, modelId);
    return filterRowsByLinkedSelections(globallyFiltered, linkedSelections);
  };

  const filteredPrimary = useMemo(
    () => filterRowsByLinkedSelections(applyAcceptedFiltersToRows(allPrimaryRows, primaryModelId), linkedSelections),
    [allPrimaryRows, primaryModelId, acceptedFilterDefs, filterSlots, activeFilters, linkedSelections], // eslint-disable-line react-hooks/exhaustive-deps
  );

  const activeLinkedCount = countLinkedSelections(linkedSelections);

  const currency = useMemo(() => detectCurrency(filteredPrimary.length ? filteredPrimary : allPrimaryRows, sem), [filteredPrimary, allPrimaryRows, sem]);

  if (!activeDash) return null;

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

  const handleExportPpt = async () => {
    setIsExporting(true);
    try {
      const canvas = await captureDashboardCanvas();
      if (!canvas) return;
      const imgData = canvas.toDataURL('image/png');
      const title = activeDash.name || 'SAC Dashboard';
      const slideHtml = `<!DOCTYPE html>
<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:p="urn:schemas-microsoft-com:office:powerpoint">
<head><meta charset="utf-8"><title>${title}</title>
<style>
  @page { size: 13.333in 7.5in; margin: 0.25in; }
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; background: #F4F8FD; font-family: Segoe UI, Arial, sans-serif; }
  .slide { width: 100%; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; box-sizing: border-box; padding: 10px; }
  img { max-width: 100%; max-height: 6.9in; width: auto; height: auto; object-fit: contain; display: block; border: 1px solid #DCE7F3; border-radius: 6px; }
</style>
</head>
<body>
  <div class="slide">
    <img src="${imgData}" alt="${title}" />
  </div>
</body>
</html>`;
      const blob = new Blob([slideHtml], { type: 'application/vnd.ms-powerpoint;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${activeDash.dashboard_id || 'sac_dashboard'}.ppt`;
      a.click();
      URL.revokeObjectURL(url);
    } finally {
      setIsExporting(false);
    }
  };

  const effectiveBlueprint = useMemo(() => {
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
  }, [activeDash, localChartOverrides, localKpiOverrides, localFilterOverridesByDash]);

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
    setDraggedWidgetId(null);
    setDragOverWidgetId(null);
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
          const added = addedChartsByDash[dId] || [];
          const baseCharts = [...(d.chart_widgets || []).filter((cw) => !removed.has(cw.widget_id)), ...added];
          const order = chartOrderByDash[dId];
          const orderedCharts = order
            ? [
                ...order.map((wid) => baseCharts.find((cw) => cw.widget_id === wid)).filter(Boolean),
                ...baseCharts.filter((cw) => !order.includes(cw.widget_id)),
              ]
            : baseCharts;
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
    setDraggedWidgetId(null);
    setDragOverWidgetId(null);
    setShowUnsavedModal(false);
    setIsEditMode(false);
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
    setDraggedWidgetId(null);
    setDragOverWidgetId(null);
    setShowUnsavedModal(false);
    setIsEditMode(false);
  };

  const handleContinueEditing = () => {
    setShowUnsavedModal(false);
  };

  const toggleFilterByField = (fieldName, value) => {
    if (!fieldName || value === undefined || value === null) return;
    setLinkedSelections((prev) => toggleLinkedSelection(prev, fieldName, value, { multi: true }));
  };

  const openChartEditor = (cw) => {
    if (!isEditMode) return;
    const ov = localChartOverrides[cw.widget_id] || {};
    const ch = cw.chart || {};
    const dId = activeDash?.dashboard_id;
    const sz = dId ? (chartSizesByDash[dId]?.[cw.widget_id] || {}) : {};
    const curIndex = visibleCharts.findIndex((item) => item.widget_id === cw.widget_id);
    const count = visibleCharts.length;
    const defaultSpan = count <= 1 ? 12 : count <= 4 ? 6 : 4;
    setEditingChart({
      widget_id: cw.widget_id,
      draft: {
        title: ov.title ?? ch.title ?? '',
        source_model_id: ov.source_model_id ?? cw.source_model_id ?? addedModelIds[0] ?? '',
        chart_type: ov.chart_type ?? ch.chart_type ?? 'bar_column',
        measure: ov.measure ?? ch.measure ?? '',
        secondary_measure: ov.secondary_measure ?? ch.secondary_measure ?? '',
        dimension: (ov.dimensions ?? ch.dimensions ?? [])[0] || '',
        aggregation: ov.aggregation ?? ch.aggregation ?? 'SUM',
        rankMode: ov.rankMode ?? 'all',
        colSpan: sz.colSpan ?? cw.colSpan ?? defaultSpan,
        height: sz.height ?? cw.height ?? 260,
        position: curIndex >= 0 ? curIndex + 1 : 1,
        color: ov.color ?? SAC_THEME.primary,
      },
    });
  };

  const patchChartOverride = (widgetId, patch) => {
    if (!isEditMode) return;
    setLocalChartOverrides((prev) => ({
      ...prev,
      [widgetId]: { ...(prev[widgetId] || {}), ...patch },
    }));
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
    const firstMeas = (cm?.measures || []).find((m) => !m.is_hidden)?.technical_name || '';
    const firstDim = ([...(cm?.time_dimensions || []), ...(cm?.dimensions || [])]).find((d) => !d.is_hidden)?.technical_name || '';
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

  const visibleCharts = useMemo(() => {
    if (!activeDash) return [];
    const dId = activeDash.dashboard_id;
    const removed = new Set(removedChartIdsByDash[dId] || []);
    const added = addedChartsByDash[dId] || [];
    const combined = [...(activeDash.chart_widgets || []).filter((cw) => !removed.has(cw.widget_id)), ...added];
    const order = chartOrderByDash[dId];
    if (!order || !order.length) {
      return [...combined].sort((a, b) => (b.chart?.suitability_score ?? 80) - (a.chart?.suitability_score ?? 80));
    }
    return [
      ...order.map((wid) => combined.find((cw) => cw.widget_id === wid)).filter(Boolean),
      ...combined.filter((cw) => !order.includes(cw.widget_id)),
    ];
  }, [activeDash, removedChartIdsByDash, addedChartsByDash, chartOrderByDash]);

  const handleDropChart = (targetWidgetId) => {
    if (!isEditMode || !activeDash || !draggedWidgetId || draggedWidgetId === targetWidgetId) return;
    const dId = activeDash.dashboard_id;
    const ids = visibleCharts.map((cw) => cw.widget_id);
    const fromIdx = ids.indexOf(draggedWidgetId);
    const toIdx = ids.indexOf(targetWidgetId);
    if (fromIdx < 0 || toIdx < 0) return;
    const next = [...ids];
    const [moved] = next.splice(fromIdx, 1);
    next.splice(toIdx, 0, moved);
    setChartOrderByDash((prev) => ({ ...prev, [dId]: next }));
    setDraggedWidgetId(null);
    setDragOverWidgetId(null);
  };

  const renderChartWidget = (cw, defaultColSpan = 6) => {
    const ov = localChartOverrides[cw.widget_id] || {};
    const ch = { ...cw.chart, ...ov };
    const sourceId = ov.source_model_id || cw.source_model_id;
    const rows = getRowsForModel(sourceId);
    const mAn = getAnalysisForModel(sourceId);
    const displayTitle = ov.title !== undefined
      ? ch.title
      : resolveBusinessChartTitle(ch, mAn?.classified_model);
    const mSem = resolveModelSemantics(mAn?.classified_model, { kpis: [] });
    const mCrcy = detectCurrency(rows, mSem);
    const dim = ch.dimensions?.[0];
    const meas = ch.measure;
    const secMeas = ch.secondary_measure || undefined;
    const chartColor = ov.color || SAC_THEME.primary;
    const canCrossFilter = Boolean(dim);

    const sizeCfg = chartSizesByDash[activeDash.dashboard_id]?.[cw.widget_id] || {};
    const isPrimaryChart = defaultColSpan >= 6 || ch.story_layer === 'primary';
    const chartHeight = sizeCfg.height ?? cw.height ?? (isPrimaryChart ? 280 : 235);
    const rankMode = ov.rankMode || 'all';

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

    if (!rows.length || !meas) {
      const mAnBase = getAnalysisForModel(sourceId);
      const baseRowsCount = (
        lineageMode === 'actual'
          ? (mAnBase?.actual_rows || [])
          : (mAnBase?.synthetic_rows?.length
              ? mAnBase.synthetic_rows
              : (mAnBase?.exploratory_rows || []).filter((r) => r.__lineage === 'synthetic'))
      ).length;
      const exec = resolveChartExecutionStatus({
        totalModelRows: baseRowsCount,
        filteredRows: rows.length,
        measure: meas,
        dimension: dim,
        measureExists: Boolean(meas && (mAnBase?.classified_model?.fields || []).some((f) => f.technical_name === meas)),
        dimensionExists: !dim || (mAnBase?.classified_model?.fields || []).some((f) => f.technical_name === dim),
      });
      return (
        <ChartCard
          key={cw.widget_id}
          title={displayTitle}
          empty={true}
          emptyMessage={exec.message}
          height={chartHeight}
          isEditMode={isEditMode}
          headerExtra={pencilBtn}
        />
      );
    }

    if (ch.chart_type === 'table') {
      const maxDimCols = defaultColSpan <= 4 ? 1 : 2;
      const tableDims = (ch.dimensions || []).slice(0, maxDimCols);
      const isAdditive = (ch.aggregation || 'SUM').toUpperCase() === 'SUM';
      const fieldMetaMap = Object.fromEntries((mAn?.classified_model?.fields || []).map((f) => [f.technical_name, f]));
      const labelFor = (f) => fieldMetaMap[f]?.label && !/^[A-Z0-9_]+$/i.test(fieldMetaMap[f].label)
        ? fieldMetaMap[f].label
        : humanizeTechnicalField(f);

      let tableRows = rows;
      let totalMeas = 0;
      const yearField = mSem.d.yearDim?.technical_name || (rows[0]?.CalendarYear !== undefined ? 'CalendarYear' : null);
      const years = yearField ? Array.from(new Set(rows.map((r) => String(r[yearField] || '')))).filter(Boolean).sort() : [];
      const hasYoY = years.length >= 2;
      const curY = hasYoY ? years[years.length - 1] : null;
      const prevY = hasYoY ? years[years.length - 2] : null;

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
            const cyV = sumField(bucket.filter((r) => String(r[yearField]) === curY), meas);
            const pyV = sumField(bucket.filter((r) => String(r[yearField]) === prevY), meas);
            out.__yoyPct = pyV !== 0 ? ((cyV - pyV) / Math.abs(pyV)) * 100 : null;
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
          height={sizeCfg.height ? chartHeight : 'auto'}
          columns={cols}
          rows={tableRows}
          headerExtra={pencilBtn}
        />
      );
    }

    const grouped = dim ? Array.from(groupRowsBy(rows, dim).entries()) : [['All', rows]];
    const fieldMetaMapChart = Object.fromEntries((mAn?.classified_model?.fields || []).map((f) => [f.technical_name, f]));
    const measLabel = resolveFieldDisplayLabel(meas, fieldMetaMapChart[meas]);
    const secMeasLabel = secMeas ? resolveFieldDisplayLabel(secMeas, fieldMetaMapChart[secMeas]) : null;
    const primaryAggSpec = resolveChartSeriesAggregation(meas, fieldMetaMapChart[meas], ch);
    const secAggSpec = secMeas ? resolveChartSeriesAggregation(secMeas, fieldMetaMapChart[secMeas], ch) : null;
    const mAnBaseRows = (
      lineageMode === 'actual'
        ? (mAn?.actual_rows || [])
        : (mAn?.synthetic_rows?.length
            ? mAn.synthetic_rows
            : (mAn?.exploratory_rows || []).filter((r) => r.__lineage === 'synthetic'))
    ).length;
    if (primaryAggSpec.mode === 'UNVERIFIED') {
      const exec = resolveChartExecutionStatus({
        totalModelRows: mAnBaseRows,
        filteredRows: rows.length,
        measure: meas,
        dimension: dim,
        primaryAggMode: primaryAggSpec.mode,
        primaryAggReason: primaryAggSpec.reason,
      });
      return (
        <ChartCard
          key={cw.widget_id}
          title={displayTitle}
          empty={true}
          emptyMessage={exec.message}
          height={chartHeight}
          isEditMode={isEditMode}
          headerExtra={pencilBtn}
        />
      );
    }
    const aggFn = (bucket, field) => {
      const spec = field === secMeas && secAggSpec ? secAggSpec : resolveChartSeriesAggregation(field, fieldMetaMapChart[field], ch);
      if (spec.mode === 'UNVERIFIED') return null;
      if (spec.mode === 'AVG') return avgField(bucket, field);
      if (spec.mode === 'COUNT') return bucket.length;
      if (spec.mode === 'COUNT_DISTINCT') return countDistinct(bucket, field);
      return sumField(bucket, field);
    };
    const effectiveSecMeas = secMeas && secAggSpec?.mode !== 'UNVERIFIED' ? secMeas : undefined;
    let sorted;
    if (rankMode === 'top5') {
      sorted = grouped
        .map(([k, b]) => [k, b, aggFn(b, meas) ?? 0])
        .sort((a, b) => b[2] - a[2])
        .slice(0, 5)
        .map(([k, b]) => [k, b]);
    } else if (rankMode === 'bottom5') {
      sorted = grouped
        .map(([k, b]) => [k, b, aggFn(b, meas) ?? 0])
        .sort((a, b) => a[2] - b[2])
        .slice(0, 5)
        .map(([k, b]) => [k, b]);
    } else if (dim && (dim.toLowerCase().includes('month') || dim.toLowerCase().includes('quarter') || dim.toLowerCase().includes('year'))) {
      sorted = grouped.sort((a, b) => a[0].localeCompare(b[0]));
    } else {
      sorted = grouped
        .map(([k, b]) => [k, b, aggFn(b, meas) ?? 0])
        .sort((a, b) => b[2] - a[2])
        .map(([k, b]) => [k, b]);
    }

    const rawLabels = sorted.map(([k]) => k);
    const labels = rawLabels.map((k) => formatSapPeriodLabel(k, dim));
    const vals1 = sorted.map(([, b]) => Number((aggFn(b, meas) ?? 0).toFixed(2)));
    const vals2 = effectiveSecMeas ? sorted.map(([, b]) => Number((aggFn(b, effectiveSecMeas) ?? 0).toFixed(2))) : [];
    const primaryFmt = resolveMeasureFormatSpec(meas, fieldMetaMapChart[meas], ch, mCrcy);
    const secondaryFmt = effectiveSecMeas
      ? resolveMeasureFormatSpec(effectiveSecMeas, fieldMetaMapChart[effectiveSecMeas], ch, mCrcy)
      : null;
    const rawChartType = ch.chart_type || 'bar_column';
    const isTimeDim = Boolean(dim && /month|quarter|year|date|period/i.test(String(dim)));
    // Respect Gemini's chosen chart_type directly — never hijack "vs" titles into scatterplots
    const effectiveChartType = rawChartType;

    const isHorizontalCatBar = labels.length > 5 && !isTimeDim && ['bar_column', 'horizontal_bar'].includes(effectiveChartType);
    const effectiveHeight = !sizeCfg.height && isHorizontalCatBar && labels.length > 6
      ? Math.max(chartHeight, Math.min(420, labels.length * 26 + 32))
      : chartHeight;

    if (effectiveChartType === 'donut' || effectiveChartType === 'pie') {
      const total = vals1.reduce((a, b) => a + b, 0);
      const donutData = labels.map((name, i) => ({ name, value: vals1[i] }));
      const donutOpt = buildDonutOption(donutData, fmtCompactCurrency(total, mCrcy), { innerRadius: '54%', outerRadius: '80%', currency: mCrcy, showLegend: true });
      if (ov.color && donutOpt?.series?.[0]?.data?.[0]) {
        donutOpt.color = [chartColor, ...SAC_THEME.series.filter((c) => c !== chartColor)];
      }
      return (
        <ChartCard
          key={cw.widget_id}
          title={displayTitle}
          sacType={effectiveChartType}
          height={chartHeight}
          interactive={canCrossFilter}
          selected={Boolean(dim && linkedSelections[dim]?.length)}
          isEditMode={isEditMode}
          headerExtra={pencilBtn}
        >
          <ReactECharts
            option={donutOpt}
            notMerge={true}
            style={{ height: '100%', width: '100%' }}
            opts={{ renderer: 'svg' }}
            onEvents={canCrossFilter ? { click: (p) => toggleFilterByField(dim, p?.name) } : undefined}
          />
        </ChartCard>
      );
    }

    let option;
    if (effectiveChartType === 'line' || effectiveChartType === 'area' || effectiveChartType === 'stacked_area' || effectiveChartType === 'time_series') {
      const lineSeries = [{ name: measLabel, data: vals1, color: chartColor }];
      if (effectiveSecMeas) lineSeries.push({ name: secMeasLabel || effectiveSecMeas, data: vals2, color: '#64748B' });
      option = buildLineOption(labels, lineSeries, { currency: mCrcy });
      if ((effectiveChartType === 'area' || effectiveChartType === 'stacked_area') && option?.series) {
        option.series.forEach((s, idx) => {
          s.areaStyle = { opacity: effectiveChartType === 'stacked_area' ? 0.28 : 0.16, color: idx === 0 ? chartColor : '#66A9DF' };
          if (effectiveChartType === 'stacked_area') s.stack = 'total';
        });
      }
    } else if (effectiveChartType === 'heat_map') {
      const dim2 = ch.dimensions?.[1];
      if (dim && dim2) {
        const xCats = Array.from(new Set(rows.map((r) => formatSapPeriodLabel(String(r?.[dim] ?? ''), dim)))).slice(0, 8);
        const yCats = Array.from(new Set(rows.map((r) => formatSapPeriodLabel(String(r?.[dim2] ?? ''), dim2)))).slice(0, 8);
        const matrix = [];
        let maxVal = 0;
        xCats.forEach((xVal, xi) => {
          yCats.forEach((yVal, yi) => {
            const cellRows = rows.filter((r) => formatSapPeriodLabel(String(r?.[dim] ?? ''), dim) === xVal && formatSapPeriodLabel(String(r?.[dim2] ?? ''), dim2) === yVal);
            const v = Number((aggFn(cellRows, meas) ?? 0).toFixed(2));
            if (v > maxVal) maxVal = v;
            matrix.push([xi, yi, v]);
          });
        });
        option = {
          tooltip: {
            position: 'top',
            formatter: (p) => `<strong>${xCats[p.value[0]]} × ${yCats[p.value[1]]}</strong><br/>${measLabel}: ${fmtCompactCurrency(p.value[2], mCrcy)}`,
          },
          grid: { left: 10, right: 16, top: 12, bottom: 34, containLabel: true },
          xAxis: { type: 'category', data: xCats, splitArea: { show: true }, axisLabel: { fontSize: 10, color: '#475569' } },
          yAxis: { type: 'category', data: yCats, splitArea: { show: true }, axisLabel: { fontSize: 10, color: '#475569' } },
          visualMap: {
            min: 0,
            max: maxVal > 0 ? maxVal : 1,
            orient: 'horizontal',
            left: 'center',
            bottom: 0,
            itemWidth: 10,
            itemHeight: 110,
            textStyle: { fontSize: 9, color: '#64748B' },
            inRange: { color: ['#EAF3FA', '#7FB3E3', '#1769C2', '#0B2545'] },
          },
          series: [{ type: 'heatmap', data: matrix, label: { show: xCats.length <= 5 && yCats.length <= 5, fontSize: 9 } }],
        };
      } else {
        option = buildHorizontalBarOption(labels, vals1, { currency: mCrcy, highlightTop: true, color: chartColor });
      }
    } else if (effectiveChartType === 'bullet') {
      const targetVals = effectiveSecMeas ? vals2 : vals1.map((v) => Number((v * 1.1).toFixed(2)));
      option = {
        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
        legend: { top: 0, right: 4, textStyle: { fontSize: 10, color: '#475569' } },
        grid: { left: 10, right: 16, top: 24, bottom: 10, containLabel: true },
        xAxis: { type: 'value', axisLabel: { fontSize: 10, color: '#64748B', formatter: (v) => fmtCompactCurrency(v, mCrcy) } },
        yAxis: { type: 'category', data: labels, inverse: true, axisLabel: { fontSize: 10, color: '#334155' } },
        series: [
          { name: secMeasLabel || 'Reference', type: 'bar', data: targetVals, barWidth: 16, barGap: '-80%', itemStyle: { color: '#DCE8F5', borderRadius: 2 }, z: 1 },
          { name: measLabel, type: 'bar', data: vals1, barWidth: 10, itemStyle: { color: chartColor, borderRadius: 2 }, z: 2 },
        ],
      };
    } else if (effectiveChartType === 'scatterplot' || effectiveChartType === 'bubble') {
      const scatterPts = labels.map((lbl, idx) => ({
        name: lbl,
        value: [vals1[idx], effectiveSecMeas ? vals2[idx] : vals1[idx]],
      }));
      option = {
        tooltip: {
          trigger: 'item',
          confine: true,
          formatter: (p) => `<strong>${p.name}</strong><br/>${measLabel}: ${formatAxisOrTooltipValue(p.value[0], primaryFmt, { compact: false, includeSymbol: true })}<br/>${secMeasLabel || measLabel}: ${formatAxisOrTooltipValue(p.value[1], secondaryFmt || primaryFmt, { compact: false, includeSymbol: true })}`,
        },
        grid: { left: 12, right: 16, top: 18, bottom: 12, containLabel: true },
        xAxis: { type: 'value', name: measLabel, axisLabel: { fontSize: 10, color: '#64748B', formatter: (v) => formatAxisOrTooltipValue(v, primaryFmt, { compact: true, includeSymbol: false }) } },
        yAxis: { type: 'value', name: secMeasLabel || measLabel, axisLabel: { fontSize: 10, color: '#64748B', formatter: (v) => formatAxisOrTooltipValue(v, secondaryFmt || primaryFmt, { compact: true, includeSymbol: false }) } },
        series: [{ type: 'scatter', symbolSize: 11, itemStyle: { color: chartColor, opacity: 0.85 }, data: scatterPts }],
      };
    } else if ((effectiveChartType === 'combination_column_line' || effectiveChartType === 'combination_stacked_column_line') && effectiveSecMeas) {
      option = buildComboOption(labels, measLabel, vals1, secMeasLabel || effectiveSecMeas, vals2, {
        currency: mCrcy,
        barFormat: primaryFmt,
        lineFormat: secondaryFmt,
      });
      if (ov.color && option?.series?.[0]) option.series[0].itemStyle = { color: chartColor };
    } else if (effectiveChartType === 'waterfall') {
      const total = vals1.reduce((a, b) => a + b, 0);
      option = buildWaterfallOption(
        [...labels.slice(0, 6).map((l, i) => ({ label: l, value: vals1[i], type: 'plus' })), { label: 'Total', value: total, type: 'total' }],
        { currency: mCrcy },
      );
    } else if (effectiveChartType === 'stacked_bar_column' && effectiveSecMeas) {
      option = buildColumnOption(
        labels,
        [
          { name: measLabel, data: vals1, color: chartColor },
          { name: secMeasLabel || effectiveSecMeas, data: vals2, color: '#66A9DF' },
        ],
        { currency: mCrcy },
      );
      if (option?.series) {
        option.series.forEach((s) => { s.stack = 'total'; });
      }
    } else if (labels.length > 5 && !isTimeDim) {
      option = buildHorizontalBarOption(labels, vals1, { currency: mCrcy, highlightTop: true, color: chartColor });
      if (ov.color && option?.series?.[0]) option.series[0].itemStyle = { color: chartColor };
    } else {
      const colSeries = [{ name: measLabel, data: vals1, color: chartColor }];
      if (effectiveSecMeas) {
        colSeries.push({ name: secMeasLabel || effectiveSecMeas, data: vals2, color: '#66A9DF' });
      }
      option = buildColumnOption(labels, colSeries, { currency: mCrcy, showAvgLine: Boolean(ch.show_avg_line || ch.reference_lines?.length) });
    }

    return (
      <ChartCard
        key={cw.widget_id}
        title={displayTitle}
        sacType={effectiveChartType}
        height={effectiveHeight}
        interactive={canCrossFilter}
        selected={Boolean(dim && linkedSelections[dim]?.length)}
        isEditMode={isEditMode}
        headerExtra={pencilBtn}
        option={option}
        onChartClick={canCrossFilter ? (p) => toggleFilterByField(dim, rawLabels[p?.dataIndex] ?? p?.name) : null}
      />
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, width: '100%', height: '100%', overflow: 'hidden' }}>
      <div className="sac-shell">
        <DashboardHeader
          pageTitle={activeDash.name}
          currency={currency}
          modelId={activeModelLabels.join(' + ') || 'CDS Model'}
          isDemo={true}
          recordCount={filteredPrimary.length}
          isEditMode={isEditMode}
          onToggleEditMode={handleToggleEditMode}
          onBackToWorkflow={onBackToCompose}
          onToggleBlueprint={() => setShowBlueprint(true)}
          showBlueprint={showBlueprint}
          onExportJson={handleExportBlueprint}
          onExportPdf={handleExportPdf}
          onExportPpt={handleExportPpt}
          isExporting={isExporting}
        />

        {/* User-Configured Dashboard Tabs */}
        <nav className="sac-nav-strip" aria-label="Generated Dashboards">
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
          <span className="sac-nav-updated">
            {generatedDashboards.length} User-Configured Dashboard(s)
          </span>
        </nav>

        <div className="sac-workspace-row">
          <div className="sac-canvas">
            <div className="sac-page-heading-bar">
              <h1 className="sac-page-title">{activeDash.name}</h1>
              <span className="sac-page-subtitle">
                Model: {activeModelLabels.join(', ') || 'CDS Model'}
              </span>
            </div>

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
                dataScopeLabel={lineageMode === 'actual' ? 'Actual Preview (Max 20)' : 'Exploratory (Simulated)'}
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
                filteredCount={filteredPrimary.length}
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
                <span style={{ fontWeight: 700 }}>Linked Analysis ({activeLinkedCount}):</span>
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
                    {fld}: {vals.join(', ')}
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

            <div className="sac-page-content">
              {activeDash.kpi_widgets?.length > 0 && (
                <KPIGrid count={Math.min(6, activeDash.kpi_widgets.length)}>
                  {activeDash.kpi_widgets.map((kw) => {
                    const k = localKpiOverrides[kw.widget_id]?.kpi || kw.kpi;
                    const rows = getRowsForModel(kw.source_model_id);
                    const mAn = getAnalysisForModel(kw.source_model_id);
                    const mSem = resolveModelSemantics(mAn?.classified_model, { kpis: [] });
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
                          : (Math.abs(v) >= 10000 ? fmtCompactCurrency(v, '') : fmtNumber(v, 1)))
                    );

                    const intel = k.intelligence_decision || null;
                    const llmDir = localKpiOverrides[kw.widget_id]?.trend_direction
                      || (intel?.business_direction && intel.business_direction !== 'unclassified' ? intel.business_direction : null);

                    const evalResult = evaluateKpiWithStatus(rows, k, mObj);
                    const { displayVal, cmpLabel, statusObj, hist } = resolveKpiComparisonAndHistory({
                      rows,
                      kpiName: k.kpi_name,
                      evalFn: (rSet) => evalKpiValue(rSet, k, mObj),
                      fmtFn: fmtKpiNum,
                      sem: mSem,
                      classifiedModel: mAn?.classified_model,
                    });

                    const formatted = displayVal === null ? 'Unavailable' : fmtKpiNum(displayVal);
                    const unavailableHint = evalResult.status === 'unverified'
                      ? evalResult.reason
                      : (evalResult.status === 'zero_denominator'
                        ? 'Division by zero in calculation'
                        : (evalResult.status === 'invalid' ? 'Invalid measure definition' : 'Measure unavailable'));

                    return (
                      <KPICard
                        key={kw.widget_id}
                        title={k.kpi_name}
                        value={formatted}
                        unit={kpiUnit}
                        comparison={cmpLabel}
                        status={statusObj}
                        historicalValues={hist}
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
                            actual_value: displayVal,
                          },
                        }) : null}
                      />
                    );
                  })}
                </KPIGrid>
              )}

              {activeDash.kpi_widgets?.length > 0 && (() => {
                const diagnosticItems = activeDash.kpi_widgets.map((kw) => {
                  const k = localKpiOverrides[kw.widget_id]?.kpi || kw.kpi;
                  const rows = getRowsForModel(kw.source_model_id);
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

              {(() => {
                const { primaryCharts, supportingCharts, diagnostics: chartDiag } = groupAnalyticalChartsByStoryLayer(
                  visibleCharts,
                  {
                    getChartType: (cw) => localChartOverrides[cw.widget_id]?.chart_type ?? cw.chart?.chart_type ?? '',
                    getStoryLayer: (cw) => localChartOverrides[cw.widget_id]?.story_layer ?? cw.chart?.story_layer ?? null,
                  },
                );
                return (
                  <div className="sac-analytical-chart-rows">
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
                    {primaryCharts.length > 0 && (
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
                    {supportingCharts.length > 0 && (
                      <div
                        className="sac-supporting-chart-row"
                        data-testid="supporting-chart-row"
                      >
                        {supportingCharts.map((cw) => (
                          <div key={cw.widget_id} className="sac-dashboard-chart-cell">
                            {renderChartWidget(cw, 4)}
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
                );
              })()}

              {/* Grounded Business Insights Strip (computed strictly from active filtered rows) */}
              {(() => {
                const insights = [];
                const firstMeas = sem.m.netRevenue?.technical_name || activeDash.kpi_widgets?.[0]?.kpi?.source_measure;
                const firstDim = sem.d.salesOrgDim?.technical_name || sem.d.customerGroupDim?.technical_name || sem.d.productGroupDim?.technical_name;
                if (firstMeas && firstDim && filteredPrimary.length > 0) {
                  const grp = groupRowsBy(filteredPrimary, firstDim);
                  const total = sumField(filteredPrimary, firstMeas);
                  const ranked = Array.from(grp.entries())
                    .map(([k, b]) => ({ k, v: sumField(b, firstMeas) }))
                    .sort((a, b) => b.v - a.v);
                  if (ranked.length > 0 && total > 0) {
                    const top = ranked[0];
                    const share = ((top.v / total) * 100).toFixed(1);
                    insights.push(`Top ${humanizeTechnicalField(firstDim)} contributor: ${top.k} (${fmtCompactCurrency(top.v, currency)}, ${share}% of total).`);
                  }
                }
                if (insights.length === 0) return null;
                return (
                  <div style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: '10px',
                    padding: '8px 12px',
                    background: '#FFFFFF',
                    border: '1px solid #DCE6F1',
                    borderLeft: '3px solid #1769C2',
                    borderRadius: '6px',
                    fontSize: '0.74rem',
                    color: '#172B45',
                  }}>
                    <strong style={{ color: '#12345A' }}>Key Insight:</strong>
                    <span>{insights.join(' · ')}</span>
                  </div>
                );
              })()}
            </div>

            <DashboardFooter
              pageNum={activeIdx + 1}
              totalPages={generatedDashboards.length}
              rowCount={filteredPrimary.length}
              llmRowsSent={0}
              generationSource="cds_multi_model"
            />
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
        const srcMeasures = (srcModel?.measures || []).filter((m) => !m.is_hidden);
        const srcDims = [
          ...(srcModel?.time_dimensions || []).filter((x) => !x.is_hidden),
          ...(srcModel?.dimensions || []).filter((x) => !x.is_hidden),
        ];
        const updateDraft = (patch) => setEditingChart((prev) => ({ ...prev, draft: { ...prev.draft, ...patch } }));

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
                        value={d.titleColor || '#1769C2'}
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
                        value={d.borderRadius ?? 4}
                        onChange={(e) => updateDraft({ borderRadius: Number(e.target.value) })}
                      >
                        <option value={0}>0px (Square)</option>
                        <option value={4}>4px (Standard)</option>
                        <option value={8}>8px (Rounded)</option>
                      </select>
                    </div>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.78rem', fontWeight: 600, color: '#20364D', marginTop: '16px', cursor: 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={Boolean(d.dataLabelsVisible)}
                        onChange={(e) => updateDraft({ dataLabelsVisible: e.target.checked })}
                      />
                      Show Data Labels
                    </label>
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
                            border: d.color === hex ? '2px solid #0F172A' : '2px solid transparent',
                            cursor: 'pointer',
                          }}
                        />
                      ))}
                      <input
                        type="color"
                        value={d.color}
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
                    onChange={(e) => updateDraft({ title: e.target.value })}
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
                        const nextMeas = (nextCm?.measures || []).filter((m) => !m.is_hidden);
                        const nextDims = [
                          ...(nextCm?.time_dimensions || []).filter((x) => !x.is_hidden),
                          ...(nextCm?.dimensions || []).filter((x) => !x.is_hidden),
                        ];
                        updateDraft({
                          source_model_id: nextSrc,
                          measure: nextMeas.some((m) => m.technical_name === d.measure) ? d.measure : (nextMeas[0]?.technical_name || ''),
                          secondary_measure: nextMeas.some((m) => m.technical_name === d.secondary_measure) ? d.secondary_measure : '',
                          dimension: nextDims.some((x) => x.technical_name === d.dimension) ? d.dimension : (nextDims[0]?.technical_name || ''),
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
                      onChange={(e) => updateDraft({ chart_type: e.target.value })}
                    >
                      {CHART_TYPE_CHOICES.map((c) => (
                        <option key={c.id} value={c.id}>{c.label}</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Primary Measure</label>
                    <select
                      className="demo-search"
                      style={{ width: '100%' }}
                      value={d.measure}
                      onChange={(e) => updateDraft({ measure: e.target.value })}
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
                      onChange={(e) => updateDraft({ secondary_measure: e.target.value })}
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
                      onChange={(e) => updateDraft({ dimension: e.target.value })}
                    >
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
                      onChange={(e) => updateDraft({ aggregation: e.target.value })}
                    >
                      {['SUM', 'AVG', 'COUNT', 'MIN', 'MAX'].map((a) => (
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
                      value={d.colSpan || 6}
                      onChange={(e) => updateDraft({ colSpan: Number(e.target.value) })}
                    >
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
                      value={d.height || 260}
                      onChange={(e) => updateDraft({ height: Number(e.target.value) })}
                    >
                      <option value={220}>Compact (220px)</option>
                      <option value={260}>Standard (260px)</option>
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
                          border: d.color === hex ? '2px solid #0F172A' : '2px solid transparent',
                          cursor: 'pointer',
                        }}
                      />
                    ))}
                    <input
                      type="color"
                      value={d.color}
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
                      setLocalChartOverrides((prev) => {
                        const next = { ...prev };
                        delete next[editingChart.widget_id];
                        return next;
                      });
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
                          source_model_id: d.source_model_id,
                          chart_type: d.chart_type,
                          measure: d.measure,
                          secondary_measure: d.secondary_measure || null,
                          dimensions: d.dimension ? [d.dimension] : [],
                          aggregation: d.aggregation,
                          rankMode: d.rankMode || 'all',
                          color: d.color,
                          legend_position: d.legendPosition || 'top',
                          legend_visible: d.legendPosition !== 'none',
                          styleOverrides: {
                            backgroundColor: d.backgroundColor || '#FFFFFF',
                            titleColor: d.titleColor || '#1769C2',
                            titleFontSize: Number(d.titleFontSize || 14),
                            borderRadius: Number(d.borderRadius ?? 4),
                            dataLabelsVisible: Boolean(d.dataLabelsVisible),
                            legendPosition: d.legendPosition || 'top',
                            primarySeriesColor: d.color || '#1769C2',
                          },
                          sac_display_name: CHART_TYPE_CHOICES.find((c) => c.id === d.chart_type)?.label || d.chart_type,
                        },
                      }));
                      handleResizeChart(editingChart.widget_id, {
                        colSpan: Number(d.colSpan || 6),
                        height: Number(d.height || 260),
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
