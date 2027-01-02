import EChart from './EChart';
import { Info } from 'lucide-react';
import { resolveSacChartType } from '../../utils/sacVisualizationRegistry';

const ChartCard = ({
  title,
  subtitle = '',
  sacType = 'bar_column',
  option = null,
  height = 230,
  minHeight, // a plot with many rows keeps them readable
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
  look = {}, // chosen in Edit Mode: backgroundColor, borderRadius, titleColor, titleFontSize, legendPosition
}) => {
  const sacInfo = resolveSacChartType(sacType);
  const canInteract = Boolean(onChartClick);
  const onEvents = canInteract ? { click: onChartClick } : undefined;
  const isDraggable = Boolean(isEditMode && draggable);
  const effectiveHeight = (empty || unavailable) ? Math.min(height, 130) : height;

  const legendAt = look.legendPosition || 'top';
  const legendList = legend?.length > 0 && legendAt !== 'none' && (
    <ul className={`sac-card-legend is-${legendAt}`} aria-label="Legend">
      {legend.map((l) => (
        <li key={l.name}>{l.color && <span className={`sac-legend-key ${l.line ? 'is-line' : ''}`} style={{ background: l.color }} />}{l.name}</li>
      ))}
    </ul>
  );
  const titleStyle = {
    ...(look.titleColor ? { color: look.titleColor } : {}),
    ...(look.titleFontSize ? { fontSize: `calc(${look.titleFontSize}px * var(--text-scale, 1))`, lineHeight: 1.3 } : {}),
  };

  return (
    <article
      style={{ ...(look.backgroundColor ? { background: look.backgroundColor } : {}), ...(look.borderColor ? { borderColor: look.borderColor } : {}), ...(look.borderRadius !== undefined ? { borderRadius: look.borderRadius } : {}) }}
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
          <h3 className="sac-card-title" title={title} style={titleStyle}>{title}</h3>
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
          {legendAt === 'top' && legendList}
          {!legend?.length && unitNote && <span className="sac-card-unit-note">{unitNote}</span>}
        </div>
      </div>

      {isEditMode && editToolbar}

      <div className={`sac-card-body ${fill ? 'is-fill' : ''} ${legendAt === 'right' && legendList ? 'has-side-legend' : ''}`} style={fill ? (minHeight ? { minHeight } : undefined) : { height: `${effectiveHeight}px` }}>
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
          <EChart option={{ animation: true, animationDuration: 260, ...option }} onEvents={onEvents} />
        ) : (
          <div className="sac-empty-box">{emptyMessage}</div>
        )}
        </div>
        {legendAt === 'right' && legendList}
      </div>
      {legendAt === 'bottom' && legendList}

      {footerNote && <div className="sac-card-footnote">{footerNote}</div>}
    </article>
  );
};

export default ChartCard;
