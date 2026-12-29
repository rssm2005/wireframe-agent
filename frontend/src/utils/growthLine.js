/** Geometry of the small growth arrow in a KPI card: growth of a few months as a zig-zag, then an arrow. */
export const GROWTH_ARROW = { width: 72, height: 30 };

const BODY_POINTS = 5;
const BODY_END = 50; // the arrow itself runs from here to the tip
const HEAD = 7;

/**
 * `history` gives the shape of the zig-zag. `direction` (1, -1 or 0) is the sign of the growth and
 * alone decides where the arrow points, so arrow and percentage never disagree.
 */
export function growthArrowGeometry(history, direction) {
  const { width, height } = GROWTH_ARROW;
  const values = (history || []).filter((v) => v !== null && v !== '').map(Number).filter(Number.isFinite);
  const sign = Math.sign(direction || 0);
  // The zig-zag leaves room above or below, so the last stroke is always clearly rising or falling.
  const [top, bottom] = sign > 0 ? [12, height - 3] : sign < 0 ? [3, height - 12] : [8, height - 8];
  let body = [[3, sign > 0 ? bottom : sign < 0 ? top : height / 2]];
  if (sign && values.length > 1) {
    const count = Math.min(BODY_POINTS, values.length);
    const shown = Array.from({ length: count }, (_, i) => values[Math.round((i * (values.length - 1)) / (count - 1))]);
    const [lo, hi] = [Math.min(...shown), Math.max(...shown)];
    body = shown.map((v, i) => [
      3 + (i * (BODY_END - 3)) / (count - 1),
      hi === lo ? (top + bottom) / 2 : bottom - ((v - lo) / (hi - lo)) * (bottom - top),
    ]);
  }
  const from = body[body.length - 1];
  const tip = [width - 4, sign > 0 ? 4 : sign < 0 ? height - 4 : height / 2];
  const angle = Math.atan2(tip[1] - from[1], tip[0] - from[0]);
  const arm = (turn) => [tip[0] - HEAD * Math.cos(angle + turn), tip[1] - HEAD * Math.sin(angle + turn)];
  const path = (pts) => pts.map((p) => p.map((n) => n.toFixed(1)).join(',')).join(' ');
  return { line: path([...body, tip]), head: path([arm(0.55), tip, arm(-0.55)]), rise: from[1] - tip[1] };
}
