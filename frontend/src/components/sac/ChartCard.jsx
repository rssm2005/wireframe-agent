import { useRef, useEffect } from 'react';
import ReactECharts from 'echarts-for-react';
import { Info } from 'lucide-react';
import { resolveSacChartType } from '../../utils/sacVisualizationRegistry';

const ChartCard = ({
  title,
  subtitle = '',
  sacType = 'bar_column',
  option = null,
  height = 230,
  fill = false,
  legend = null,
  unavailable = false,
  unavailableMessage = '',
  empty = false,
  emptyMessage = 'No records match the active filters.',
  footerNote = '',
  headerExtra = null,
  unitNote = '',
  isEditMode = false,
  editToolbar = null,
  draggable = false,
  isDragOver = false,
  onDragStart = null,
  onDragOver = null,
  onDrop = null,
  onDragEnd = null,
  interactive = false,
  selected = false,
  onChartClick = null,
  children = null,
}) => {
  const sacInfo = resolveSacChartType(sacType);
  const canInteract = Boolean(onChartClick);
  const onEvents = canInteract ? { click: onChartClick } : undefined;
  const isDraggable = Boolean(isEditMode && draggable);
  const bodyRef = useRef(null);
  const chartRef = useRef(null);
  const effectiveHeight = (empty || unavailable) ? Math.min(height, 130) : height;

  useEffect(() => {
    const el = bodyRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => {
      try {
        chartRef.current?.getEchartsInstance()?.resize();
      } catch {
        // Ignore resize before chart mount
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return (
    <article
      className={`sac-card ${interactive ? 'is-interactive' : ''} ${selected ? 'is-selected' : ''} ${isEditMode && isDragOver ? 'is-drag-over' : ''}`}
      data-sac-widget={sacInfo.type}
      draggable={isDraggable}
      onDragStart={isDraggable ? onDragStart : undefined}
      onDragOver={isEditMode ? onDragOver : undefined}
      onDrop={isEditMode ? onDrop : undefined}
      onDragEnd={isEditMode ? onDragEnd : undefined}
    >
      <div className="sac-card-header">
        <div className="sac-card-titles">
          <h3 className="sac-card-title" title={title}>{title}</h3>
          {subtitle && <p className="sac-card-subtitle" title={subtitle}>{subtitle}</p>}
        </div>
        {(headerExtra || (legend?.length > 0 && unitNote)) && (
          <div className="sac-card-header-right">
            {legend?.length > 0 && unitNote && <span className="sac-card-unit-note">{unitNote}</span>}
            {headerExtra}
          </div>
        )}
        {/* Centred above the plot on every card, so all plots start at the same height. */}
        <div className="sac-card-meta">
          {legend?.length > 0 && (
            <ul className="sac-card-legend" aria-label="Legend">
              {legend.map((l) => (
                <li key={l.name}><span className={`sac-legend-key ${l.line ? 'is-line' : ''}`} style={{ background: l.color }} />{l.name}</li>
              ))}
            </ul>
          )}
          {!legend?.length && unitNote && <span className="sac-card-unit-note">{unitNote}</span>}
        </div>
      </div>

      {isEditMode && editToolbar}

      <div ref={bodyRef} className={`sac-card-body ${fill ? 'is-fill' : ''}`} style={fill ? undefined : { height: `${effectiveHeight}px` }}>
        <div className="sac-card-plot">
        {unavailable ? (
          <div className="sac-unavailable-box">
            <Info size={16} color="#0070C0" style={{ flexShrink: 0 }} aria-hidden="true" />
            <div>
              <div className="sac-unavailable-title">Metadata Not Available in Model</div>
              <div className="sac-unavailable-desc">{unavailableMessage}</div>
            </div>
          </div>
        ) : empty ? (
          <div className="sac-empty-box">{emptyMessage}</div>
        ) : children ? (
          children
        ) : option ? (
          <ReactECharts
            ref={chartRef}
            option={{ animation: true, animationDuration: 260, ...option }}
            notMerge={true}
            style={{ height: '100%', width: '100%' }}
            opts={{ renderer: 'svg' }}
            onEvents={onEvents}
          />
        ) : (
          <div className="sac-empty-box">{emptyMessage}</div>
        )}
        </div>
      </div>

      {footerNote && <div className="sac-card-footnote">{footerNote}</div>}
    </article>
  );
};

export default ChartCard;
