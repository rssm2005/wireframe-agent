import { ShieldCheck } from 'lucide-react';

const formatProviderLabel = (provider, model) => {
  const p = String(provider || '').trim().toLowerCase();
  const m = String(model || '').trim();
  let label = 'Metadata Fallback';
  if (p.includes('gemini')) label = 'Gemini';
  else if (p.includes('groq')) label = 'Groq';
  else if (p.includes('openrouter')) label = 'OpenRouter';
  else if (p && p !== 'metadata_fallback' && p !== 'deterministic_fallback') label = provider;
  return m && label !== 'Metadata Fallback' ? `${label} (${m})` : label;
};

const DashboardFooter = ({
  pageNum = 1,
  totalPages = 10,
  rowCount = 0,
  lineageMode = 'exploratory',
  llmRowsSent = 0,
  generationSource = 'metadata_fallback',
  sourceText = '',
  perTaskAttribution = null,
  modelId = '',
  notes = [],
}) => {
  const taskEntries = perTaskAttribution && typeof perTaskAttribution === 'object'
    ? Object.entries(perTaskAttribution)
        .filter(([, meta]) => meta && typeof meta === 'object')
        .map(([taskName, meta]) => {
          const shortName = taskName.includes('kpi')
            ? 'KPI'
            : taskName.includes('chart')
              ? 'Charts'
              : taskName.includes('filter')
                ? 'Filters'
                : taskName;
          return `${shortName}: ${formatProviderLabel(meta.provider, meta.model)}`;
        })
    : [];
  const engineSummary = sourceText
    || (taskEntries.length > 0
      ? taskEntries.join(' · ')
      : `KPI Engine: ${formatProviderLabel(generationSource, '')}`);
  const dataLabel = lineageMode === 'actual'
    ? `Actual SAP records (${rowCount} shown)`
    : `Illustrative synthetic data (${rowCount} shown)`;

  return (
    <>
      {notes.length > 0 && (
        <ul className="sac-notes" aria-label="How to use this dashboard">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <footer className="sac-footer">
        <div className="sac-footer-left">
          <span className="sac-sim-dot" />
          <span>{dataLabel}</span>
          {modelId && (
            <>
              <span className="sac-footer-sep">•</span>
              <span>Model: {modelId}</span>
            </>
          )}
          <span className="sac-footer-sep">•</span>
          <span className="sac-footer-iso">
            <ShieldCheck size={12} /> {llmRowsSent > 0
              ? `${llmRowsSent} synthetic records and 0 actual SAP records sent to the LLM`
              : '0 actual & 0 synthetic records sent to LLM'}
          </span>
          <span className="sac-footer-sep">•</span>
          <span>{engineSummary}</span>
        </div>
        <div className="sac-footer-right">
          YASH Technologies | {pageNum} / {totalPages}
        </div>
      </footer>
    </>
  );
};

export default DashboardFooter;
