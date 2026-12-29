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
  unavailable = false,
  unavailableMessage = '',
  empty = false,
  emptyMessage = 'No records match the active filters.',
  footerNote = '',
  headerExtra = null,
  unitNote = '',
  badge = null,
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
        <div style={{ minWidth: 0, flex: 1 }}>
          <h3 className="sac-card-title" title={title}>{title}</h3>
          {subtitle && <p className="sac-card-subtitle" title={subtitle}>{subtitle}</p>}
        </div>
        <div className="sac-card-header-right">
          {unitNote && <span className="sac-card-unit-note">{unitNote}</span>}
          {headerExtra}
          {badge && <span className="sac-badge" aria-hidden="true">{badge}</span>}
        </div>
      </div>

      {isEditMode && editToolbar}

      <div ref={bodyRef} className="sac-card-body" style={{ height: `${effectiveHeight}px` }}>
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

      {footerNote && <div className="sac-card-footnote">{footerNote}</div>}
    </article>
  );
};

export default ChartCard;
