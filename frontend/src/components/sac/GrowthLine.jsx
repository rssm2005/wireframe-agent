import { useEffect, useId, useRef, useState } from 'react';
import { growthLineGeometry } from '../../utils/growthLine.js';

/** Line from last year's figure to this year's, ending in an arrow. Fills the width it is given. */
const GrowthLine = ({ values, color, label }) => {
  const box = useRef(null);
  const id = useId();
  const [size, setSize] = useState([0, 0]);
  useEffect(() => {
    const el = box.current;
    const measure = () => setSize([el.clientWidth, el.clientHeight]);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const [width, height] = size;
  const g = growthLineGeometry(values, width, height);
  return (
    <div ref={box} className="sac-growth-line">
      {g && (
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={color} stopOpacity="0.2" />
              <stop offset="1" stopColor={color} stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d={g.area} fill={`url(#${id})`} />
          <path d={g.line} fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          <polygon points={g.arrow} fill={color} stroke={color} strokeWidth="1.2" strokeLinejoin="round" />
        </svg>
      )}
    </div>
  );
};

export default GrowthLine;
