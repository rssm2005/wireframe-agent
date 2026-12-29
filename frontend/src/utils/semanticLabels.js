/**
 * Universal Semantic Label & SAP Period Formatting Layer.
 *
 * Pure ES module (no React / DOM dependencies).
 * Priority for resolving field display labels:
 * 1. CDS field description (when concise and business-friendly)
 * 2. Business metadata label (field.label)
 * 3. Existing semantic mapping (safe technical name dictionary)
 * 4. Safe camelCase / underscore humanization
 *
 * Technical field names are always preserved internally for calculations & API requests.
 * Unknown categorical codes (e.g., B0, B1) are NEVER fabricated — metadata text
 * is used if present, otherwise the original code is returned verbatim.
 */

const _MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const _KNOWN_TECH_LABELS = {
  soldtoparty: 'Customer',
  billedquantity: 'Sales Volume',
  costamount: 'Cost of Goods Sold',
  returnsamount: 'Returns Value',
  returnamount: 'Returns Value',
  salesorganization: 'Sales Region',
  materialgroup: 'Product Line',
  distributionchannel: 'Sales Channel',
  netamount: 'Net Sales Revenue',
  grossamount: 'Gross Sales Value',
  billingdocumentdate: 'Billing Date',
  calendaryearmonth: 'Month',
  yearmonth: 'Month',
  dayssalesoutstanding: 'Days Sales Outstanding',
  avgdaystopay: 'Avg Days to Pay',
  actualcollectedamount: 'Actual Collections',
  collectiontargetamount: 'Collection Target',
  openaramount: 'Open AR Amount',
  overduearamount: 'Overdue AR Amount',
};

function isRawTechnicalString(s) {
  const t = String(s || '').trim();
  if (!t) return true;
  if (/^[ZIC]_[A-Z0-9_]+$/i.test(t)) return true;
  if (/^[A-Z0-9_]{4,}$/.test(t) && t.includes('_')) return true;
  if (!/\s/.test(t) && /[a-z][A-Z]/.test(t)) return true; // NetAmountInEUR
  return false;
}

export function safeHumanizeTechnicalName(raw = '') {
  const s = String(raw || '').trim();
  if (!s) return '';
  let clean = s
    .replace(/^(ZI_|I_|C_|Z_|CDS_|ZV_)+/i, '')
    .replace(/_/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/\bIn\s+(EUR|USD|GBP|INR|JPY|CHF|CAD|AUD|Transaction\s+Currency|Company\s+Code\s+Currency)\b/gi, '')
    .replace(/\bPct\b/g, '%')
    .replace(/\s+/g, ' ')
    .trim();
  const compactKey = clean.toLowerCase().replace(/\s+/g, '');
  if (_KNOWN_TECH_LABELS[compactKey]) return _KNOWN_TECH_LABELS[compactKey];
  return clean;
}

/**
 * Label for customer-facing text (legends, tooltips, chips, insight): the display label without
 * currency, "Name"/"Description" endings and hierarchy levels.
 */
export function businessLabel(technicalName, fieldMeta = null) {
  const clean = resolveFieldDisplayLabel(technicalName, fieldMeta)
    .replace(/\s+(in\s+)?\(?(EUR|USD|GBP|INR|JPY|CHF|CAD|AUD)\)?$/i, '')
    .replace(/(\s+|(?<=\d))(Name|Description|Text|Desc)$/i, '')
    .replace(/\s*\bHierarchy L1$/i, ' Line')
    .replace(/\s*\bHierarchy\b\s*(Level\s*)?L?\s*\d*$/i, ' Category')
    .trim();
  return _KNOWN_TECH_LABELS[clean.toLowerCase().replace(/\s+/g, '')] || clean;
}

/**
 * Resolve a business-friendly display label for a CDS measure or dimension.
 */
export function resolveFieldDisplayLabel(technicalName, fieldMeta = null) {
  // 1. CDS field description (only if concise title-like phrase, <= 42 chars, non-technical)
  const desc = String(fieldMeta?.description || '').trim();
  if (desc && desc.length <= 42 && !isRawTechnicalString(desc) && !/\.$/.test(desc)) {
    return desc;
  }

  // 2. Business metadata label
  const lbl = String(fieldMeta?.label || '').trim();
  if (lbl && !isRawTechnicalString(lbl)) {
    return lbl;
  }

  // 3. Semantic mapping dictionary (exact technical name)
  const techKey = String(technicalName || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  if (_KNOWN_TECH_LABELS[techKey]) {
    return _KNOWN_TECH_LABELS[techKey];
  }

  // 4. Safe technical-name formatting
  return safeHumanizeTechnicalName(technicalName);
}

/**
 * Format compact SAP period values cleanly without altering non-time labels.
 * Supports:
 * - "202401" -> "Jan 2024"
 * - "2024-01" -> "Jan 2024"
 * - "2024-01-15" / "20240115" -> "15 Jan 2024"
 * - "01".."12" (only when dimension is month/period) -> "Jan".."Dec"
 */
export function formatSapPeriodLabel(raw, dimName = '') {
  if (raw === null || raw === undefined) return '';
  const s = String(raw).trim();
  if (!s) return '';

  // Compact SAP YearMonth YYYYMM (e.g., 202401 -> Jan 2024)
  const ymCompact = /^(\d{4})(0[1-9]|1[0-2])$/.exec(s);
  if (ymCompact) {
    const mIdx = Number(ymCompact[2]) - 1;
    if (_MONTH_SHORT[mIdx]) return `${_MONTH_SHORT[mIdx]} ${ymCompact[1]}`;
  }

  // Hyphenated YearMonth YYYY-MM (e.g., 2024-01 -> Jan 2024)
  const ymDash = /^(\d{4})-(0?[1-9]|1[0-2])$/.exec(s);
  if (ymDash) {
    const mIdx = Number(ymDash[2]) - 1;
    if (_MONTH_SHORT[mIdx]) return `${_MONTH_SHORT[mIdx]} ${ymDash[1]}`;
  }

  // Compact SAP Date YYYYMMDD (e.g., 20240115 -> 15 Jan 2024)
  const dCompact = /^(\d{4})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$/.exec(s);
  if (dCompact) {
    const mIdx = Number(dCompact[2]) - 1;
    if (_MONTH_SHORT[mIdx]) return `${dCompact[3]} ${_MONTH_SHORT[mIdx]} ${dCompact[1]}`;
  }

  // ISO Date YYYY-MM-DD
  const dIso = /^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])/.exec(s);
  if (dIso) {
    const mIdx = Number(dIso[2]) - 1;
    if (_MONTH_SHORT[mIdx]) return `${dIso[3]} ${_MONTH_SHORT[mIdx]} ${dIso[1]}`;
  }

  // Standalone month number 01..12 only for month/period dimensions
  const dLow = String(dimName || '').toLowerCase();
  if ((dLow.includes('month') || dLow.includes('period')) && /^(0?[1-9]|1[0-2])$/.test(s)) {
    const mIdx = Number(s) - 1;
    if (_MONTH_SHORT[mIdx]) return _MONTH_SHORT[mIdx];
  }

  return s;
}

/**
 * Evaluate explicit chart execution readiness before rendering.
 * Never displays a misleading "No records match the active filters" message
 * when the real cause is a missing field, unverified aggregation, or empty dataset.
 */
export function resolveChartExecutionStatus({
  totalModelRows = 0,
  filteredRows = 0,
  measure = null,
  dimension = null,
  measureExists = true,
  dimensionExists = true,
  primaryAggMode = 'SUM',
  primaryAggReason = '',
  hasNumericPoints = true,
  error = null,
}) {
  if (error) {
    return { status: 'execution_error', message: String(error) };
  }
  if (!measure || !measureExists) {
    return {
      status: 'missing_measure',
      message: measure ? `Measure '${measure}' is unavailable in the selected CDS model.` : 'No measure bound to this chart.',
    };
  }
  if (dimension && !dimensionExists) {
    return {
      status: 'missing_dimension',
      message: `Dimension '${dimension}' is unavailable in the selected CDS model.`,
    };
  }
  if (primaryAggMode === 'UNVERIFIED') {
    return {
      status: 'unsupported_aggregation',
      message: primaryAggReason || `Aggregation semantics for '${measure}' are unverified.`,
    };
  }
  if (totalModelRows === 0) {
    return {
      status: 'insufficient_data',
      message: 'No data records are available for this CDS model.',
    };
  }
  if (filteredRows === 0) {
    return {
      status: 'filter_no_match',
      message: 'No records match the active filters. Reset or broaden filters to view data.',
    };
  }
  if (!hasNumericPoints) {
    return {
      status: 'insufficient_data',
      message: `No valid numeric values observed for '${measure}' in the current selection.`,
    };
  }
  return { status: 'ready', message: '' };
}
