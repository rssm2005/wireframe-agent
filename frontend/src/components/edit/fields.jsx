/** Form parts shared by the chart, KPI and filter panels. */
import { useId } from 'react';
import { ChevronDown, Plus, Trash2 } from 'lucide-react';
import { CY_COLOR } from '../sac/comparisonChartOptions';

export const Section = ({ title, children }) => (
  <section className="edit-section">
    <h4>{title}</h4>
    {children}
  </section>
);

export const Row = ({ children }) => <div className="edit-row">{children}</div>;

export const TextField = ({ label, value, onChange, placeholder }) => {
  const id = useId();
  return (
    <div className="edit-field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="text" value={value ?? ''} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
};

/** options: [value, label] pairs. */
export const SelectField = ({ label, value, options, onChange, hint }) => {
  const id = useId();
  return (
    <div className="edit-field">
      <label htmlFor={id}>{label}</label>
      <span className="edit-select">
        <select id={id} value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
          {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
        </select>
        <ChevronDown size={13} aria-hidden="true" />
      </span>
      {hint && <p className="edit-hint">{hint}</p>}
    </div>
  );
};

export const Segmented = ({ label, value, options, onChange }) => (
  <div className="edit-field">
    {label && <span className="edit-label">{label}</span>}
    <div className="edit-segmented" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={String(v)} type="button" aria-pressed={value === v} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  </div>
);

export const Toggle = ({ label, checked, onChange }) => (
  <label className="edit-toggle">
    <span>{label}</span>
    <input type="checkbox" role="switch" checked={checked} onChange={(e) => onChange(e.target.checked)} />
  </label>
);

const SWATCHES = [CY_COLOR, '#0B2545', '#0E9AA7', '#16865B', '#D9822B', '#7A5BC4', '#C93545'];

export const ColorField = ({ label, value, fallback = CY_COLOR, swatches = SWATCHES, onChange }) => (
  <div className="edit-field">
    <span className="edit-label">{label}</span>
    <div className="edit-colors">
      {swatches.map((hex) => (
        <button key={hex} type="button" aria-label={`${label} ${hex}`} aria-pressed={(value || fallback).toUpperCase() === hex} style={{ background: hex }} onClick={() => onChange(hex)} />
      ))}
      <input type="color" aria-label={`${label}, own colour`} value={value || fallback} onChange={(e) => onChange(e.target.value)} />
      {value && <button type="button" className="edit-link" onClick={() => onChange(null)}>Standard</button>}
    </div>
  </div>
);

/** Filters of this widget only: a field and the values that stay. */
export const WidgetFilters = ({ filters, dimensions, valuesOf, onChange }) => {
  const set = (i, patch) => onChange(filters.map((f, x) => (x === i ? { ...f, ...patch } : f)));
  return (
    <>
      {filters.map((f, i) => (
        <div key={`${f.field}-${i}`} className="edit-filter">
          <div className="edit-filter-head">
            <SelectField label="Field" value={f.field} options={[['', 'Choose a field'], ...dimensions.map((d) => [d.technical_name, d.label || d.technical_name])]} onChange={(field) => set(i, { field, values: [] })} />
            <button type="button" className="edit-icon" aria-label="Remove this filter" onClick={() => onChange(filters.filter((_, x) => x !== i))}><Trash2 size={14} /></button>
          </div>
          {f.field && (
            <div className="edit-values">
              {valuesOf(f.field).map(([v, text]) => (
                <label key={v}>
                  <input type="checkbox" checked={f.values.includes(v)} onChange={(e) => set(i, { values: e.target.checked ? [...f.values, v] : f.values.filter((x) => x !== v) })} />
                  <span>{text}</span>
                </label>
              ))}
            </div>
          )}
        </div>
      ))}
      <button type="button" className="edit-add" onClick={() => onChange([...filters, { field: '', values: [] }])}><Plus size={13} /> Add filter</button>
    </>
  );
};
