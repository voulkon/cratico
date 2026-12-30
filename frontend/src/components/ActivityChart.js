import React from 'react';

const ActivityChart = ({
  buckets = [],
  valueKey = 'amount',
  maxValue = 0,
  viewStart = 0,
  viewEnd = 1,
  selectionStart = 0,
  selectionEnd = 0,
  highlightSelection = false,
  className = '',
}) => {
  const viewSpan = Math.max(1, viewEnd - viewStart);
  if (buckets.length === 0 || maxValue <= 0) return null;

  const selectionBoundaryEnd = selectionEnd + 1;

  return (
    <svg
      className={`activity-chart ${className}`.trim()}
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {buckets.map((bucket, index) => {
        const start = Math.max(bucket.startOffset, viewStart);
        const end = Math.min(bucket.endOffset, viewEnd);
        if (end <= start) return null;

        const value = Number(bucket[valueKey]) || 0;
        if (value <= 0) return null;

        const x = ((start - viewStart) / viewSpan) * 100;
        const width = Math.max(((end - start) / viewSpan) * 100, 0.6);
        const height = Math.max((value / maxValue) * 100, 6);
        const dimmed = highlightSelection
          && !(bucket.endOffset > selectionStart && bucket.startOffset < selectionBoundaryEnd);

        return (
          <rect
            key={`${bucket.startOffset}-${bucket.endOffset}-${index}`}
            className={`activity-chart__bar${dimmed ? ' activity-chart__bar--dim' : ''}`}
            x={x}
            y={100 - height}
            width={width}
            height={height}
          />
        );
      })}
    </svg>
  );
};

export default ActivityChart;
