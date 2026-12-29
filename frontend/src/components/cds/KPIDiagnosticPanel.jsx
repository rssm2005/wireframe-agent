import { useState } from 'react';
import { ChevronDown, ChevronRight, ShieldCheck, AlertTriangle, XCircle } from 'lucide-react';

const STATUS_BADGE = {
  verified: { bg: '#EBF7F2', color: '#16865B', border: '#BBE4D2', label: 'Verified' },
  valid: { bg: '#EBF7F2', color: '#16865B', border: '#BBE4D2', label: 'Verified' },
  verified_ratio: { bg: '#EBF7F2', color: '#16865B', border: '#BBE4D2', label: 'Verified Ratio' },
  verified_weighted_avg: { bg: '#EBF7F2', color: '#16865B', border: '#BBE4D2', label: 'Weighted Avg' },
  verified_avg: { bg: '#EBF7F2', color: '#16865B', border: '#BBE4D2', label: 'Verified Avg' },
  warning: { bg: '#FEF9EC', color: '#9A6700', border: '#F3D999', label: 'Warning' },
  unverified: { bg: '#FEF9EC', color: '#9A6700', border: '#F3D999', label: 'Unverified' },
  invalid: { bg: '#FDECEC', color: '#D14352', border: '#F5C2C7', label: 'Invalid' },
  zero_denominator: { bg: '#FEF9EC', color: '#9A6700', border: '#F3D999', label: 'Zero Denom' },
  missing_data: { bg: '#F1F5F9', color: '#64748B', border: '#CBD5E1', label: 'Missing Data' },
};

/**
 * Compact collapsible KPI Formula Resolution & Validation Diagnostic Panel.
 * Displays exact formula, dependencies, calculation method, validation status,
 * and rejection reason for every recommended KPI.
 */
const KPIDiagnosticPanel = ({ items = [] }) => {
  const [open, setOpen] = useState(false);
  if (!Array.isArray(items) || items.length === 0) return null;

  const issueCount = items.filter(
    (it) => ['unverified', 'invalid', 'zero_denominator', 'missing_data'].includes(it.status),
  ).length;

  return (
    <section
      data-testid="kpi-diagnostic-panel"
      style={{
        background: '#FFFFFF',
        border: '1px solid #DCE6F1',
        borderRadius: '6px',
        overflow: 'hidden',
        fontSize: '0.72rem',
      }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '6px 10px',
          background: '#F8FBFF',
          border: 'none',
          cursor: 'pointer',
          color: '#12345A',
          fontWeight: 600,
          fontSize: '0.72rem',
        }}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          {issueCount > 0
            ? <AlertTriangle size={13} color="#9A6700" />
            : <ShieldCheck size={13} color="#16865B" />}
          <span>KPI Formula Diagnostics ({items.length} KPIs{issueCount > 0 ? ` · ${issueCount} need review` : ' · all verified'})</span>
        </span>
        <span style={{ color: '#64748B', fontWeight: 500 }}>
          {open ? 'Hide' : 'Inspect'}
        </span>
      </button>

      {open && (
        <div style={{ overflowX: 'auto', borderTop: '1px solid #E2ECF5' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.69rem' }}>
            <thead>
              <tr style={{ background: '#F4F8FD', color: '#475569', textAlign: 'left' }}>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid #E2ECF5' }}>Recommended KPI</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid #E2ECF5' }}>Formula</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid #E2ECF5' }}>Dependencies</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid #E2ECF5' }}>Method</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid #E2ECF5' }}>Status</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid #E2ECF5' }}>Reason / Notes</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it, idx) => {
                const badge = STATUS_BADGE[it.status] || STATUS_BADGE.unverified;
                return (
                  <tr key={`${it.kpiName}-${idx}`} style={{ borderBottom: '1px solid #F1F5F9', verticalAlign: 'top' }}>
                    <td style={{ padding: '6px 8px', fontWeight: 600, color: '#172B45', whiteSpace: 'nowrap' }}>
                      {it.kpiName}
                    </td>
                    <td style={{ padding: '6px 8px', fontFamily: 'monospace', color: '#12345A' }}>
                      {it.formula || '—'}
                    </td>
                    <td style={{ padding: '6px 8px', color: '#334155' }}>
                      {it.dependencies?.length ? it.dependencies.join(', ') : '—'}
                    </td>
                    <td style={{ padding: '6px 8px', color: '#475569', whiteSpace: 'nowrap' }}>
                      {it.method || 'unresolved'}
                    </td>
                    <td style={{ padding: '6px 8px', whiteSpace: 'nowrap' }}>
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '3px',
                          padding: '1px 6px',
                          borderRadius: '999px',
                          background: badge.bg,
                          color: badge.color,
                          border: `1px solid ${badge.border}`,
                          fontWeight: 600,
                          fontSize: '0.65rem',
                        }}
                      >
                        {it.status === 'invalid' && <XCircle size={10} />}
                        {badge.label}
                      </span>
                    </td>
                    <td style={{ padding: '6px 8px', color: '#475569', minWidth: '180px' }}>
                      {it.reason || '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};

export default KPIDiagnosticPanel;
