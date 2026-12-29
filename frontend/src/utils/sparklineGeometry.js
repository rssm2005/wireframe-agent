import { KPI_COLORS } from './kpiSemantics.js';

const WIDTH = 76;
const HEIGHT = 34;
const PAD_L = 3;
const PAD_R = 16;
const PAD_T = 9;
const PAD_B = 9;
const STROKE_WIDTH = 1.85;
const CHEVRON_LEN = 5.6;
// Keep half-angle strictly smaller than the stem elevation angle (atan2(6.0, 8.5) ~= 35.2 deg)
// so both arrowhead arms ALWAYS stay strictly behind the tip relative to the Y axis
// (both below tipY for UP arrows, both above tipY for DOWN arrows).
const CHEVRON_ANGLE = (28 * Math.PI) / 180;

function clamp(val, min, max) {
  return Math.max(min, Math.min(max, val));
}

/**
 * Compute pure SVG sparkline polyline & terminal chevron geometry.
 * Terminal arrow direction strictly follows the authoritative CY vs PY comparison
 * (`trendDirection`), never the slope of the final historical sparkline segment.
 */
export function computeSparklineGeometry(
  historicalValues = [],
  performanceStatus = 'neutral',
  trendDirection = null,
  color = null,
) {
  if (!Array.isArray(historicalValues)) return null;

  const clean = historicalValues
    .map((v) => (v === null || v === undefined || v === '' ? NaN : Number(v)))
    .filter((n) => Number.isFinite(n))
    .slice(-7); // Preserve last 5–7 real chronological observations

  if (clean.length < 2) return null;

  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const range = max - min;
  const isFlatData = range === 0;
  // Prevent tiny (<1%) noise from exaggerating into full-height vertical spikes
  const maxAbs = Math.max(Math.abs(min), Math.abs(max), 1);
  const effRange = isFlatData ? 1 : Math.max(range, maxAbs * 0.02);
  const midVal = (min + max) / 2;
  const effMin = midVal - effRange / 2;

  const resolvedDirection = trendDirection || 'unavailable';

  const resolvedStatus = (
    performanceStatus === 'favourable'
    || performanceStatus === 'unfavourable'
    || performanceStatus === 'neutral'
  )
    ? performanceStatus
    : 'neutral';

  const strokeColor = color || KPI_COLORS[resolvedStatus] || KPI_COLORS.neutral;

  const plotW = WIDTH - PAD_L - PAD_R;
  const plotH = HEIGHT - PAD_T - PAD_B;

  const pts = clean.map((n, i) => {
    const x = PAD_L + (i / (clean.length - 1)) * plotW;
    const y = isFlatData
      ? HEIGHT / 2
      : HEIGHT - PAD_B - ((n - effMin) / effRange) * plotH;
    return { x, y };
  });

  const linePoints = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const end = pts[pts.length - 1];

  // Open rounded chevron arrowhead with integrated short lead-in stem (matches reference style).
  // Direction strictly follows CY vs PY (never the slope of the final historical segment).
  let arrowDir = 'none';
  if (resolvedDirection === 'increasing' || resolvedDirection === 'increase' || resolvedDirection === 'up') {
    arrowDir = 'up';
  } else if (resolvedDirection === 'decreasing' || resolvedDirection === 'decrease' || resolvedDirection === 'down') {
    arrowDir = 'down';
  } else if (resolvedDirection === 'flat' || resolvedDirection === 'unchanged') {
    arrowDir = 'right';
  }

  let stemLinePoints = linePoints;
  let chevronPoints = null;
  let chevronCoords = null;
  if (arrowDir !== 'none') {
    // Unmistakable terminal directional stem + sleek open chevron arrowhead.
    // Because PAD_T/PAD_B reserve 9px headroom, end.y is always inside [9, 25],
    // so +/-6px travel never clamps or flattens regardless of prior segment slope.
    const dx = arrowDir === 'right' ? 10.5 : 8.5;
    const dy = arrowDir === 'up' ? -6.0 : (arrowDir === 'down' ? 6.0 : 0);
    const tipX = clamp(end.x + dx, 6.0, WIDTH - 3.0);
    const tipY = clamp(end.y + dy, 3.0, HEIGHT - 3.0);

    const segDx = tipX - end.x;
    const segDy = tipY - end.y;
    const segLen = Math.hypot(segDx, segDy) || 1;
    const ux = segDx / segLen;
    const uy = segDy / segLen;

    const bx = -ux;
    const by = -uy;
    const cosA = Math.cos(CHEVRON_ANGLE);
    const sinA = Math.sin(CHEVRON_ANGLE);

    const arm1X = clamp(tipX + CHEVRON_LEN * (bx * cosA - by * sinA), 2.0, WIDTH - 2.0);
    const arm1Y = clamp(tipY + CHEVRON_LEN * (bx * sinA + by * cosA), 2.0, HEIGHT - 2.0);
    const arm2X = clamp(tipX + CHEVRON_LEN * (bx * cosA + by * sinA), 2.0, WIDTH - 2.0);
    const arm2Y = clamp(tipY + CHEVRON_LEN * (-bx * sinA + by * cosA), 2.0, HEIGHT - 2.0);

    stemLinePoints = `${linePoints} ${tipX.toFixed(1)},${tipY.toFixed(1)}`;
    chevronPoints = `${arm1X.toFixed(1)},${arm1Y.toFixed(1)} ${tipX.toFixed(1)},${tipY.toFixed(1)} ${arm2X.toFixed(1)},${arm2Y.toFixed(1)}`;
    chevronCoords = { arm1X, arm1Y, endX: tipX, endY: tipY, arm2X, arm2Y };
  }

  return {
    width: WIDTH,
    height: HEIGHT,
    strokeWidth: STROKE_WIDTH,
    cleanCount: clean.length,
    resolvedDirection,
    resolvedStatus,
    strokeColor,
    linePoints: stemLinePoints,
    pts,
    end,
    arrowDir,
    chevronPoints,
    chevronCoords,
  };
}
