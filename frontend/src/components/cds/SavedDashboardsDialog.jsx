import { useEffect, useState } from 'react';
import axios from 'axios';
import { Trash2, X } from 'lucide-react';
import { savedDashboardError } from '../../utils/savedDashboards';

const when = (iso) => new Date(iso).toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });

/** Saves the dashboard on screen (`mode` "save") or lists the saved ones to open or delete ("open"). */
const SavedDashboardsDialog = ({ mode, apiBase = '', suggestedName = '', current = null, replacesDashboard = false, onSave, onOpen, onDeleted, onClose }) => {
  const url = `${apiBase}/api/v1/saved-dashboards`;
  const [name, setName] = useState(current?.name || suggestedName);
  const [list, setList] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirmId, setConfirmId] = useState(null);

  useEffect(() => {
    if (mode !== 'open') return undefined;
    let active = true;
    axios.get(url).then((res) => active && setList(res.data)).catch((err) => active && setError(savedDashboardError(err)));
    return () => { active = false; };
  }, [mode, url]);

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const run = async (action) => {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(savedDashboardError(err));
    } finally {
      setBusy(false);
    }
  };

  const save = (id) => run(() => onSave(name.trim(), id));
  const remove = (id) => run(async () => {
    await axios.delete(`${url}/${id}`);
    setList((prev) => prev.filter((d) => d.id !== id));
    setConfirmId(null);
    onDeleted(id);
  });

  const title = mode === 'save' ? 'Save Dashboard' : 'Saved Dashboards';
  return (
    <div className="saved-dialog-backdrop" onClick={onClose}>
      <div className="saved-dialog" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="saved-dialog-head">
          <h3>{title}</h3>
          <button type="button" className="saved-dialog-icon" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>

        {mode === 'save' ? (
          <form onSubmit={(e) => { e.preventDefault(); if (name.trim() && !busy) save(current?.id); }}>
            <div className="saved-dialog-body">
              <label htmlFor="saved-dashboard-name">Name</label>
              <input id="saved-dashboard-name" className="demo-search" value={name} maxLength={80} autoFocus onChange={(e) => setName(e.target.value)} />
              <p className="saved-dialog-note">Saves the KPIs, charts, filters, edits and sample data. SAP records are not saved, but the sample data can contain names from SAP, such as customers.</p>
              {error && <p className="saved-dialog-error" role="alert">{error}</p>}
            </div>
            <div className="saved-dialog-foot">
              <button type="button" className="sac-topn-btn" onClick={onClose}>Cancel</button>
              {current && <button type="button" className="sac-topn-btn" disabled={busy || !name.trim()} onClick={() => save(null)}>Save as New</button>}
              <button type="submit" className="btn-generate" disabled={busy || !name.trim()}>{busy ? 'Saving…' : current ? 'Update' : 'Save'}</button>
            </div>
          </form>
        ) : (
          <div className="saved-dialog-body">
            {replacesDashboard && <p className="saved-dialog-note">Opening one replaces the dashboard on screen. Save that first if you still need it.</p>}
            {error && <p className="saved-dialog-error" role="alert">{error}</p>}
            {!list && !error && <p className="saved-dialog-note">Loading…</p>}
            {list?.length === 0 && <p className="saved-dialog-note">Nothing saved yet. Generate a dashboard and press Save.</p>}
            <ul className="saved-dialog-list">
              {(list || []).map((d) => (
                <li key={d.id}>
                  <div className="saved-dialog-item">
                    <strong title={d.name}>{d.name}</strong>
                    <span>{when(d.saved_at)} · {d.kpi_count} KPIs · {d.chart_count} charts</span>
                  </div>
                  {confirmId === d.id ? (
                    <>
                      <button type="button" className="sac-topn-btn" disabled={busy} onClick={() => setConfirmId(null)}>Keep</button>
                      <button type="button" className="sac-topn-btn is-danger" disabled={busy} onClick={() => remove(d.id)}>Delete</button>
                    </>
                  ) : (
                    <>
                      <button type="button" className="saved-dialog-icon" disabled={busy} onClick={() => setConfirmId(d.id)} aria-label={`Delete ${d.name}`}><Trash2 size={15} /></button>
                      <button type="button" className="btn-generate" disabled={busy} onClick={() => run(() => onOpen(d.id))}>Open</button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
};

export default SavedDashboardsDialog;
