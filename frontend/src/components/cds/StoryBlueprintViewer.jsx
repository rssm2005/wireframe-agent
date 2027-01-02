import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Copy, Download, LayoutTemplate, X } from 'lucide-react';
import '../edit/editPanel.css';

const sentence = (action) => `${action[0].toUpperCase()}${action.slice(1).replace(/_/g, ' ')}`;
const shown = (v) => (Array.isArray(v) ? v.map(shown).join(', ') : v && typeof v === 'object' ? Object.entries(v).map(([k, x]) => `${k}: ${shown(x)}`).join(', ') : String(v));

/** The build plan for SAP Analytics Cloud: checks, widgets with their sources, steps and the JSON itself. */
const StoryBlueprintViewer = ({ blueprint: bp, onDownload, onClose }) => {
  const [tab, setTab] = useState('overview');
  const [copied, setCopied] = useState(false);
  const json = JSON.stringify(bp, null, 2);
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(json);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  const widgets = [...bp.kpis, ...bp.pages.flatMap((p) => p.widgets)];
  const { ready, checks } = bp.validation;
  const place = ({ x, y, width, height }) => `${x}, ${y} · ${width} × ${height}`;
  const calculation = (w) => w.measureDetails.map((m) => {
    const calc = bp.calculatedMeasures.find((c) => c.name === m.name && c.modelId === w.dataSource.modelId);
    return calc?.formula || `${m.aggregation || 'Standard'} of ${m.name}`;
  }).join(', ');
  const tabs = [['overview', 'Overview'], ['widgets', `Widgets (${widgets.length + bp.inputControls.length})`], ['steps', `Steps (${bp.steps.length})`], ['json', 'JSON']];
  return (
    <div className="edit-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="edit-panel is-modal story-plan" role="dialog" aria-modal="true" aria-label="Blueprint">
        <header className="edit-head">
          <span className="edit-head-icon"><LayoutTemplate size={17} /></span>
          <div><span className="edit-kind">Blueprint for SAP Analytics Cloud</span><h3>{bp.name}</h3></div>
          <button type="button" className="edit-btn" onClick={copy}><Copy size={13} /> {copied ? 'Copied' : 'Copy JSON'}</button>
          <button type="button" className="edit-btn is-primary" onClick={onDownload}><Download size={13} /> Download JSON</button>
          <button type="button" className="edit-icon" onClick={onClose} aria-label="Close blueprint"><X size={17} /></button>
        </header>
        <div className="edit-tabs" role="tablist">
          {tabs.map(([id, text]) => <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>{text}</button>)}
        </div>
        <div className="edit-body">
          {tab === 'overview' && (
            <>
              <p className={`edit-check ${ready ? 'is-ok' : 'is-bad'}`} style={{ marginTop: 14 }}>
                {ready ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
                <span>{ready ? 'All required checks passed.' : 'Please correct the points marked below before you use this blueprint.'}</span>
              </p>
              <div className="story-columns">
                <section className="edit-section">
                  <h4>Checks</h4>
                  <ul className="story-checks">
                    {checks.map((c) => (
                      <li key={c.rule} className={c.problems.length ? 'is-open' : ''}>
                        {c.problems.length ? <AlertTriangle size={14} /> : <CheckCircle2 size={14} />}
                        <span>{c.rule}{c.problems.length > 0 && <small>{c.problems.join(' ')}</small>}</span>
                      </li>
                    ))}
                  </ul>
                </section>
                <section className="edit-section">
                  <h4>Data sources</h4>
                  {bp.dataSources.map((s) => (
                    <div key={s.modelId} className="story-source">
                      <strong>{s.label}</strong>
                      <code>{s.modelId}</code>
                      <span>{s.usedBy.length} widgets, {s.measures.length} measures, {s.dimensions.length} dimensions{s.calculatedMeasures.length ? `, ${s.calculatedMeasures.length} calculated` : ''}</span>
                    </div>
                  ))}
                  <h4>Please note</h4>
                  {bp.notes.map((n) => <p key={n} className="edit-hint">{n}</p>)}
                </section>
              </div>
            </>
          )}
          {tab === 'widgets' && (
            <table className="story-table">
              <thead><tr><th>Widget</th><th>Type</th><th>Source model</th><th>Calculation</th><th>By</th><th>Position · size</th></tr></thead>
              <tbody>
                {bp.inputControls.map((f) => <tr key={f.id}><td>{f.label.title}</td><td>Input Control</td><td>{f.dataSource.label}</td><td>Works on {f.linkedWidgets.length} widgets</td><td>{f.dimension}</td><td>{place(f.layout)}</td></tr>)}
                {widgets.map((w) => <tr key={w.id}><td>{w.label.title}</td><td>{w.sacType}</td><td>{w.dataSource.label}</td><td>{calculation(w)}</td><td>{w.bindings.dimensions.join(', ')}</td><td>{place(w.layout)}</td></tr>)}
              </tbody>
            </table>
          )}
          {tab === 'steps' && (
            <table className="story-table">
              <thead><tr><th>No.</th><th>Action</th><th>Values</th></tr></thead>
              <tbody>{bp.steps.map((s) => <tr key={s.step}><td>{s.step}</td><td>{sentence(s.action)}</td><td>{Object.entries(s.params).map(([k, v]) => `${k}: ${shown(v)}`).join(' · ')}</td></tr>)}</tbody>
            </table>
          )}
          {tab === 'json' && <pre className="story-json">{json}</pre>}
        </div>
      </div>
    </div>
  );
};

export default StoryBlueprintViewer;
