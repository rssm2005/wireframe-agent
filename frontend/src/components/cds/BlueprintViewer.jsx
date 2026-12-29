import { useState, useMemo } from 'react';
import {
  X, Download, Copy, Check, Layout, Layers, Database, Palette, Move, CheckCircle2,
  AlertTriangle, FileJson, BookOpen, Calculator, ChevronDown, ChevronRight,
} from 'lucide-react';

const SECTIONS = [
  { id: 'overview', label: 'Overview & Metadata', icon: Layout },
  { id: 'formulas', label: 'Calculated Measures', icon: Calculator },
  { id: 'builder', label: 'Builder & Bindings', icon: Database },
  { id: 'styling', label: 'Styling (HEX & Fonts)', icon: Palette },
  { id: 'sac_guide', label: 'SAC Guide & Coords', icon: BookOpen },
  { id: 'json', label: 'JSON Viewer', icon: FileJson },
];

const safeLabel = (item) => {
  if (item === null || item === undefined) return '';
  if (typeof item === 'string' || typeof item === 'number' || typeof item === 'boolean') return String(item);
  if (typeof item === 'object') {
    return String(item.displayLabel || item.label || item.name || item.technicalFieldName || item.field || item.filter_id || JSON.stringify(item));
  }
  return String(item);
};

const safeFieldCode = (item) => {
  if (item === null || item === undefined) return '';
  if (typeof item === 'string' || typeof item === 'number') return String(item);
  if (typeof item === 'object') {
    return String(item.technicalFieldName || item.field || item.filter_id || '');
  }
  return '';
};

const collectHexColors = (obj, prefix = '', out = []) => {
  if (!obj || typeof obj !== 'object') return out;
  if (Array.isArray(obj)) {
    obj.forEach((v, i) => collectHexColors(v, `${prefix}[${i}]`, out));
    return out;
  }
  Object.entries(obj).forEach(([k, v]) => {
    const path = prefix ? `${prefix}.${k}` : k;
    if (typeof v === 'string' && /^#[0-9A-Fa-f]{6}$/.test(v)) {
      out.push([path, v]);
    } else if (v && typeof v === 'object') {
      collectHexColors(v, path, out);
    }
  });
  return out;
};

const SyntaxHighlightedJson = ({ data }) => {
  const jsonStr = useMemo(() => {
    try {
      return JSON.stringify(data, null, 2);
    } catch (e) {
      return `// Serialization error: ${e?.message || 'Unable to serialize blueprint'}`;
    }
  }, [data]);

  const lines = useMemo(() => jsonStr.split('\n'), [jsonStr]);

  const renderLine = (line) => {
    const m = line.match(/^(\s*)"([^"]+)":\s*(.*)$/);
    if (m) {
      const [, indent, key, rest] = m;
      let valColor = '#E2E8F0';
      if (rest.startsWith('"')) valColor = '#86EFAC';
      else if (/^(true|false)/.test(rest)) valColor = '#FBBF24';
      else if (/^null/.test(rest)) valColor = '#F87171';
      else if (/^-?\d/.test(rest)) valColor = '#93C5FD';
      return (
        <>
          <span>{indent}</span>
          <span style={{ color: '#7DD3FC' }}>&quot;{key}&quot;</span>
          <span style={{ color: '#94A3B8' }}>: </span>
          <span style={{ color: valColor }}>{rest}</span>
        </>
      );
    }
    return <span style={{ color: line.trim().startsWith('"') ? '#86EFAC' : '#CBD5E1' }}>{line}</span>;
  };

  return (
    <pre className="bp-json-pre">
      {lines.map((ln, idx) => (
        <div key={idx}>{renderLine(ln)}</div>
      ))}
    </pre>
  );
};

const ExpandableCard = ({ title, defaultOpen = true, badge = null, children }) => {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div style={{ border: '1px solid #D8E5F1', borderRadius: '6px', background: '#FFFFFF', overflow: 'hidden' }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '9px 12px',
          background: '#F4F8FD',
          border: 'none',
          borderBottom: open ? '1px solid #D8E5F1' : 'none',
          cursor: 'pointer',
          color: '#163A5F',
          fontWeight: 700,
          fontSize: '0.78rem',
        }}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          {title}
        </span>
        {badge}
      </button>
      {open && <div style={{ padding: '12px' }}>{children}</div>}
    </div>
  );
};

const BlueprintViewer = ({ blueprint, onClose }) => {
  const [activeSection, setActiveSection] = useState('overview');
  const [copied, setCopied] = useState(false);

  const validation = useMemo(() => {
    const issues = [];
    if (!blueprint || typeof blueprint !== 'object') {
      issues.push('Blueprint payload is missing or not a valid JSON object.');
    } else {
      if (!blueprint.dashboard) issues.push('Missing dashboard metadata section.');
      if (!Array.isArray(blueprint.widgets)) issues.push('Missing widgets array.');
    }
    return {
      isValid: issues.length === 0,
      issues,
    };
  }, [blueprint]);

  const widgets = useMemo(() => (Array.isArray(blueprint?.widgets) ? blueprint.widgets : []), [blueprint]);
  const [selectedWidgetId, setSelectedWidgetId] = useState(() => widgets[0]?.widgetId || '');

  const selectedWidget = useMemo(
    () => widgets.find((w) => w.widgetId === selectedWidgetId) || widgets[0] || null,
    [widgets, selectedWidgetId],
  );

  const dash = blueprint?.dashboard || {};
  const calcMeasures = Array.isArray(blueprint?.calculatedMeasures) ? blueprint.calculatedMeasures : [];
  const compatSummary = blueprint?.sacCompatibilitySummary || {};

  const handleCopyJson = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(blueprint, null, 2));
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const handleExport = () => {
    if (!blueprint) return;
    const jsonStr = JSON.stringify(blueprint, null, 2);
    const blob = new Blob([jsonStr], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${dash.sourceTechnicalName || dash.dashboardId || 'cds'}_sac_blueprint_v${blueprint.blueprintVersion || '2.0.0'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const showWidgetSidebar = activeSection === 'builder' || activeSection === 'styling' || activeSection === 'sac_guide';

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(16, 42, 67, 0.55)',
        zIndex: 1300,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '18px',
      }}
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="bp-modal-dialog"
      >
        {/* Header */}
        <div className="bp-modal-header" style={{ padding: '12px 18px', background: '#102A43', color: '#FFFFFF', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <span style={{ fontSize: '0.68rem', color: '#91C9ED', fontWeight: 700 }}>
                SAC DASHBOARD BLUEPRINT v{blueprint?.blueprintVersion || '—'} • REGISTRY v{blueprint?.sacRegistryVersion || '—'}
              </span>
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '4px',
                  padding: '2px 7px',
                  borderRadius: '999px',
                  fontSize: '0.66rem',
                  fontWeight: 700,
                  background: validation.isValid ? 'rgba(19, 134, 92, 0.22)' : 'rgba(208, 68, 82, 0.25)',
                  color: validation.isValid ? '#6EE7B7' : '#FCA5A5',
                  border: `1px solid ${validation.isValid ? '#10B981' : '#EF4444'}`,
                }}
              >
                {validation.isValid ? <CheckCircle2 size={11} /> : <AlertTriangle size={11} />}
                {validation.isValid ? `Valid (${widgets.length} widgets)` : 'Invalid Blueprint'}
              </span>
            </div>
            <h3 style={{ margin: '3px 0 0', fontSize: '1.02rem', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {dash.dashboardName || 'Dashboard Blueprint Viewer'}
            </h3>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexShrink: 0 }}>
            {validation.isValid && (
              <>
                <button type="button" className="sac-header-btn" onClick={handleCopyJson}>
                  {copied ? <Check size={12} /> : <Copy size={12} />} {copied ? 'Copied' : 'Copy JSON'}
                </button>
                <button type="button" className="sac-header-btn" onClick={handleExport}>
                  <Download size={12} /> Download JSON
                </button>
              </>
            )}
            <button type="button" onClick={onClose} style={{ background: 'transparent', border: 'none', color: '#FFFFFF', cursor: 'pointer' }} aria-label="Close Blueprint Viewer">
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Missing / Invalid Blueprint Error State */}
        {!validation.isValid ? (
          <div style={{ padding: '28px', display: 'flex', flexDirection: 'column', gap: '12px', alignItems: 'flex-start' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#B91C1C', fontWeight: 700, fontSize: '0.96rem' }}>
              <AlertTriangle size={20} /> Unable to render Dashboard Blueprint
            </div>
            <div style={{ fontSize: '0.84rem', color: '#334155', lineHeight: 1.5 }}>
              The selected dashboard does not currently have a valid blueprint configuration:
            </div>
            <ul style={{ margin: 0, paddingLeft: '20px', color: '#991B1B', fontSize: '0.82rem' }}>
              {validation.issues.map((iss, idx) => <li key={idx}>{iss}</li>)}
            </ul>
          </div>
        ) : (
          <>
            {/* Section Tabs */}
            <div className="bp-modal-tabs" style={{ display: 'flex', gap: '2px', padding: '0 14px', background: '#F4F8FD', borderBottom: '1px solid #D8E5F1', overflowX: 'auto' }}>
              {SECTIONS.map((s) => {
                const Icon = s.icon;
                const active = activeSection === s.id;
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setActiveSection(s.id)}
                    style={{
                      border: 'none',
                      borderBottom: `3px solid ${active ? '#1769C2' : 'transparent'}`,
                      background: active ? '#FFFFFF' : 'transparent',
                      color: active ? '#1769C2' : '#657C93',
                      fontWeight: active ? 700 : 500,
                      fontSize: '0.74rem',
                      padding: '9px 11px',
                      cursor: 'pointer',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '5px',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    <Icon size={13} /> {s.label}
                  </button>
                );
              })}
            </div>

            {/* Body */}
            <div className={`bp-body-grid ${showWidgetSidebar ? 'has-sidebar' : ''}`}>
              {showWidgetSidebar && (
                <div className="bp-sidebar">
                  <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#657C93', marginBottom: '6px', textTransform: 'uppercase' }}>
                    Widgets ({widgets.length})
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    {widgets.map((w) => {
                      const sel = w.widgetId === selectedWidget?.widgetId;
                      return (
                        <button
                          key={w.widgetId}
                          type="button"
                          onClick={() => setSelectedWidgetId(w.widgetId)}
                          style={{
                            textAlign: 'left',
                            padding: '7px 9px',
                            borderRadius: '4px',
                            border: `1px solid ${sel ? '#1769C2' : '#E2ECF5'}`,
                            background: sel ? '#EAF3FA' : '#FFFFFF',
                            cursor: 'pointer',
                          }}
                        >
                          <div style={{ fontSize: '0.76rem', fontWeight: 700, color: sel ? '#1769C2' : '#163A5F' }}>{w.displayTitle || w.widgetName}</div>
                          <div style={{ fontSize: '0.67rem', color: '#657C93' }}>{w.widgetType} • {w.dashboardPage}</div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="bp-content-pane">
                <div className="bp-content-stack">
                {activeSection === 'overview' && (
                  <>
                    <ExpandableCard title="Dashboard Metadata & Theme">
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: '10px' }}>
                        {[
                          ['Dashboard ID', dash.dashboardId],
                          ['Source CDS View', `${dash.sourceCdsView || '—'} (${dash.sourceTechnicalName || '—'})`],
                          ['Created Timestamp', dash.createdAt || '—'],
                          ['Canvas Size', `${dash.canvasWidth || 1440} × ${dash.canvasHeight || 900} px`],
                          ['Theme', dash.theme || '—'],
                          ['Total Widgets', String(dash.widgetCount ?? widgets.length)],
                          ['Calculated Measures', String(calcMeasures.length)],
                          ['Global Filters', `${(dash.globalFilters || []).length} configured`],
                        ].map(([k, v]) => (
                          <div key={k} style={{ padding: '9px 11px', background: '#F4F8FD', border: '1px solid #D8E5F1', borderRadius: '4px' }}>
                            <div style={{ fontSize: '0.68rem', fontWeight: 700, color: '#657C93', textTransform: 'uppercase' }}>{k}</div>
                            <div style={{ marginTop: '3px', fontWeight: 600, color: '#163A5F', wordBreak: 'break-word' }}>{v}</div>
                          </div>
                        ))}
                      </div>
                    </ExpandableCard>

                    <ExpandableCard title={`Global Filters (${(dash.globalFilters || []).length})`}>
                      {(dash.globalFilters || []).length === 0 ? (
                        <div style={{ color: '#657C93' }}>No global filters configured on this dashboard.</div>
                      ) : (
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                          {(dash.globalFilters || []).map((f, i) => (
                            <span key={i} style={{ padding: '4px 9px', background: '#EAF3FA', border: '1px solid #C8DDF0', borderRadius: '4px', fontSize: '0.74rem', fontWeight: 600, color: '#12345A' }}>
                              {safeLabel(f)} {safeFieldCode(f) ? `(${safeFieldCode(f)})` : ''}
                            </span>
                          ))}
                        </div>
                      )}
                    </ExpandableCard>

                    <ExpandableCard title="Playwright Execution Configuration" defaultOpen={false}>
                      <SyntaxHighlightedJson
                        data={{
                          targetDashboardId: dash.dashboardId,
                          sourceModels: dash.sourceModels || (dash.sourceTechnicalName ? [dash.sourceTechnicalName] : []),
                          expectedWidgetCount: widgets.length,
                          expectedFilterCount: (dash.globalFilters || []).length,
                          viewport: { width: dash.canvasWidth || 1440, height: dash.canvasHeight || 900 },
                          assertions: {
                            verifyKpiCards: widgets.filter((w) => w.widgetType === 'KPI').length,
                            verifyChartsAndTables: widgets.filter((w) => w.widgetType !== 'KPI').length,
                          },
                        }}
                      />
                    </ExpandableCard>
                  </>
                )}

                {activeSection === 'formulas' && (
                  <ExpandableCard title={`Calculated Measures & Formulas (${calcMeasures.length})`}>
                    {calcMeasures.length === 0 ? (
                      <div style={{ color: '#657C93' }}>No derived calculated measures in this blueprint.</div>
                    ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                        {calcMeasures.map((cm, idx) => (
                          <div key={idx} style={{ padding: '10px 12px', background: '#F8FBFF', border: '1px solid #D8E5F1', borderRadius: '6px' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                              <strong style={{ color: '#163A5F' }}>{cm.name}</strong>
                              <span style={{ fontSize: '0.68rem', padding: '2px 7px', borderRadius: '4px', background: '#DCFCE7', color: '#166534', fontWeight: 700 }}>
                                {cm.validation_status || 'valid'} • {cm.output_data_type} ({cm.output_unit_or_currency || '—'})
                              </span>
                            </div>
                            <div style={{ fontSize: '0.76rem', color: '#475569', marginBottom: '6px' }}>{cm.business_description}</div>
                            <code style={{ display: 'block', padding: '6px 8px', background: '#0F172A', color: '#7DD3FC', borderRadius: '4px', fontSize: '0.74rem' }}>
                              {cm.formula}
                            </code>
                            <div style={{ marginTop: '6px', fontSize: '0.7rem', color: '#657C93' }}>
                              Source Fields: {(cm.required_source_fields || []).join(', ')} • Level: {cm.calculation_level} • Null/Zero: {cm.null_zero_handling}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </ExpandableCard>
                )}

                {activeSection === 'builder' && selectedWidget && (
                  <>
                    <ExpandableCard title="Widget Identity & Data Binding">
                      <SyntaxHighlightedJson
                        data={{
                          widgetId: selectedWidget.widgetId,
                          widgetType: selectedWidget.widgetType,
                          displayTitle: selectedWidget.displayTitle,
                          dataBinding: selectedWidget.dataBinding || {},
                        }}
                      />
                    </ExpandableCard>
                    <ExpandableCard title="Chart Builder Configuration">
                      <SyntaxHighlightedJson data={selectedWidget.builderConfig || selectedWidget.chartConfig || {}} />
                    </ExpandableCard>
                    {selectedWidget.tableConfig && (
                      <ExpandableCard title="Analytical Table Configuration">
                        <SyntaxHighlightedJson data={selectedWidget.tableConfig} />
                      </ExpandableCard>
                    )}
                  </>
                )}

                {activeSection === 'styling' && selectedWidget && (() => {
                  const styleObj = selectedWidget.styling || selectedWidget.style || {};
                  const hexList = collectHexColors(styleObj);
                  return (
                    <>
                      <ExpandableCard title={`HEX Color Palette (${hexList.length} tokens)`}>
                        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                          {hexList.slice(0, 24).map(([path, hex], i) => (
                            <div key={`${path}-${i}`} style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', padding: '4px 8px', border: '1px solid #D8E5F1', borderRadius: '4px', background: '#FFFFFF' }}>
                              <span style={{ width: '13px', height: '13px', borderRadius: '2px', background: hex, border: '1px solid #CBD5E1' }} />
                              <span style={{ fontSize: '0.71rem' }}><strong>{path}</strong>: {hex}</span>
                            </div>
                          ))}
                        </div>
                      </ExpandableCard>
                      <ExpandableCard title="Complete Per-Widget Styling Blueprint">
                        <SyntaxHighlightedJson data={styleObj} />
                      </ExpandableCard>
                    </>
                  );
                })()}

                {activeSection === 'sac_guide' && (() => {
                  const kpiWidgets = widgets.filter((w) => String(w.widgetType || '').toLowerCase().includes('numeric') || String(w.widgetType || '').toLowerCase() === 'kpi');
                  const chartWidgets = widgets.filter((w) => !kpiWidgets.includes(w));
                  const filterList = dash.globalFilters || [];
                  return (
                    <>
                      {selectedWidget && (
                        <ExpandableCard title="Selected Widget Position & SAC Compatibility">
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: '8px', marginBottom: '10px' }}>
                            {['x', 'y', 'width', 'height', 'zIndex'].map((coord) => (
                              <div key={coord} style={{ padding: '8px', background: '#EAF3FA', border: '1px solid #C8DDF0', borderRadius: '4px', textAlign: 'center' }}>
                                <div style={{ fontSize: '0.68rem', color: '#657C93', textTransform: 'uppercase' }}>{coord}</div>
                                <div style={{ fontSize: '1.05rem', fontWeight: 700, color: '#1769C2' }}>{selectedWidget.position?.[coord] ?? '—'}</div>
                              </div>
                            ))}
                          </div>
                          <div style={{ fontSize: '0.74rem', color: '#475569' }}>
                            Compatibility: <strong>{selectedWidget.sacCompatibility?.status || 'native'}</strong> · {selectedWidget.sacCompatibility?.notes || ''} · Summary: Native {compatSummary.nativeCount ?? 0}, Limited {compatSummary.limitedCount ?? 0}
                          </div>
                        </ExpandableCard>
                      )}
                      <ExpandableCard title={`Step-by-Step SAC Build Guide (${dash.sourceTechnicalName || 'CDS Model'})`}>
                        <ol style={{ margin: 0, paddingLeft: '18px', lineHeight: 1.7 }}>
                          <li>Connect SAC Live Data / Model to CDS View <code>{dash.sourceTechnicalName || '—'}</code> ({dash.sourceCdsView || '—'}).</li>
                          <li>Add {filterList.length} Input Control(s): {filterList.slice(0, 5).map((f) => safeLabel(f)).join(', ') || 'None'}.</li>
                          <li>Add {kpiWidgets.length} Numeric Point KPI(s): {kpiWidgets.map((w) => w.displayTitle).join(', ') || 'None'}.</li>
                          <li>Add {chartWidgets.length} Chart/Table widget(s) and enable <strong>Linked Analysis → All Widgets on This Page</strong>.</li>
                        </ol>
                      </ExpandableCard>
                    </>
                  );
                })()}

                {activeSection === 'json' && (
                  <ExpandableCard title={`Complete Validated Blueprint JSON (${widgets.length} widgets)`}>
                    <SyntaxHighlightedJson data={blueprint} />
                  </ExpandableCard>
                )}
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default BlueprintViewer;
