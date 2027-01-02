import { LayoutDashboard } from 'lucide-react';
import { combinedChoices, combinedName, MAX_CHARTS, MAX_KPIS, modelLabel } from '../../utils/combinedDashboard';
import { Segmented, TextField } from '../edit/fields';
import '../edit/editPanel.css';

/** Several models: one dashboard for all or one each, and what goes on the common one. */
const CombinedDashboardCard = ({ models, combine, onCombine }) => {
  const { kpis, charts, suggested } = combinedChoices(models);
  const exists = (list, ids) => ids.filter((id) => list.some((w) => w.widget_id === id));
  const picked = combine.picked ? { kpis: exists(kpis, combine.picked.kpis), charts: exists(charts, combine.picked.charts) } : suggested;
  const toggle = (key, id) => onCombine({ picked: { ...picked, [key]: picked[key].includes(id) ? picked[key].filter((x) => x !== id) : [...picked[key], id] } });
  const list = (key, title, items, max) => (
    <div>
      <h4>{title} <span>{picked[key].length} of {max} picked</span></h4>
      {items.map((w) => {
        const on = picked[key].includes(w.widget_id);
        const at = models.findIndex((m) => m.id === w.source_model_id);
        return (
          <label key={w.widget_id} className={`combine-item ${on ? '' : 'is-off'}`}>
            <input type="checkbox" checked={on} disabled={!on && picked[key].length >= max} onChange={() => toggle(key, w.widget_id)} />
            <span>{w.label}</span>
            <span className={`combine-model is-${at % 4}`} title={w.source_model_id}>{modelLabel(models[at].analysis, w.source_model_id)}</span>
          </label>
        );
      })}
    </div>
  );
  return (
    <div className="demo-card" data-testid="combined-dashboard">
      <div className="demo-card-header"><h3><LayoutDashboard size={17} color="#1769C2" /> Dashboard Content</h3></div>
      <div className="combine-head">
        <Segmented label="Models" value={combine.on} options={[[true, 'One dashboard for all models'], [false, 'One for each model']]} onChange={(on) => onCombine({ on })} />
        {combine.on && <TextField label="Dashboard name" value={combine.name} placeholder={combinedName(models)} onChange={(name) => onCombine({ name: name.slice(0, 80) })} />}
      </div>
      {combine.on && (
        <div className="combine-grid">
          {list('kpis', 'KPIs', kpis, MAX_KPIS)}
          {list('charts', 'Charts', charts, MAX_CHARTS)}
        </div>
      )}
    </div>
  );
};

export default CombinedDashboardCard;
