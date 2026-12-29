import { computeSparklineGeometry } from '../../utils/sparklineGeometry.js';

/**
 * Reusable miniature KPI trend indicator.
 *
 * Design specification:
 * - Straight-segment angular zigzag `<polyline>` only (NO curves, bezier paths,
 *   smoothing, spline interpolation, endpoint dots, circles, or filled triangles).
 * - Dimensions: 74×32 with consistent SVG `viewBox="0 0 74 32"`.
 * - Stroke: 1.9px, rounded line caps and joins.
 * - Integral open chevron arrowhead (6.0px) attached directly to the right endpoint
 *   and aligned strictly with the universal CY vs PY comparison direction (zero clipping).
 * - Colour strictly mirrors universal numerical comparison (#16865B increase, #D14352 decrease,
 *   #64748B unchanged).
 * - Returns `null` when fewer than 2 valid chronological observations exist.
 */
const KPITrendIndicator = ({
  historicalValues = [],
  performanceStatus = 'neutral', // 'favourable' | 'unfavourable' | 'neutral' | 'unavailable'
  trendDirection = null,         // authoritative CY vs PY direction: 'increasing' | 'decreasing' | 'flat' | 'unavailable'
  color = null,
}) => {
  const geom = computeSparklineGeometry(historicalValues, performanceStatus, trendDirection, color);
  if (!geom) return null;

  const {
    width,
    height,
    strokeWidth,
    cleanCount,
    resolvedDirection,
    resolvedStatus,
    strokeColor,
    linePoints,
    arrowDir,
    chevronPoints,
  } = geom;

  const statusLabel = resolvedStatus === 'favourable'
    ? 'Favourable'
    : resolvedStatus === 'unfavourable'
      ? 'Unfavourable'
      : 'Neutral';

  const ariaLabel = `${statusLabel}, ${resolvedDirection} trend across ${cleanCount} periods`;

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      className="sac-kpi-trend-svg"
      style={{ flexShrink: 0, overflow: 'visible', display: 'block' }}
      role="img"
      aria-label={ariaLabel}
      data-trend-direction={resolvedDirection}
      data-arrow-direction={arrowDir}
      data-performance-status={resolvedStatus}
    >
      <title>{ariaLabel}</title>
      <polyline
        points={linePoints}
        fill="none"
        stroke={strokeColor}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      {chevronPoints && (
        <polyline
          points={chevronPoints}
          fill="none"
          stroke={strokeColor}
          strokeWidth={strokeWidth}
          strokeLinejoin="round"
          strokeLinecap="round"
          data-testid="sparkline-terminal-arrow"
        />
      )}
    </svg>
  );
};

export default KPITrendIndicator;
