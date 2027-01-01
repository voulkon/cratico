import React from 'react';

const CHART_HEIGHT = 40;
const TOP_PADDING = 5;
const BOTTOM_PADDING = 5;
const POINT_RADIUS = 3.2;

const PaymentPointsChart = ({
  buckets = [],
  maxValue = 0,
  viewStart = 0,
  viewEnd = 1,
  width = 0,
  selectionStart = 0,
  selectionEnd = 0,
  highlightSelection = false,
  className = '',
}) => {
  if (buckets.length === 0 || maxValue <= 0) return null;

  const viewSpan = Math.max(1, viewEnd - viewStart);
  const chartWidth = Math.max(width, 1);
  const plotHeight = CHART_HEIGHT - TOP_PADDING - BOTTOM_PADDING;

  const points = buckets
    .map((bucket, index) => {
      const start = Math.max(bucket.startOffset, viewStart);
      const end = Math.min(bucket.endOffset, viewEnd);
      if (end <= start) return null;
      const value = Number(bucket.amount) || 0;
      if (value <= 0) return null;
      const center = (start + end) / 2;
      const rawX = ((center - viewStart) / viewSpan) * chartWidth;
      const x = Math.min(
        Math.max(rawX, POINT_RADIUS + 0.5),
        Math.max(POINT_RADIUS + 0.5, chartWidth - POINT_RADIUS - 0.5),
      );
      const ratio = Math.min(value / maxValue, 1);
      const y = CHART_HEIGHT - BOTTOM_PADDING - ratio * plotHeight;
      const dayOffset = Math.floor(center);
      const selected = dayOffset >= selectionStart && dayOffset <= selectionEnd;
      const dimmed = highlightSelection && !selected;
      return {
        key: `${bucket.startOffset}-${bucket.endOffset}-${index}`,
        x,
        y,
        dimmed,
      };
    })
    .filter(Boolean);

  if (points.length === 0) return null;

  return (
    <svg
      className={`payment-points-chart ${className}`.trim()}
      viewBox={`0 0 ${chartWidth} ${CHART_HEIGHT}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {points.map((point) => (
        <g
          key={point.key}
          className={`payment-points-chart__marker${point.dimmed ? ' payment-points-chart__marker--dim' : ''}`}
        >
          <line
            className="payment-points-chart__stem"
            x1={point.x}
            y1={point.y}
            x2={point.x}
            y2={CHART_HEIGHT - BOTTOM_PADDING}
          />
          <circle
            className="payment-points-chart__point"
            cx={point.x}
            cy={point.y}
            r={POINT_RADIUS}
          />
        </g>
      ))}
    </svg>
  );
};

export default PaymentPointsChart;
