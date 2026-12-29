import { ShieldCheck } from 'lucide-react';

const DashboardFooter = ({
  pageNum = 1,
  totalPages = 10,
  rowCount = 0,
  llmRowsSent = 0,
  generationSource = 'metadata_fallback',
  sourceText = '',
  notes = [],
}) => {
  return (
    <>
      {notes.length > 0 && (
        <ol className="sac-notes" aria-label="How to use this dashboard">
          {notes.map((note, i) => (
            <li key={note}><span className="sac-badge is-small" aria-hidden="true">{i + 1}</span>{note}</li>
          ))}
        </ol>
      )}
      <footer className="sac-footer">
        <div className="sac-footer-left">
          <span className="sac-sim-dot" />
          <span>Illustrative sample data ({rowCount} records shown)</span>
          <span className="sac-footer-sep">•</span>
          <span className="sac-footer-iso">
            <ShieldCheck size={12} /> {llmRowsSent > 0
              ? `${llmRowsSent} synthetic records and 0 actual SAP records sent to the LLM`
              : '0 records sent to the LLM'}
          </span>
          <span className="sac-footer-sep">•</span>
          <span>{sourceText || `KPI Engine: ${generationSource === 'gemini' ? 'Gemini Metadata Analysis' : 'Metadata-Driven Fallback'}`}</span>
        </div>
        <div className="sac-footer-right">
          YASH Technologies | {pageNum} / {totalPages}
        </div>
      </footer>
    </>
  );
};

export default DashboardFooter;
