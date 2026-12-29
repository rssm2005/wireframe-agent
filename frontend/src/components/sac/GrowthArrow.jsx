import { GROWTH_ARROW, growthArrowGeometry } from '../../utils/growthLine.js';

/** Small zig-zag arrow shown above the growth percentage. */
const GrowthArrow = ({ history, direction, color, label }) => {
  const { line, head } = growthArrowGeometry(history, direction);
  const stroke = { fill: 'none', stroke: color, strokeWidth: 2.2, strokeLinecap: 'round', strokeLinejoin: 'round' };
  return (
    <svg className="sac-growth-arrow" viewBox={`0 0 ${GROWTH_ARROW.width} ${GROWTH_ARROW.height}`} role="img" aria-label={label}>
      <polyline points={line} {...stroke} />
      <polyline points={head} {...stroke} />
    </svg>
  );
};

export default GrowthArrow;
