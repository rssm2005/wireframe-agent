import { useRef } from 'react';
import { AlertCircle, CheckCircle2 } from 'lucide-react';
import { checkFormula } from '../../utils/formula';
import { SelectField } from './fields';

const OPERATORS = ['+', '-', '*', '/', '(', ')', '* 100'];

/** A formula with fields and operators to click, checked while typing. `result` is its value on the sample data. */
const FormulaField = ({ value, onChange, measures, dimensions, fields, result }) => {
  const box = useRef(null);
  const check = checkFormula(value, fields);
  const insert = (text) => {
    const el = box.current;
    const [from, to] = [el?.selectionStart ?? value.length, el?.selectionEnd ?? value.length];
    const before = value.slice(0, from);
    const space = before && !/[\s(]$/.test(before) && text !== ')' ? ' ' : '';
    const next = `${before}${space}${text}${value.slice(to)}`;
    onChange(next);
    const at = before.length + space.length + text.length;
    requestAnimationFrame(() => { el?.focus(); el?.setSelectionRange(at, at); });
  };
  const FUNCTIONS = [['', 'Choose'], ['AVG', 'Average of'], ['MIN', 'Lowest'], ['MAX', 'Highest'], ['COUNT_DISTINCT', 'Number of different']];
  return (
    <div className="edit-formula">
      <label htmlFor="edit-formula-text">Formula</label>
      <textarea
        id="edit-formula-text"
        ref={box}
        rows={3}
        spellCheck={false}
        value={value}
        placeholder="(NetAmount - CostAmount) / NetAmount * 100"
        aria-invalid={Boolean(value.trim()) && !check.ok}
        onChange={(e) => onChange(e.target.value)}
      />
      <div className="edit-operators">
        {OPERATORS.map((o) => <button key={o} type="button" onClick={() => insert(o)}>{o}</button>)}
        <button type="button" className="is-clear" onClick={() => onChange('')}>Clear</button>
      </div>
      <span className="edit-label">Click a measure to insert it</span>
      <div className="edit-chips">
        {measures.map((m) => (
          <button key={m.technical_name} type="button" title={m.technical_name} onClick={() => insert(m.technical_name)}>{m.label || m.technical_name}</button>
        ))}
      </div>
      <SelectField
        label="Insert a function"
        value=""
        options={FUNCTIONS.flatMap(([fn, text]) => (fn ? (fn === 'COUNT_DISTINCT' ? dimensions : measures).map((f) => [`${fn}(${f.technical_name})`, `${text} ${f.label || f.technical_name}`]) : [['', 'Average, lowest, highest, count…']]))}
        onChange={(v) => v && insert(v)}
      />
      {value.trim() && (
        <p className={`edit-check ${check.ok ? 'is-ok' : 'is-bad'}`} role="status">
          {check.ok ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
          <span>{check.ok ? <>Result: <strong>{result || 'no value'}</strong></> : check.error}</span>
        </p>
      )}
    </div>
  );
};

export default FormulaField;
