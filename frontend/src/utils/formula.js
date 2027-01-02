/** Formulas typed by the user for a KPI or a chart, e.g. "SUM(NetAmount) / SUM(Quantity)". */

export const FORMULA_FUNCTIONS = ['SUM', 'AVG', 'MIN', 'MAX', 'COUNT', 'COUNT_DISTINCT'];
/** Stands for the calculated measure wherever a chart expects a field name. */
export const FORMULA_MEASURE = 'CalculatedMeasure';
const NUMBER = /^\d+(?:\.\d+)?$/;
const bad = (error) => ({ ok: false, error, formula: '', fields: [], isPercent: false, additive: false });

/**
 * Checks a formula against the fields of one model and returns it in full form: a measure without a
 * function gets its own calculation, so "NetAmount / Quantity" becomes "SUM(NetAmount) / SUM(Quantity)".
 * `additive` is true when results of parts add up to the result of the whole (sums and differences only).
 */
export function checkFormula(text, fields = []) {
  const source = String(text || '').trim();
  if (!source) return bad('Type a formula, for example SUM(Sales) - SUM(Cost).');
  const tokens = source.match(/\d+(?:\.\d+)?(?![\w.])|[A-Za-z_]\w*|[-+*/()]|\S+?/g) || [];
  const byName = new Map(fields.map((f) => [f.technical_name.toLowerCase(), f]));
  const used = new Set();
  let at = 0;
  let additive = true;
  const fail = (message) => { throw new Error(message); };
  const expect = (t) => { if (tokens[at++] !== t) fail(t === ')' ? 'A closing bracket ")" is missing.' : `"${t}" is missing.`); };
  const fieldAt = (name) => {
    const f = name && byName.get(name.toLowerCase());
    if (!f) fail(name && /^\w/.test(name) ? `"${name}" is not a field of this model.` : 'A field name is missing.');
    used.add(f.technical_name);
    return f;
  };

  const factor = () => {
    const t = tokens[at++];
    if (t === undefined) fail('The formula is not complete.');
    if (t === '-') return { text: `-${factor().text}`, constant: false };
    if (t === '(') {
      const inner = expression();
      expect(')');
      return { text: `(${inner.text})`, constant: inner.constant };
    }
    if (NUMBER.test(t)) return { text: t, constant: true };
    if (!/^[A-Za-z_]/.test(t)) fail(`"${t}" cannot be used here.`);
    if (tokens[at] !== '(') {
      const f = fieldAt(t);
      if (f.role !== 'measure') fail(`${f.label || t} is not a number. Use COUNT_DISTINCT(${f.technical_name}) to count it.`);
      const { mode, formula } = f.calculation || { mode: 'SUM' };
      if (mode === 'NONE') fail(`${f.label || t} cannot be calculated, because the data model does not say how.`);
      if (mode !== 'SUM') additive = false;
      return { text: mode === 'FORMULA' ? `(${formula})` : `${mode}(${f.technical_name})`, constant: false };
    }
    const fn = t.toUpperCase();
    at += 1;
    if (fn === 'ABS') {
      additive = false;
      const inner = expression();
      expect(')');
      return { text: `ABS(${inner.text})`, constant: inner.constant };
    }
    if (!FORMULA_FUNCTIONS.includes(fn)) fail(`"${t}" is not a function. Use ${FORMULA_FUNCTIONS.join(', ')} or ABS.`);
    const f = fieldAt(tokens[at++]);
    expect(')');
    const counts = fn.startsWith('COUNT');
    if (!counts && f.role !== 'measure') fail(`${f.label || f.technical_name} is not a number. Use COUNT_DISTINCT to count it.`);
    if (fn === 'SUM' && f.calculation && f.calculation.mode !== 'SUM') {
      fail(`${f.label || f.technical_name} is a ratio or an average, so it cannot be added up. Use AVG(${f.technical_name}).`);
    }
    if (!['SUM', 'COUNT'].includes(fn)) additive = false;
    return { text: `${fn}(${f.technical_name})`, constant: false };
  };
  const chain = (next, ops) => {
    let left = next();
    while (ops.includes(tokens[at])) {
      const op = tokens[at++];
      const right = next();
      // A total stays a total when it is scaled, or when another total is added or taken away.
      if (op === '/' ? !right.constant : op === '*' ? !left.constant && !right.constant : left.constant !== right.constant) additive = false;
      left = { text: `${left.text} ${op} ${right.text}`, constant: left.constant && right.constant };
    }
    return left;
  };
  const product = () => chain(factor, ['*', '/']);
  function expression() { return chain(product, ['+', '-']); }

  try {
    const result = expression();
    if (at < tokens.length) fail(tokens[at] === ')' ? 'There is one closing bracket ")" too many.' : `An operator such as + or / is missing before "${tokens[at]}".`);
    if (!used.size) fail('Use at least one field of the model.');
    return { ok: true, error: '', formula: result.text, fields: [...used], isPercent: /\*\s*100$|^100\s*\*/.test(result.text), additive };
  } catch (err) {
    return bad(err.message);
  }
}

/** The result of a formula in the form the charts use for a measure, so it is drawn like any other one. */
export function formulaField({ formula, label, format = 'auto', unit = '' }, fields = []) {
  const check = checkFormula(formula, fields);
  const used = check.fields.map((name) => fields.find((f) => f.technical_name === name));
  const isMoney = (f) => f.semantic_type === 'currency' || Boolean(f.currency_field);
  const money = used.find(isMoney);
  // Amount per document is an amount; amount divided by amount is a plain number.
  const [top, ...below] = check.formula.split('/');
  const moneyIn = (part) => used.some((f) => isMoney(f) && new RegExp(`\\b${f.technical_name}\\b`).test(part));
  const amount = moneyIn(top) && !moneyIn(below.join('/'));
  const kind = format !== 'auto' ? format : check.isPercent ? 'percent' : amount ? 'currency' : 'number';
  return {
    technical_name: FORMULA_MEASURE,
    label: label || 'Calculated value',
    role: 'measure',
    semantic_type: { percent: 'ratio', currency: 'currency', days: 'duration' }[kind] || 'number',
    unit: kind === 'days' ? 'days' : unit,
    ...(kind === 'currency' ? { currency_field: money?.currency_field } : {}),
    additivity: check.additive ? 'additive' : 'non_additive',
    calculation: check.ok ? { mode: 'FORMULA', formula: check.formula, additive: check.additive } : { mode: 'NONE' },
    formulaError: check.error,
  };
}
