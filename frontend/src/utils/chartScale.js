/**
 * Cards fill the window, so on a large window (or zoomed out) their content has to grow with them.
 * `mark` sizes bars and points, `text` grows half as fast. Never below 1: when zoomed in the browser
 * already enlarges everything and the page scrolls.
 */
export function scaleFor(width, height) {
  const mark = Math.round(Math.min(2, Math.max(1, Math.min(width / 1400, height / 700))) * 100) / 100;
  return { mark, text: Math.round((1 + (mark - 1) / 2) * 100) / 100 };
}

const TEXT_KEYS = new Set(['fontSize', 'lineHeight', 'distance', 'margin']);
const GRID_KEYS = new Set(['left', 'right', 'top', 'bottom']);
const MARK_KEYS = new Set(['barWidth', 'barMaxWidth', 'symbolSize']);

/** Applies the scale to the sizes inside an ECharts option. The data itself is not touched. */
export function scaleOption(option, { mark, text }) {
  if (mark === 1 && text === 1) return option;
  const walk = (node, parent) => {
    if (Array.isArray(node)) return node.map((x) => walk(x, parent));
    if (!node || typeof node !== 'object') return node;
    return Object.fromEntries(Object.entries(node).map(([key, v]) => {
      if (key === 'data' || key === 'tooltip') return [key, v];
      if (typeof v === 'number') {
        if (MARK_KEYS.has(key)) return [key, Math.round(v * mark)];
        if (TEXT_KEYS.has(key) || (parent === 'grid' && GRID_KEYS.has(key))) return [key, Math.round(v * text * 10) / 10];
        return [key, v];
      }
      return [key, walk(v, key)];
    }));
  };
  return walk(option, '');
}
