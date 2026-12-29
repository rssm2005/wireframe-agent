import { useEffect, useState } from 'react';
import { scaleFor } from './chartScale.js';

/** Follows the window size, which also changes with the browser zoom. */
export function useDashboardScale() {
  const [size, setSize] = useState(() => [window.innerWidth, window.innerHeight]);
  useEffect(() => {
    const onResize = () => setSize([window.innerWidth, window.innerHeight]);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  return scaleFor(...size);
}
