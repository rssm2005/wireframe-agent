import { useState } from 'react';
import {
  Sparkles, BarChart3, Filter, Plus, CheckSquare, Square, Pencil, Trash2, ArrowUp, ArrowDown, Loader2, LayoutDashboard, X,
} from 'lucide-react';
import { groupAnalyticalChartsByStoryLayer, supportingColumns } from '../../utils/chartLayoutContract';
import { buildKpiView, resolvePeriodFields, splitCurrentPrior, visibleDimensions } from '../../utils/dashboardViewModel';
import { CHART_TYPES, chartTypeHint, chartTypeLabel, completeChart, titleForFields, usesSecondDimension, usesSecondMeasure } from '../../utils/chartTypes';
import CombinedDashboardCard from './CombinedDashboardCard';
import { evalKpiValue } from '../../utils/kpiEvaluation';

const FILTER_CONTROL_OPTIONS = [
  { id: 'year_selector', label: 'Year Selector' },
  { id: 'month_selector', label: 'Month Selector' },
  { id: 'date_range', label: 'Date Range Picker' },
  { id: 'multi_select_dropdown', label: 'Multi-Select Dropdown' },
  { id: 'searchable_multi_select', label: 'Searchable Multi-Select' },
  { id: 'searchable_lazy_select', label: 'Searchable Lazy Selector' },
  { id: 'geo_selector', label: 'Geographic Selector' },
  { id: 'boolean_toggle', label: 'Boolean Toggle' },
];

const ModelRecommendationsPanel = ({
  selectedModelIds = [],
  modelAnalyses = {},
  acceptedKpiIdsByModel = {},
  acceptedChartIdsByModel = {},
  acceptedFilterIdsByModel = {},
  onToggleKpi,
  onToggleChart,
  onToggleFilter,
  onUpdateFilter,
  onRemoveFilter,
  onUndoRemoveFilter,
  onEditKpi,
  onOpenCustomKpi,
  onOpenCustomChart,
  onUpdateChart,
  onRemoveChart,
  onMoveKpi,
  onMoveChart,
  onNextToCompose,
  isGenerating = false,
  acceptedModels = [],
  combine = { on: true, name: '', picked: null },
  onCombine,
}) => {
  const [activeTabId, setActiveTabId] = useState(() => selectedModelIds[0] || '');
  const [editingFilter, setEditingFilter] = useState(null);
  const [lastRemovedFilter, setLastRemovedFilter] = useState(null);

  const currentModelId = selectedModelIds.includes(activeTabId) ? activeTabId : (selectedModelIds[0] || '');
  const analysis = modelAnalyses[currentModelId];
  const kpis = analysis?.scored_kpis || [];
  const charts = analysis?.recommended_charts || [];
  const filters = analysis?.recommended_filters || [];
  const acceptedKpis = acceptedKpiIdsByModel[currentModelId] || new Set();
  const acceptedCharts = acceptedChartIdsByModel[currentModelId] || new Set();
  const acceptedFilters = acceptedFilterIdsByModel[currentModelId] || new Set();
  const measures = (analysis?.classified_model?.measures || []).filter((m) => !m.is_hidden);
  const dims = visibleDimensions(analysis?.classified_model);
  const usableMeasures = measures.filter((m) => m.calculation?.mode !== 'NONE');

  // Growth on the sample records: the same figure the dashboard shows beside each KPI.
  const sampleRows = analysis?.synthetic_rows || [];
  const sampleSplit = splitCurrentPrior(sampleRows, resolvePeriodFields(analysis?.classified_model, sampleRows));
  const sampleGrowth = (kpi) => buildKpiView({
    name: kpi.kpi_name,
    split: sampleSplit,
    evalFn: (rows) => evalKpiValue(rows, kpi, measures.find((m) => m.technical_name === kpi.source_measure)),
    direction: kpi.intelligence_decision?.business_direction || null,
    isPercentMetric: kpi.format_hint === 'percent' || /\*\s*100/.test(kpi.formula || ''),
  }).growth;

  if (!analysis) {
    return (
      <div className="demo-card">
        <p style={{ color: '#657C93' }}>Analyze at least one CDS model first to review model-specific KPI and chart recommendations.</p>
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
      {/* Model-Specific Review Tabs */}
      <div className="demo-card" style={{ paddingBottom: '12px' }}>
        <div className="demo-card-header" style={{ marginBottom: '10px' }}>
          <div>
            <h3>Model-Specific AI Recommendations &amp; Customisation</h3>
            <p className="demo-subtitle">
              Each CDS Consumption View is reviewed independently. Accept, edit, or create custom KPIs and SAC-compatible charts per model.
            </p>
          </div>
          <button type="button" className="btn-generate" onClick={onNextToCompose} disabled={isGenerating}>
            {isGenerating ? <Loader2 size={15} className="spin" /> : <LayoutDashboard size={15} />}
            {isGenerating ? 'Generating Dashboard...' : 'Generate Dashboard'}
          </button>
        </div>

        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', borderBottom: '1px solid #D8E5F1', paddingBottom: '10px' }}>
          {selectedModelIds.map((mid, i) => {
            const isSel = mid === currentModelId;
            const kCnt = (acceptedKpiIdsByModel[mid] || new Set()).size;
            const cCnt = (acceptedChartIdsByModel[mid] || new Set()).size;
            const fCnt = (acceptedFilterIdsByModel[mid] || new Set()).size;
            return (
              <button
                key={mid}
                type="button"
                onClick={() => setActiveTabId(mid)}
                style={{
                  padding: '6px 12px',
                  borderRadius: '4px',
                  border: `1px solid ${isSel ? '#1769C2' : '#D8E5F1'}`,
                  background: isSel ? '#1769C2' : '#F4F8FD',
                  color: isSel ? '#FFFFFF' : '#163A5F',
                  fontSize: '0.78rem',
                  fontWeight: 700,
                  cursor: 'pointer',
                }}
              >
                Model {String.fromCharCode(65 + i)}: {mid} ({kCnt} KPI · {cCnt} Chart · {fCnt} Filter)
              </button>
            );
          })}
        </div>
      </div>

      {acceptedModels.length > 1 && <CombinedDashboardCard models={acceptedModels} combine={combine} onCombine={onCombine} />}

      {/* Category 1: Recommended KPI Widgets */}
      <div className="demo-card">
        <div className="demo-card-header">
          <div>
            <h3 title={`Source: ${analysis.kpi_provider ? `${analysis.kpi_provider}${analysis.kpi_model ? ` (${analysis.kpi_model})` : ''}` : (analysis.generation_source || 'metadata_fallback')}`}>
              <Sparkles size={17} color="#1769C2" /> Recommended KPIs
            </h3>
            {kpis.length < 3 && (analysis.kpi_validation || analysis.recommendation_count_status) && (
              <div
                data-testid="kpi-shortfall-diagnostic"
                style={{
                  marginTop: '6px',
                  padding: '5px 8px',
                  background: '#FEF9EC',
                  border: '1px solid #F3D999',
                  borderRadius: '5px',
                  fontSize: '0.7rem',
                  color: '#7A5410',
                }}
              >
                Status: <strong>{analysis.recommendation_count_status || 'partial'}</strong>
                {analysis.kpi_validation && (
                  <>
                    {' '}· Raw: {analysis.kpi_validation.pipeline_diagnostics?.raw_gemini_count ?? analysis.kpi_validation.total_candidates ?? 0}
                    {' '}· Rejected: {analysis.kpi_validation.rejected_count ?? 0}
                    {analysis.kpi_validation.pipeline_diagnostics?.continuation_stop_reason && (
                      <> · Stop: {analysis.kpi_validation.pipeline_diagnostics.continuation_stop_reason}</>
                    )}
                    {analysis.kpi_validation.rejected_reasons?.length > 0 && (
                      <> · Sample reason: {analysis.kpi_validation.rejected_reasons[0]}</>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
          <button type="button" className="btn-toggle" onClick={() => onOpenCustomKpi(currentModelId)}>
            <Plus size={14} /> Create Custom KPI
          </button>
        </div>

        <div className="sac-rec-grid">
          {kpis.map((item, idx) => {
            const k = item.kpi;
            const isSel = acceptedKpis.has(k.kpi_id);
            const unitOrCurr = k.unit || k.currency_field || '';
            return (
              <div
                key={k.kpi_id}
                className={`sac-rec-card ${isSel ? 'is-selected' : ''}`}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: '7px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
                    <button
                      type="button"
                      onClick={() => onToggleKpi(currentModelId, k.kpi_id)}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '7px', border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#12345A', fontSize: '0.86rem', textAlign: 'left', lineHeight: 1.25 }}
                    >
                      {isSel ? <CheckSquare size={15} color="#1769B0" style={{ flexShrink: 0 }} /> : <Square size={15} color="#94A3B8" style={{ flexShrink: 0 }} />}
                      <span>{k.kpi_name}</span>
                    </button>
                    <span className="sac-rec-score-badge">
                      {Math.round(item.score)}/100
                    </span>
                  </div>

                  <div className="sac-rec-tech-meta">
                    {k.formula ? k.formula : k.source_measure}
                  </div>

                  <div style={{ fontSize: '0.76rem', color: '#334155', lineHeight: 1.45 }}>
                    {k.business_explanation}
                  </div>

                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', fontSize: '0.69rem' }}>
                    {k.business_category && <span className="dim-chip">{k.business_category}</span>}
                    <span className="dim-chip">Agg: <strong>{k.aggregation}</strong></span>
                    {unitOrCurr && <span className="dim-chip">Unit: <strong>{unitOrCurr}</strong></span>}
                    <span className="dim-chip">Actual: <strong>{item.actual_value !== null && item.actual_value !== undefined ? Number(item.actual_value).toLocaleString(undefined, { maximumFractionDigits: 2 }) : 'N/A'}</strong></span>
                    {sampleGrowth(k).label && (
                      <span className="dim-chip" title="Current year vs the same months of the prior year, on the synthetic sample records">
                        Growth (sample): <strong style={{ color: sampleGrowth(k).color }}>{sampleGrowth(k).label}</strong>
                      </span>
                    )}
                  </div>
                </div>

                <div className="sac-rec-footer">
                  <span style={{ fontSize: '0.69rem', color: '#64748B', lineHeight: 1.35 }} title={k.reason_for_selection}>
                    {k.reason_for_selection || k.source_measure}
                  </span>
                  <div className="sac-rec-filter-actions">
                    <button type="button" className="sac-rec-icon-btn" onClick={() => onEditKpi(currentModelId, item)}>
                      <Pencil size={11} /> Edit
                    </button>
                    <button type="button" className="sac-rec-icon-btn" onClick={() => onMoveKpi(currentModelId, idx, -1)} disabled={idx === 0} aria-label="Move KPI up"><ArrowUp size={11} /></button>
                    <button type="button" className="sac-rec-icon-btn" onClick={() => onMoveKpi(currentModelId, idx, 1)} disabled={idx === kpis.length - 1} aria-label="Move KPI down"><ArrowDown size={11} /></button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Category 2: Recommended Analytical Charts */}
      <div className="demo-card">
        <div className="demo-card-header">
          <div>
            <h3>
              <BarChart3 size={17} color="#1769C2" /> Recommended Charts
            </h3>
          </div>
          <button type="button" className="btn-toggle" onClick={() => onOpenCustomChart(currentModelId)}>
            <Plus size={14} /> Create Custom Chart
          </button>
        </div>

        {(() => {
          const {
            primaryCharts: recPrimaryCharts,
            supportingCharts: recSupportingCharts,
            diagnostics: chartDiag,
          } = groupAnalyticalChartsByStoryLayer(charts, {
            // A table only gets here when the user chose it.
            getChartType: (ch) => (ch?.chart_type === 'table' ? '' : ch?.chart_type || ''),
            getStoryLayer: (ch) => ch?.story_layer || null,
          });
          const renderRecChartCard = (ch) => {
            const idx = charts.findIndex((c) => c.chart_id === ch.chart_id);
            const isSel = acceptedCharts.has(ch.chart_id);
            const fields = { measures: usableMeasures, dimensions: dims, rows: sampleRows };
            const change = (patch) => {
              const next = completeChart({ ...ch, ...patch }, fields);
              const sameFields = next.measure === ch.measure && next.dimensions.join() === (ch.dimensions || []).join();
              const title = sameFields ? ch.title : titleForFields(next, analysis.classified_model);
              onUpdateChart(currentModelId, ch.chart_id, { ...next, title, businessTitle: title, business_purpose: `Shows ${title}.`, analytical_question: '', sac_display_name: chartTypeLabel(next.chart_type) });
            };
            const hint = chartTypeHint(ch, fields);
            const picker = (label, value, onChange, options, none = false) => (
              <select className="sac-rec-select" value={value || ''} onChange={(e) => onChange(e.target.value)} title={label} aria-label={label}>
                {(none || !value) && <option value="">{label}: none</option>}
                {options.map((o) => <option key={o.technical_name} value={o.technical_name}>{o.label}</option>)}
              </select>
            );
            return (
              <div
                key={ch.chart_id}
                className={`sac-rec-card ${isSel ? 'is-selected' : ''}`}
                style={{ width: '100%', height: '100%' }}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: '7px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
                    <button
                      type="button"
                      onClick={() => onToggleChart(currentModelId, ch.chart_id)}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '7px', border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#12345A', fontSize: '0.86rem', textAlign: 'left', lineHeight: 1.25 }}
                    >
                      {isSel ? <CheckSquare size={15} color="#1769B0" style={{ flexShrink: 0 }} /> : <Square size={15} color="#94A3B8" style={{ flexShrink: 0 }} />}
                      <span>{ch.title}</span>
                    </button>
                    <span className="sac-rec-score-badge">
                      {Math.round(ch.suitability_score)}/100
                    </span>
                  </div>

                  <div className="sac-rec-tech-meta">
                    X: {ch.dimensions?.join(', ') || '—'} · Y: {ch.measure}{ch.secondary_measure ? ` + ${ch.secondary_measure}` : ''}
                  </div>

                  <div style={{ fontSize: '0.76rem', color: '#334155', lineHeight: 1.45 }}>
                    {ch.business_purpose}
                  </div>

                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', fontSize: '0.69rem' }}>
                    <span className="dim-chip">{chartTypeLabel(ch.chart_type)}</span>
                    <span className="dim-chip">Agg: <strong>{ch.aggregation || 'SUM'}</strong></span>
                    <span className="dim-chip">{ch.story_layer === 'primary' ? 'Primary' : 'Supporting'}</span>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '6px' }}>
                    <select
                      className="sac-rec-select"
                      value={ch.chart_type}
                      onChange={(e) => change({ chart_type: e.target.value })}
                      title="Change SAC Chart Type"
                    >
                      {CHART_TYPES.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                    </select>
                    {picker('Measure', ch.measure, (v) => change({ measure: v }), usableMeasures)}
                    {picker('Dimension', ch.dimensions?.[0], (v) => change({ dimensions: [v, ch.dimensions?.[1]].filter((d, i, all) => d && all.indexOf(d) === i) }), dims)}
                    {usesSecondDimension(ch.chart_type) && picker('Second dimension', ch.dimensions?.[1], (v) => change({ dimensions: [ch.dimensions?.[0], v].filter(Boolean) }), dims.filter((d) => d.technical_name !== ch.dimensions?.[0]))}
                    {usesSecondMeasure(ch.chart_type) && picker('Second measure', ch.secondary_measure, (v) => change({ secondary_measure: v || null }), usableMeasures.filter((m) => m.technical_name !== ch.measure))}
                  </div>
                  {hint && <div className="sac-rec-hint">{hint}</div>}
                </div>

                <div className="sac-rec-footer">
                  <span style={{ fontSize: '0.69rem', color: '#64748B', lineHeight: 1.35 }} title={ch.analytical_question || ch.business_purpose}>
                    {ch.analytical_question || ''}
                  </span>
                  <div className="sac-rec-filter-actions">
                    <button type="button" className="sac-rec-icon-btn" onClick={() => onMoveChart(currentModelId, idx, -1)} disabled={idx === 0} aria-label="Move chart up"><ArrowUp size={11} /></button>
                    <button type="button" className="sac-rec-icon-btn" onClick={() => onMoveChart(currentModelId, idx, 1)} disabled={idx === charts.length - 1} aria-label="Move chart down"><ArrowDown size={11} /></button>
                    <button type="button" className="sac-rec-icon-btn danger" onClick={() => onRemoveChart(currentModelId, ch.chart_id)} aria-label={`Delete ${ch.title}`}><Trash2 size={11} /></button>
                  </div>
                </div>
              </div>
            );
          };

          return (
            <div className="sac-analytical-chart-rows">
              {!chartDiag.isComplete && chartDiag.message && (
                <div
                  data-testid="rec-chart-contract-diagnostic"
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
                  {analysis.chart_diagnostics?.message && ` ${analysis.chart_diagnostics.message}`}
                </div>
              )}
              {recPrimaryCharts.length > 0 && (
                <div
                  className={`sac-primary-chart-row${recPrimaryCharts.length === 1 ? ' single-chart' : ''}`}
                  data-testid="rec-primary-chart-row"
                >
                  {recPrimaryCharts.map((ch) => (
                    <div key={ch.chart_id} className="sac-dashboard-chart-cell">
                      {renderRecChartCard(ch)}
                    </div>
                  ))}
                </div>
              )}
              {recSupportingCharts.length > 0 && (
                <div
                  className="sac-supporting-chart-row"
                  style={{ '--support-cols': supportingColumns(recSupportingCharts.length) }}
                  data-testid="rec-supporting-chart-row"
                >
                  {recSupportingCharts.map((ch) => (
                    <div key={ch.chart_id} className="sac-dashboard-chart-cell">
                      {renderRecChartCard(ch)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })()}
      </div>

      {/* Category 3: Recommended Input Filters */}
      <div className="demo-card">
        <div className="demo-card-header">
          <div>
            <h3 title={`Source: ${analysis.filter_generation_source || 'metadata_fallback'}`}>
              <Filter size={17} color="#1769C2" /> Recommended Filters
            </h3>
          </div>
          {lastRemovedFilter && lastRemovedFilter.modelId === currentModelId && onUndoRemoveFilter && (
            <button
              type="button"
              className="sac-topn-btn"
              onClick={() => {
                onUndoRemoveFilter(currentModelId, lastRemovedFilter.filter);
                setLastRemovedFilter(null);
              }}
            >
              Undo Remove ({lastRemovedFilter.filter.displayLabel})
            </button>
          )}
        </div>

        {analysis.filter_status === 'error' && (
          <div className="error-banner" style={{ marginBottom: '10px' }}>
            <span>Filter recommendation failed: {analysis.filter_error || 'Unknown error'}. KPI and chart recommendations are unaffected.</span>
          </div>
        )}

        <div className="sac-rec-filter-grid">
          {filters.map((flt) => {
            const isSel = acceptedFilters.has(flt.filter_id);
            const ctrlLabel = FILTER_CONTROL_OPTIONS.find((c) => c.id === flt.controlType)?.label || flt.controlType;
            return (
              <div
                key={flt.filter_id}
                className={`sac-rec-filter-card ${isSel ? 'is-selected' : ''}`}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: '7px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
                    <button
                      type="button"
                      onClick={() => onToggleFilter && onToggleFilter(currentModelId, flt.filter_id)}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '7px', border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#12345A', fontSize: '0.86rem', textAlign: 'left', lineHeight: 1.25 }}
                    >
                      {isSel ? <CheckSquare size={15} color="#1769B0" style={{ flexShrink: 0 }} /> : <Square size={15} color="#94A3B8" style={{ flexShrink: 0 }} />}
                      <span>{flt.displayLabel}</span>
                    </button>
                    <span style={{ fontSize: '0.68rem', fontWeight: 700, padding: '2px 8px', borderRadius: '999px', background: '#EAF3FC', color: '#1769B0', border: '1px solid #C8DDF0', flexShrink: 0 }}>
                      {flt.score}/100
                    </span>
                  </div>

                  <div style={{ fontSize: '0.7rem', color: '#64748B', fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace' }}>
                    {flt.technicalFieldName}{flt.derivedGranularity ? ` (${flt.derivedGranularity})` : ''}
                  </div>

                  <div style={{ fontSize: '0.76rem', color: '#334155', lineHeight: 1.45 }}>
                    {flt.description}
                  </div>

                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', fontSize: '0.69rem' }}>
                    <span className="dim-chip">{ctrlLabel}</span>
                    <span className="dim-chip">Mode: <strong>{flt.selectionMode}</strong></span>
                    {flt.cardinality !== null && flt.cardinality !== undefined && (
                      <span className="dim-chip">Distinct: <strong>{flt.cardinality}</strong></span>
                    )}
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', paddingTop: '8px', borderTop: '1px solid #EEF3F8' }}>
                  <span style={{ fontSize: '0.69rem', color: '#64748B', lineHeight: 1.35 }} title={flt.rationale}>
                    {flt.rationale}
                  </span>
                  <div className="sac-rec-filter-actions">
                    <button
                      type="button"
                      className="sac-rec-icon-btn"
                      onClick={() => setEditingFilter({ modelId: currentModelId, draft: { ...flt } })}
                      aria-label={`Edit ${flt.displayLabel}`}
                    >
                      <Pencil size={11} /> Edit
                    </button>
                    {onRemoveFilter && (
                      <button
                        type="button"
                        className="sac-rec-icon-btn danger"
                        title={`Delete ${flt.displayLabel}`}
                        aria-label={`Delete ${flt.displayLabel}`}
                        onClick={() => {
                          setLastRemovedFilter({ modelId: currentModelId, filter: flt });
                          onRemoveFilter(currentModelId, flt.filter_id);
                        }}
                      >
                        <Trash2 size={11} />
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {editingFilter && (
        <div
          onClick={() => setEditingFilter(null)}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.5)',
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
              maxWidth: '460px',
              background: '#FFFFFF',
              borderRadius: '10px',
              boxShadow: '0 20px 44px rgba(15, 23, 42, 0.25)',
              border: '1px solid #DCE7F3',
              overflow: 'hidden',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 16px', borderBottom: '1px solid #E2ECF5', background: '#F8FBFF' }}>
              <h3 style={{ margin: 0, fontSize: '0.96rem', color: '#163A5F' }}>Customize Input Filter</h3>
              <button type="button" onClick={() => setEditingFilter(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#64748B' }}>
                <X size={16} />
              </button>
            </div>
            <div style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <div>
                <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Display Title</label>
                <input
                  type="text"
                  className="demo-search"
                  style={{ width: '100%' }}
                  value={editingFilter.draft.displayLabel}
                  onChange={(e) => setEditingFilter((p) => ({ ...p, draft: { ...p.draft, displayLabel: e.target.value } }))}
                />
              </div>
              <div>
                <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Description</label>
                <input
                  type="text"
                  className="demo-search"
                  style={{ width: '100%' }}
                  value={editingFilter.draft.description}
                  onChange={(e) => setEditingFilter((p) => ({ ...p, draft: { ...p.draft, description: e.target.value } }))}
                />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                <div>
                  <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Control Type</label>
                  <select
                    className="demo-search"
                    style={{ width: '100%' }}
                    value={editingFilter.draft.controlType}
                    onChange={(e) => setEditingFilter((p) => ({ ...p, draft: { ...p.draft, controlType: e.target.value, filterType: e.target.value } }))}
                  >
                    {FILTER_CONTROL_OPTIONS.map((c) => (
                      <option key={c.id} value={c.id}>{c.label}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Selection Mode</label>
                  <select
                    className="demo-search"
                    style={{ width: '100%' }}
                    value={editingFilter.draft.selectionMode}
                    onChange={(e) => setEditingFilter((p) => ({ ...p, draft: { ...p.draft, selectionMode: e.target.value } }))}
                  >
                    <option value="single">Single</option>
                    <option value="multi">Multi-Select</option>
                    <option value="range">Range</option>
                  </select>
                </div>
              </div>
              <div style={{ fontSize: '0.71rem', color: '#64748B' }}>
                Mapped CDS Field (locked): <code>{editingFilter.draft.technicalFieldName}</code>
              </div>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', padding: '10px 16px', borderTop: '1px solid #E2ECF5', background: '#F8FAFC' }}>
              <button type="button" className="sac-topn-btn" onClick={() => setEditingFilter(null)}>Cancel</button>
              <button
                type="button"
                className="btn-generate"
                style={{ padding: '6px 14px', fontSize: '0.8rem' }}
                onClick={() => {
                  if (onUpdateFilter) {
                    onUpdateFilter(editingFilter.modelId, editingFilter.draft.filter_id, {
                      displayLabel: editingFilter.draft.displayLabel,
                      description: editingFilter.draft.description,
                      controlType: editingFilter.draft.controlType,
                      filterType: editingFilter.draft.controlType,
                      selectionMode: editingFilter.draft.selectionMode,
                    });
                  }
                  setEditingFilter(null);
                }}
              >
                Save Filter
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default ModelRecommendationsPanel;
