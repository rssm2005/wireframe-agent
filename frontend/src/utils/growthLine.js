/** Geometry of the growth line in a KPI card: a smooth line that ends in an arrow. */

const MAX_POINTS = 6;

/**
 * The points to draw. The first and last value always stay; values near the end that would turn the
 * arrow against the overall change are skipped, so the arrow and the percentage never disagree.
 */
export function pickPoints(values) {
  const clean = values.map((v) => (v === null || v === undefined || v === '' ? NaN : Number(v))).filter(Number.isFinite);
  if (clean.length < 2) return [];
  const last = clean.length - 1;
  const overall = Math.sign(clean[last] - clean[0]);
  let before = last - 1;
  while (before > 0 && Math.sign(clean[last] - clean[before]) !== overall) before -= 1;
  const count = Math.min(MAX_POINTS - 1, before + 1);
  const idx = Array.from({ length: count }, (_, i) => (count === 1 ? 0 : Math.round((i * before) / (count - 1))));
  return [...idx, last].map((i) => ({ at: i / last, value: clean[i] }));
}

/** SVG paths for a box of the given size, or null when there is nothing to draw. */
export function growthLineGeometry(values, width, height) {
  const points = pickPoints(values || []);
  if (!points.length || width < 20) return null;
  const head = 9;
  const pad = 6;
  const lo = Math.min(...points.map((p) => p.value));
  const hi = Math.max(...points.map((p) => p.value));
  const y = (v) => (hi === lo ? height / 2 : height - pad - ((v - lo) / (hi - lo)) * (height - 2 * pad));
  const pts = points.map((p) => [2 + p.at * (width - 5), y(p.value)]);

  // Monotone cubic: smooth without overshooting the values.
  const slope = pts.slice(1).map((p, i) => (p[1] - pts[i][1]) / (p[0] - pts[i][0]));
  const tangent = pts.map((_, i) => {
    if (i === 0) return slope[0];
    if (i === pts.length - 1) return slope[i - 1];
    return slope[i - 1] * slope[i] <= 0 ? 0 : (2 * slope[i - 1] * slope[i]) / (slope[i - 1] + slope[i]);
  });
  const n = (v) => v.toFixed(1);
  const tip = pts[pts.length - 1];
  const angle = Math.atan(slope[slope.length - 1]);
  const back = (len, side) => [
    tip[0] - len * Math.cos(angle) - side * Math.sin(angle),
    tip[1] - len * Math.sin(angle) + side * Math.cos(angle),
  ];
  // The line stops inside the arrow head, so the tip stays sharp.
  const end = back(head * 0.7, 0);
  const curve = pts.slice(1).map((p, i) => {
    const target = i === pts.length - 2 ? end : p;
    const dx = (target[0] - pts[i][0]) / 3;
    return `C${n(pts[i][0] + dx)},${n(pts[i][1] + dx * tangent[i])} ${n(target[0] - dx)},${n(target[1] - dx * tangent[i + 1])} ${n(target[0])},${n(target[1])}`;
  }).join('');
  const line = `M${n(pts[0][0])},${n(pts[0][1])}${curve}`;
  const arrow = [tip, back(head, head * 0.55), back(head * 0.72, 0), back(head, -head * 0.55)].map((p) => p.map(n).join(',')).join(' ');
  return { line, area: `${line}L${n(end[0])},${height}L${n(pts[0][0])},${height}Z`, arrow, rising: tip[1] < pts[0][1] };
}
