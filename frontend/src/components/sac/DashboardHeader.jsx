import { useState } from 'react';
import { ArrowLeft, Download, FolderOpen, Save, LayoutTemplate, Settings2, ChevronDown } from 'lucide-react';

const DashboardHeader = ({
  pageTitle = '',
  subtitle = '',
  currency = '',
  modelId = '',
  isEditMode = false,
  onToggleEditMode = null,
  onBackToWorkflow,
  onSave = null,
  onOpenSaved = null,
  onToggleBlueprint,
  showBlueprint = false,
  onExportJson,
  onExportPdf = null,
  onExportPpt = null,
  isExporting = false,
  onOpenSettings = null,
}) => {
  const [exportOpen, setExportOpen] = useState(false);
  return (
    <header className="sac-header" role="banner">
      <div className="sac-header-left">
        <span className="sac-brand-group">
          <img src="/Yash.png" alt="YASH Technologies" className="sac-yash-logo" />
        </span>
        <div className="sac-header-titles" title={modelId ? `Source: ${modelId}` : undefined}>
          <h1 className="sac-header-title">{pageTitle}</h1>
          {subtitle && <p className="sac-header-subtitle">{subtitle}</p>}
        </div>
      </div>

      <div className="sac-header-right">
        <span className="sac-header-source">{currency && `All values in ${currency}`}</span>
        <div className="sac-header-actions">
          {onToggleEditMode && (
            <div className={`sac-mode-switch-wrap ${isEditMode ? 'is-edit' : ''}`}>
              <button
                type="button"
                role="switch"
                aria-checked={isEditMode}
                aria-label={isEditMode ? 'Switch to View Mode' : 'Switch to Edit Mode'}
                className={`sac-mode-switch ${isEditMode ? 'is-on' : ''}`}
                onClick={onToggleEditMode}
                title={isEditMode ? 'Edit Mode: Dashboard is editable. Click to lock.' : 'View Mode: Dashboard is read-only. Click to edit.'}
              >
                <span className="sac-mode-switch-thumb" />
              </button>
              <span
                className="sac-mode-switch-label"
                onClick={onToggleEditMode}
              >
                {isEditMode ? 'Edit Mode' : 'View Mode'}
              </span>
            </div>
          )}
          {onBackToWorkflow && (
            <button
              type="button"
              className="sac-header-btn"
              onClick={onBackToWorkflow}
              title="Return to AI Metadata & KPI Discovery Workflow"
            >
              <ArrowLeft size={12} /> <span>AI Steps</span>
            </button>
          )}
          {onSave && (
            <button type="button" className="sac-header-btn" onClick={onSave} title="Save this dashboard to open it again later">
              <Save size={12} /> <span>Save</span>
            </button>
          )}
          {onOpenSaved && (
            <button type="button" className="sac-header-btn" onClick={onOpenSaved} title="Open a saved dashboard">
              <FolderOpen size={12} /> <span>Open</span>
            </button>
          )}
          {onToggleBlueprint && (
            <button
              type="button"
              className={`sac-header-btn ${showBlueprint ? 'active' : ''}`}
              aria-pressed={showBlueprint}
              onClick={onToggleBlueprint}
              title="Toggle AI Specification Blueprint Drawer"
            >
              <LayoutTemplate size={12} /> <span>Blueprint</span>
            </button>
          )}
          {(onExportJson || onExportPdf || onExportPpt) && (
            <div style={{ position: 'relative' }}>
              <button
                type="button"
                className="sac-header-btn"
                disabled={isExporting}
                onClick={() => setExportOpen((v) => !v)}
                title="Download Dashboard (JSON, PDF, PPT)"
              >
                <Download size={12} /> <span>{isExporting ? 'Exporting...' : 'Download'}</span> <ChevronDown size={11} />
              </button>
              {exportOpen && (
                <div
                  onMouseLeave={() => setExportOpen(false)}
                  style={{
                    position: 'absolute',
                    top: 'calc(100% + 4px)',
                    right: 0,
                    minWidth: '148px',
                    background: '#FFFFFF',
                    border: '1px solid #CBD5E1',
                    borderRadius: '6px',
                    boxShadow: '0 10px 24px rgba(15, 23, 42, 0.18)',
                    zIndex: 1400,
                    padding: '4px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '2px',
                  }}
                >
                  {onExportJson && (
                    <button
                      type="button"
                      onClick={() => { setExportOpen(false); onExportJson(); }}
                      style={{ textAlign: 'left', padding: '6px 10px', fontSize: '0.76rem', fontWeight: 600, color: '#163A5F', background: 'transparent', border: 'none', borderRadius: '4px', cursor: 'pointer' }}
                    >
                      Download JSON
                    </button>
                  )}
                  {onExportPdf && (
                    <button
                      type="button"
                      onClick={() => { setExportOpen(false); onExportPdf(); }}
                      style={{ textAlign: 'left', padding: '6px 10px', fontSize: '0.76rem', fontWeight: 600, color: '#163A5F', background: 'transparent', border: 'none', borderRadius: '4px', cursor: 'pointer' }}
                    >
                      Download PDF
                    </button>
                  )}
                  {onExportPpt && (
                    <button
                      type="button"
                      onClick={() => { setExportOpen(false); onExportPpt(); }}
                      style={{ textAlign: 'left', padding: '6px 10px', fontSize: '0.76rem', fontWeight: 600, color: '#163A5F', background: 'transparent', border: 'none', borderRadius: '4px', cursor: 'pointer' }}
                    >
                      Download PPT
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
          {onOpenSettings && (
            <button
              type="button"
              className="sac-header-btn"
              onClick={onOpenSettings}
              title="Dashboard Settings"
            >
              <Settings2 size={12} />
            </button>
          )}
        </div>
      </div>
    </header>
  );
};

export default DashboardHeader;
