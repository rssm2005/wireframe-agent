import { useEffect, useState } from 'react';
import { Copy, RotateCcw, Trash2, X } from 'lucide-react';
import './editPanel.css';

/**
 * Frame of all edit panels: docked at the right of the dashboard like the builder in SAP Analytics
 * Cloud, or as a dialog (`modal`) where there is no dashboard beside it. tabs: [id, label, content].
 */
const EditPanel = ({ kind, title, icon: Icon, tabs, problem = '', modal = false, applyLabel = 'Apply', onApply, onCancel, onReset, onDuplicate, onRemove }) => {
  const [tab, setTab] = useState(tabs[0][0]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onCancel(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });
  const panel = (
    <aside className={`edit-panel ${modal ? 'is-modal' : ''}`} role="dialog" aria-label={`Edit ${kind}`} onClick={(e) => e.stopPropagation()}>
      <header className="edit-head">
        <span className="edit-head-icon"><Icon size={16} /></span>
        <div>
          <span className="edit-kind">{kind}</span>
          <h3 title={title}>{title || 'Untitled'}</h3>
        </div>
        <button type="button" className="edit-icon" onClick={onCancel} aria-label="Close without changes"><X size={17} /></button>
      </header>
      {tabs.length > 1 && (
        <div className="edit-tabs" role="tablist">
          {tabs.map(([id, label]) => <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>{label}</button>)}
        </div>
      )}
      <div className="edit-body">{tabs.find(([id]) => id === tab)[2]}</div>
      <footer className="edit-foot">
        {problem && <p className="edit-problem" role="status">{problem}</p>}
        <div className="edit-actions">
          {onRemove && <button type="button" className="edit-icon is-danger" onClick={onRemove} title="Remove" aria-label={`Remove ${kind}`}><Trash2 size={15} /></button>}
          {onDuplicate && <button type="button" className="edit-icon" onClick={onDuplicate} title="Duplicate" aria-label={`Duplicate ${kind}`}><Copy size={15} /></button>}
          {onReset && <button type="button" className="edit-icon" onClick={onReset} title="Back to the version of the AI" aria-label={`Reset ${kind}`}><RotateCcw size={15} /></button>}
          <span className="edit-space" />
          <button type="button" className="edit-btn" onClick={onCancel}>Cancel</button>
          <button type="button" className="edit-btn is-primary" disabled={Boolean(problem)} onClick={onApply}>{applyLabel}</button>
        </div>
      </footer>
    </aside>
  );
  return modal ? <div className="edit-backdrop" onClick={onCancel}>{panel}</div> : panel;
};

export default EditPanel;
