import { useState, useRef, useEffect } from 'react';
import axios from 'axios';
import { ChevronDown, Filter, Pencil, RotateCcw, Search, X } from 'lucide-react';

const isFilterActive = (val) => {
  if (val === null || val === undefined || val === '' || val === 'ALL') return false;
  if (Array.isArray(val)) return val.length > 0;
  if (typeof val === 'object') return Boolean(val.start || val.end);
  return true;
};

// 2025-06-30 -> 30.06.25, short enough for the filter box.
const shortDate = (iso) => (iso ? String(iso).replace(/^\d{2}(\d{2})-(\d{2})-(\d{2})$/, '$3.$2.$1') : '…');

const formatSummaryValue = (val, defaultText, optionText = String) => {
  if (Array.isArray(val)) {
    if (val.length === 0) return defaultText;
    return val.length <= 2 ? val.map(optionText).join(', ') : `${val.length} selected`;
  }
  if (typeof val === 'object' && val !== null) {
    if (!val.start && !val.end) return defaultText;
    return `${shortDate(val.start)} – ${shortDate(val.end)}`;
  }
  if (!val || val === 'ALL') return defaultText;
  if (val === 'X' || val === true) return 'Active Only';
  return optionText(val);
};

// "Calendar Year" reads as "Year" in the narrow chip.
const shortLabel = (flt) => String(flt.displayLabel || flt.label).replace(/^Calendar (?=Year$|Month$)/, '');

const AcceptedFilterBar = ({
  filterDefs = [],
  activeFilters = {},
  onChangeFilter,
  onClearFilters,
  isEditMode = false,
  onEditFilter = null,
  apiBase = '',
  defaultText = () => 'All',
  optionText = (_flt, value) => String(value),
}) => {
  const [openFilterId, setOpenFilterId] = useState(null);
  const [searchTerms, setSearchTerms] = useState({});
  const [remoteOptions, setRemoteOptions] = useState({});
  const [loadingRemoteId, setLoadingRemoteId] = useState(null);
  const openItemRef = useRef(null);

  useEffect(() => {
    if (!openFilterId) return;
    const handleMouseDown = (e) => {
      if (openItemRef.current && !openItemRef.current.contains(e.target)) {
        setOpenFilterId(null);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        setOpenFilterId(null);
      }
    };
    document.addEventListener('mousedown', handleMouseDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleMouseDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [openFilterId]);

  const visibleDefs = isEditMode ? filterDefs : filterDefs.filter((f) => f.enabled !== false);
  const activeEntries = visibleDefs
    .filter((f) => isFilterActive(activeFilters[f.id]))
    .map((f) => ({ id: f.id, flt: f, label: shortLabel(f), val: activeFilters[f.id] }));

  const handleRemoteSearch = async (flt, query) => {
    setSearchTerms((p) => ({ ...p, [flt.id]: query }));
    if (flt.controlType !== 'searchable_lazy_select' || !flt.source_model_id || !flt.field) return;
    setLoadingRemoteId(flt.id);
    try {
      const res = await axios.post(`${apiBase}/api/v1/cds/value-help`, {
        model_id: flt.source_model_id,
        field_name: flt.field,
        search: query,
        limit: 25,
        offset: 0,
      });
      if (res.data?.sap_value_help && Array.isArray(res.data.values)) {
        setRemoteOptions((p) => ({ ...p, [flt.id]: res.data.values }));
      }
    } catch {
      // Retain loaded options if SAP value help is unavailable
    } finally {
      setLoadingRemoteId(null);
    }
  };

  const toggleMultiVal = (fltId, optVal) => {
    const cur = Array.isArray(activeFilters[fltId])
      ? activeFilters[fltId]
      : (activeFilters[fltId] && activeFilters[fltId] !== 'ALL' ? [String(activeFilters[fltId])] : []);
    const next = cur.includes(optVal) ? cur.filter((x) => x !== optVal) : [...cur, optVal];
    onChangeFilter(fltId, next);
  };

  if (visibleDefs.length === 0) return null;

  return (
    <section className="sac-filter-container" aria-label="Dashboard Input Filters">
      <div className="sac-filter-main-row">
        <div className="sac-compact-filter-row">
          {visibleDefs.map((flt) => {
            const val = activeFilters[flt.id];
            const isOpen = openFilterId === flt.id;
            const isDateRange = flt.controlType === 'date_range' || flt.selectionMode === 'range';
            const isBool = flt.controlType === 'boolean_toggle';
            const isMulti = !isDateRange && !isBool && (
              flt.selectionMode === 'multi'
              || flt.controlType.includes('multi')
              || flt.controlType === 'searchable_lazy_select'
              || flt.controlType === 'geo_selector'
              || flt.controlType === 'year_selector'
              || flt.controlType === 'month_selector'
            );
            const isSearchable = flt.controlType.includes('searchable') || flt.controlType === 'geo_selector';
            const isDisabled = flt.enabled === false;
            const opts = Array.from(new Set([...(flt.options || []), ...(remoteOptions[flt.id] || [])])).sort();
            const q = (searchTerms[flt.id] || '').toLowerCase();
            const filteredOpts = q ? opts.filter((o) => String(o).toLowerCase().includes(q)) : opts;
            const active = isFilterActive(val);

            return (
              <div
                key={flt.id}
                ref={isOpen ? openItemRef : null}
                className="sac-compact-filter-item"
              >
                <div className={`sac-compact-filter-pill ${active ? 'is-active' : ''} ${isDisabled ? 'is-disabled' : ''} ${['year', 'month'].includes(flt.grain) ? 'is-period' : ''}`}>
                  <button
                    type="button"
                    disabled={isDisabled}
                    className="sac-compact-filter-btn"
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={() => setOpenFilterId((cur) => (cur === flt.id ? null : flt.id))}
                    aria-expanded={isOpen}
                  >
                    <span className="sac-compact-filter-name">{shortLabel(flt)}:</span>
                    <span className="sac-compact-filter-val">{formatSummaryValue(val, defaultText(flt), (v) => optionText(flt, v))}</span>
                    <ChevronDown size={12} className="sac-compact-filter-caret" />
                  </button>
                  {isEditMode && onEditFilter && (
                    <button
                      type="button"
                      className="sac-compact-filter-edit"
                      onClick={(e) => {
                        e.stopPropagation();
                        setOpenFilterId(null);
                        onEditFilter(flt);
                      }}
                      title={`Edit filter ${flt.displayLabel || flt.label}`}
                      aria-label={`Edit filter ${flt.displayLabel || flt.label}`}
                    >
                      <Pencil size={10} />
                    </button>
                  )}
                </div>

                {isOpen && !isDisabled && (
                  <div className="sac-compact-filter-popover" onMouseDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}>
                    {isDateRange ? (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                        <label style={{ fontSize: '0.7rem', fontWeight: 600, color: '#475569' }}>
                          From
                          <input
                            type="date"
                            value={(val && val.start) || ''}
                            onChange={(e) => onChangeFilter(flt.id, { ...(val || {}), start: e.target.value })}
                            style={{ width: '100%', marginTop: '2px', fontSize: '0.72rem', border: '1px solid #CBD5E1', borderRadius: '3px', padding: '3px 5px' }}
                          />
                        </label>
                        <label style={{ fontSize: '0.7rem', fontWeight: 600, color: '#475569' }}>
                          To
                          <input
                            type="date"
                            value={(val && val.end) || ''}
                            onChange={(e) => onChangeFilter(flt.id, { ...(val || {}), end: e.target.value })}
                            style={{ width: '100%', marginTop: '2px', fontSize: '0.72rem', border: '1px solid #CBD5E1', borderRadius: '3px', padding: '3px 5px' }}
                          />
                        </label>
                      </div>
                    ) : isBool ? (
                      <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.74rem', color: '#172B45', cursor: 'pointer', padding: '4px 2px' }}>
                        <input
                          type="checkbox"
                          checked={val === 'true' || val === true || val === 'X'}
                          onChange={(e) => onChangeFilter(flt.id, e.target.checked ? 'X' : '')}
                        />
                        <span>Active Only</span>
                      </label>
                    ) : (
                      <>
                        {isSearchable && (
                          <div style={{ display: 'flex', alignItems: 'center', gap: '4px', border: '1px solid #CBD5E1', borderRadius: '4px', padding: '3px 6px', marginBottom: '6px' }}>
                            <Search size={11} color="#64748B" />
                            <input
                              type="text"
                              value={searchTerms[flt.id] || ''}
                              onChange={(e) => handleRemoteSearch(flt, e.target.value)}
                              placeholder={loadingRemoteId === flt.id ? 'Searching SAP...' : 'Search...'}
                              style={{ border: 'none', outline: 'none', fontSize: '0.72rem', width: '100%' }}
                            />
                          </div>
                        )}
                        <div style={{ maxHeight: '170px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '2px' }}>
                          {filteredOpts.length === 0 ? (
                            <span style={{ fontSize: '0.7rem', color: '#64748B', padding: '4px' }}>No matching values</span>
                          ) : filteredOpts.slice(0, 60).map((opt) => {
                            const checked = isMulti
                              ? (Array.isArray(val) && val.includes(opt))
                              : val === opt;
                            return (
                              <label
                                key={opt}
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '6px',
                                  fontSize: '0.72rem',
                                  padding: '3px 5px',
                                  borderRadius: '3px',
                                  cursor: 'pointer',
                                  background: checked ? '#EFF6FF' : 'transparent',
                                }}
                              >
                                <input
                                  type={isMulti ? 'checkbox' : 'radio'}
                                  name={`flt_${flt.id}`}
                                  checked={checked}
                                  onChange={() => {
                                    if (isMulti) {
                                      toggleMultiVal(flt.id, opt);
                                    } else {
                                      onChangeFilter(flt.id, opt);
                                      setOpenFilterId(null);
                                    }
                                  }}
                                />
                                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{optionText(flt, opt)}</span>
                              </label>
                            );
                          })}
                        </div>
                      </>
                    )}
                    <div style={{ display: 'flex', justifyContent: 'space-between', borderTop: '1px solid #E2ECF5', paddingTop: '5px', marginTop: '6px' }}>
                      <button
                        type="button"
                        onClick={() => onChangeFilter(flt.id, isMulti ? [] : (isDateRange ? {} : 'ALL'))}
                        style={{ fontSize: '0.68rem', color: '#64748B', background: 'none', border: 'none', cursor: 'pointer' }}
                      >
                        Clear
                      </button>
                      <button
                        type="button"
                        onClick={() => setOpenFilterId(null)}
                        style={{ fontSize: '0.68rem', color: '#1769C2', fontWeight: 700, background: 'none', border: 'none', cursor: 'pointer' }}
                      >
                        Done
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {activeEntries.length > 0 && (
          <div className="sac-filter-actions">
            <button
              type="button"
              className="sac-filter-clear"
              onClick={onClearFilters}
              title={`Clear all ${activeEntries.length} active filter(s)`}
            >
              <RotateCcw size={10} /> Clear ({activeEntries.length})
            </button>
          </div>
        )}
      </div>

      {activeEntries.length > 0 && (
        <div className="sac-active-filters-strip" role="status" aria-live="polite">
          <span className="sac-active-filters-label">
            <Filter size={10} aria-hidden="true" /> Active Filters ({activeEntries.length}):
          </span>
          <div className="sac-active-chips">
            {activeEntries.map((entry) => (
              <span key={entry.id} className="sac-active-chip-wrap">
                <span className="sac-active-chip">
                  <span className="sac-chip-key">{entry.label}:</span>{' '}
                  <strong>{formatSummaryValue(entry.val, 'All', (v) => optionText(entry.flt, v))}</strong>
                  <button
                    type="button"
                    className="sac-chip-remove"
                    onClick={() => onChangeFilter(entry.id, Array.isArray(entry.val) ? [] : 'ALL')}
                    aria-label={`Remove ${entry.label} filter`}
                  >
                    <X size={10} />
                  </button>
                </span>
              </span>
            ))}
          </div>
        </div>
      )}
    </section>
  );
};

export default AcceptedFilterBar;
