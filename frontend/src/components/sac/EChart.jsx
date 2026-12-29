import { useEffect, useRef } from 'react';
import ReactECharts from 'echarts-for-react';

/**
 * ECharts that always fills its box. echarts-for-react skips the first size change after mounting,
 * which left unused space below the plot when the page settled just after the chart was drawn.
 */
const EChart = ({ option, onEvents }) => {
  const box = useRef(null);
  const chart = useRef(null);
  useEffect(() => {
    const el = box.current;
    const observer = new ResizeObserver(() => {
      const instance = chart.current?.getEchartsInstance?.();
      if (!instance || instance.isDisposed()) return;
      if (instance.getWidth() !== el.clientWidth || instance.getHeight() !== el.clientHeight) instance.resize({ width: 'auto', height: 'auto' });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <div ref={box} style={{ height: '100%', width: '100%' }}>
      <ReactECharts
        ref={chart}
        option={option}
        notMerge={true}
        autoResize={false}
        style={{ height: '100%', width: '100%' }}
        opts={{ renderer: 'svg' }}
        onEvents={onEvents}
      />
    </div>
  );
};

export default EChart;
