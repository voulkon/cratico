import React, { useState, useRef, useCallback, useEffect, useLayoutEffect } from 'react';
import SliderTooltip from './SliderTooltip';
import ActivityChart from './ActivityChart';
import { useSliderFormatters } from '../hooks/useSliderFormatters';
import './DualRangeSlider.css';

const ANNOTATION_GAP = 8;
const AXIS_LABEL_MIN_WIDTH = 480;
const clamp = (value, min, max) => Math.min(Math.max(value, min), Math.max(min, max));

// Pure utility — no component state needed
const getClientX = (e) => (e.touches ? e.touches[0].clientX : e.clientX);

const DualRangeSlider = ({
  min,
  max,
  startValue,
  endValue,
  onChange,
  label,
  formatValue,
  activityData = null
}) => {
  const [isDragging, setIsDragging] = useState(null);
  const [hoverValue, setHoverValue] = useState(null);
  const [hoverPosition, setHoverPosition] = useState({ x: 0, y: 0 });
  const [showActivityTooltip, setShowActivityTooltip] = useState(false);
  const [activityHoverData, setActivityHoverData] = useState(null);
  // Local state for drag values (only update parent on drag complete)
  const [localStartValue, setLocalStartValue] = useState(startValue);
  const [localEndValue, setLocalEndValue] = useState(endValue);
  // Zoom state: viewMin/viewMax define the visible window into the full range
  const [viewMin, setViewMin] = useState(min);
  const [viewMax, setViewMax] = useState(max);
  const sliderRef = useRef(null);
  const containerRef = useRef(null);
  const startAnnotationRef = useRef(null);
  const endAnnotationRef = useRef(null);
  const mergedAnnotationRef = useRef(null);
  const minBoundRef = useRef(null);
  const maxBoundRef = useRef(null);
  const [containerWidth, setContainerWidth] = useState(0);
  const [measureTick, setMeasureTick] = useState(0);
  const [annotationWidths, setAnnotationWidths] = useState({
    start: 0,
    end: 0,
    merged: 0,
    min: 0,
    max: 0,
  });
  const onChangeRef = useRef(onChange);
  useEffect(() => { onChangeRef.current = onChange; });
  const { formatAmount, formatPeriod } = useSliderFormatters();

  // Keep zoom window in sync when the overall min/max changes
  useEffect(() => {
    setViewMin(min);
    setViewMax(max);
  }, [min, max]);

  const isZoomed = viewMin !== min || viewMax !== max;
  const zoomSpan = viewMax - viewMin;

  // Gradual zoom: each step halves/doubles the visible span around the current
  // view center. This avoids the jarring jump from 1× to 12.6× that happened when
  // zoom-in targeted the (possibly tiny) selected range directly.
  const zoomIn = useCallback(() => {
    const center = (viewMin + viewMax) / 2;
    const halfSpan = Math.max(1, (viewMax - viewMin) / 4); // halve the visible span
    const newMin = Math.max(min, Math.round(center - halfSpan));
    const newMax = Math.min(max, Math.round(center + halfSpan));
    if (newMax - newMin < 2) return; // Don't zoom in too far
    setViewMin(newMin);
    setViewMax(newMax);
  }, [viewMin, viewMax, min, max]);

  const zoomOut = useCallback(() => {
    if (!isZoomed) return;
    const center = (viewMin + viewMax) / 2;
    const halfSpan = (viewMax - viewMin); // double the visible span
    const newMin = Math.max(min, Math.round(center - halfSpan));
    const newMax = Math.min(max, Math.round(center + halfSpan));
    setViewMin(newMin);
    setViewMax(newMax);
    // Snap to full range if we've returned to (roughly) the full span
    if (newMin <= min && newMax >= max) {
      setViewMin(min);
      setViewMax(max);
    }
  }, [isZoomed, viewMin, viewMax, min, max]);

  const resetZoom = useCallback(() => {
    setViewMin(min);
    setViewMax(max);
  }, [min, max]);

  // Update local values when props change (but not during drag)
  useEffect(() => {
    if (!isDragging) {
      setLocalStartValue(startValue);
      setLocalEndValue(endValue);
    }
  }, [startValue, endValue, isDragging]);

  const getValueFromPosition = useCallback((clientX) => {
    if (!sliderRef.current) return viewMin;

    const rect = sliderRef.current.getBoundingClientRect();
    const percentage = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return Math.round(viewMin + percentage * (viewMax - viewMin));
  }, [viewMin, viewMax]);

  const handleMouseDown = useCallback((type) => (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(type);
  }, []);

  const handleTouchStart = useCallback((type) => (e) => {
    e.stopPropagation();
    setIsDragging(type);
  }, []);
  const handleMouseMove = useCallback((e) => {
    if (!sliderRef.current) return;

    const clientX = getClientX(e);
    const rect = sliderRef.current.getBoundingClientRect();
    const percentage = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const value = Math.round(viewMin + percentage * (viewMax - viewMin));

    // Always update hover value when not dragging
    if (!isDragging) {
      setHoverValue(value);
      setHoverPosition({ x: clientX, y: e.clientY || e.touches?.[0]?.clientY || 0 });

      // Handle activity data hover
      if (activityData && activityData.data) {
        const dataIndex = Math.floor(percentage * activityData.data.length);
        const hoveredDataPoint = activityData.data[Math.min(dataIndex, activityData.data.length - 1)];
        if (hoveredDataPoint) {
          setActivityHoverData(hoveredDataPoint);
          setShowActivityTooltip(true);
        }
      }
    }
  }, [isDragging, viewMin, viewMax, activityData]);

  const handleTrackClick = useCallback((e) => {
    if (isDragging) return; // Don't handle track clicks while dragging
    if (e.touches) return; // Don't handle touch as click

    const clickValue = getValueFromPosition(getClientX(e));
    const startDistance = Math.abs(clickValue - localStartValue);
    const endDistance = Math.abs(clickValue - localEndValue);

    if (startDistance < endDistance) {
      const newEndValue = localEndValue;
      const newStartValue = Math.min(clickValue, newEndValue);
      setLocalStartValue(newStartValue);
      onChange(newStartValue, newEndValue);
    } else {
      const newStartValue = localStartValue;
      const newEndValue = Math.max(clickValue, newStartValue);
      setLocalEndValue(newEndValue);
      onChange(newStartValue, newEndValue);
    }
  }, [isDragging, getValueFromPosition, localStartValue, localEndValue, onChange]);

  const handleTrackMouseLeave = useCallback(() => {
    if (!isDragging) {
      setHoverValue(null);
      setShowActivityTooltip(false);
      setActivityHoverData(null);
    }
  }, [isDragging]);

  // Keyboard navigation
  const handleKeyDown = useCallback((type) => (e) => {
    const step = e.shiftKey ? Math.ceil((viewMax - viewMin) / 10) : 1; // Shift for bigger steps

    switch (e.key) {
      case 'ArrowLeft':
      case 'ArrowDown':
        e.preventDefault();
        if (type === 'start') {
          const newValue = Math.max(min, localStartValue - step);
          setLocalStartValue(newValue);
          onChange(newValue, localEndValue);
        } else {
          const newValue = Math.max(localStartValue, localEndValue - step);
          setLocalEndValue(newValue);
          onChange(localStartValue, newValue);
        }
        break;
      case 'ArrowRight':
      case 'ArrowUp':
        e.preventDefault();
        if (type === 'start') {
          const newValue = Math.min(localEndValue, localStartValue + step);
          setLocalStartValue(newValue);
          onChange(newValue, localEndValue);
        } else {
          const newValue = Math.min(max, localEndValue + step);
          setLocalEndValue(newValue);
          onChange(localStartValue, newValue);
        }
        break;
      case 'Home':
        e.preventDefault();
        if (type === 'start') {
          setLocalStartValue(min);
          onChange(min, localEndValue);
        } else {
          setLocalEndValue(localStartValue);
          onChange(localStartValue, localStartValue);
        }
        break;
      case 'End':
        e.preventDefault();
        if (type === 'start') {
          setLocalStartValue(localEndValue);
          onChange(localEndValue, localEndValue);
        } else {
          setLocalEndValue(max);
          onChange(localStartValue, max);
        }
        break;
      case 'PageUp':
        e.preventDefault();
        {
          const bigStep = Math.ceil((viewMax - viewMin) / 5);
          if (type === 'start') {
            const newValue = Math.min(localEndValue, localStartValue + bigStep);
            setLocalStartValue(newValue);
            onChange(newValue, localEndValue);
          } else {
            const newValue = Math.min(max, localEndValue + bigStep);
            setLocalEndValue(newValue);
            onChange(localStartValue, newValue);
          }
        }
        break;
      case 'PageDown':
        e.preventDefault();
        {
          const bigStep = Math.ceil((viewMax - viewMin) / 5);
          if (type === 'start') {
            const newValue = Math.max(min, localStartValue - bigStep);
            setLocalStartValue(newValue);
            onChange(newValue, localEndValue);
          } else {
            const newValue = Math.max(localStartValue, localEndValue - bigStep);
            setLocalEndValue(newValue);
            onChange(localStartValue, newValue);
          }
        }
        break;
      default:
        break;
    }
  }, [min, max, viewMin, viewMax, localStartValue, localEndValue, onChange]);

  // Global mouse event handlers for dragging
  useEffect(() => {
    if (isDragging) {
      const handleGlobalMouseMove = (e) => {
        if (!sliderRef.current) return;

        const clientX = getClientX(e);
        const rect = sliderRef.current.getBoundingClientRect();
        const percentage = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
        const value = Math.round(viewMin + percentage * (viewMax - viewMin));

        // Update local state during drag (don't call onChange yet)
        if (isDragging === 'start') {
          const newStartValue = Math.min(value, localEndValue);
          setLocalStartValue(newStartValue);
        } else if (isDragging === 'end') {
          const newEndValue = Math.max(value, localStartValue);
          setLocalEndValue(newEndValue);
        }
      };

      const handleGlobalMouseUp = () => {
        // Call onChange only when drag completes
        onChangeRef.current(localStartValue, localEndValue);
        setIsDragging(null);
      };

      // Add both mouse and touch event listeners
      document.addEventListener('mousemove', handleGlobalMouseMove, { passive: false });
      document.addEventListener('mouseup', handleGlobalMouseUp);
      document.addEventListener('touchmove', handleGlobalMouseMove, { passive: false });
      document.addEventListener('touchend', handleGlobalMouseUp);
      document.addEventListener('touchcancel', handleGlobalMouseUp);
      document.body.style.userSelect = 'none';
      document.body.style.cursor = 'grabbing';

      return () => {
        document.removeEventListener('mousemove', handleGlobalMouseMove);
        document.removeEventListener('mouseup', handleGlobalMouseUp);
        document.removeEventListener('touchmove', handleGlobalMouseMove);
        document.removeEventListener('touchend', handleGlobalMouseUp);
        document.removeEventListener('touchcancel', handleGlobalMouseUp);
        document.body.style.userSelect = '';
        document.body.style.cursor = '';
      };
    }
  }, [isDragging, viewMin, viewMax, localStartValue, localEndValue]);

  // Use local values for rendering during drag, prop values otherwise
  const displayStartValue = isDragging ? localStartValue : startValue;
  const displayEndValue = isDragging ? localEndValue : endValue;

  // Percentages are computed against the *visible* (zoomed) window, not the full range.
  const span = Math.max(1, viewMax - viewMin);
  const startPercentage = Math.max(0, Math.min(100, ((displayStartValue - viewMin) / span) * 100));
  const endPercentage = Math.max(0, Math.min(100, ((displayEndValue - viewMin) / span) * 100));

  const startLabel = formatValue(displayStartValue);
  const endLabel = formatValue(displayEndValue);
  const minLabel = formatValue(viewMin);
  const maxLabel = formatValue(viewMax);
  const mergedLabel = startLabel === endLabel
    ? startLabel
    : `${startLabel} – ${endLabel}`;

  useLayoutEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    setContainerWidth(el.getBoundingClientRect().width);
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;
    const updateWidth = () => setContainerWidth(el.getBoundingClientRect().width);
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateWidth);
      return () => window.removeEventListener('resize', updateWidth);
    }
    const observer = new ResizeObserver(updateWidth);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined' || !document.fonts?.ready) {
      return undefined;
    }
    let cancelled = false;
    document.fonts.ready.then(() => {
      if (!cancelled) setMeasureTick((tick) => tick + 1);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return undefined;
    const annotationRefs = [
      startAnnotationRef,
      endAnnotationRef,
      mergedAnnotationRef,
      minBoundRef,
      maxBoundRef,
    ];
    const observer = new ResizeObserver(() => {
      setMeasureTick((tick) => tick + 1);
    });
    annotationRefs.forEach((ref) => {
      if (ref.current) observer.observe(ref.current);
    });
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    const readWidth = (ref) => (
      ref.current ? ref.current.getBoundingClientRect().width : 0
    );
    const next = {
      start: readWidth(startAnnotationRef),
      end: readWidth(endAnnotationRef),
      merged: readWidth(mergedAnnotationRef),
      min: readWidth(minBoundRef),
      max: readWidth(maxBoundRef),
    };
    setAnnotationWidths((prev) => (
      prev.start === next.start
      && prev.end === next.end
      && prev.merged === next.merged
      && prev.min === next.min
      && prev.max === next.max
        ? prev
        : next
    ));
  }, [startLabel, endLabel, minLabel, maxLabel, containerWidth, measureTick]);

  const annotationLayout = (() => {
    if (containerWidth <= 0) {
      return {
        merged: false,
        showMin: false,
        showMax: false,
        startStyle: { left: `${startPercentage}%`, transform: 'translateX(-50%)' },
        endStyle: { left: `${endPercentage}%`, transform: 'translateX(-50%)' },
        mergedStyle: null,
        minStyle: null,
        maxStyle: null,
      };
    }

    const fitLeft = (percentage, width) => clamp(
      (percentage / 100) * containerWidth - width / 2,
      0,
      containerWidth - width,
    );

    const startLeft = fitLeft(startPercentage, annotationWidths.start);
    const endLeft = fitLeft(endPercentage, annotationWidths.end);
    const merged = startLeft + annotationWidths.start + ANNOTATION_GAP > endLeft;
    const mergedLeft = fitLeft(
      (startPercentage + endPercentage) / 2,
      annotationWidths.merged,
    );

    const shownRects = merged
      ? [{ left: mergedLeft, right: mergedLeft + annotationWidths.merged }]
      : [
          { left: startLeft, right: startLeft + annotationWidths.start },
          { left: endLeft, right: endLeft + annotationWidths.end },
        ];

    const overlapsShown = (left, width) => shownRects.some(
      (rect) => (
        left < rect.right + ANNOTATION_GAP
        && left + width + ANNOTATION_GAP > rect.left
      ),
    );

    const minLeft = 0;
    const maxLeft = containerWidth - annotationWidths.max;
    const boundsFit = (
      annotationWidths.min + annotationWidths.max + ANNOTATION_GAP <= containerWidth
    );
    const showMin = containerWidth >= AXIS_LABEL_MIN_WIDTH
      && boundsFit
      && !overlapsShown(minLeft, annotationWidths.min);
    const showMax = containerWidth >= AXIS_LABEL_MIN_WIDTH
      && boundsFit
      && !overlapsShown(maxLeft, annotationWidths.max);

    return {
      merged,
      showMin,
      showMax,
      startStyle: { left: `${startLeft}px` },
      endStyle: { left: `${endLeft}px` },
      mergedStyle: { left: `${mergedLeft}px` },
      minStyle: { left: `${minLeft}px` },
      maxStyle: { left: `${maxLeft}px` },
    };
  })();

  // Proximity detection: when handles are within a few units, offset them visually
  // so they don't overlap and remain individually grabbable. Previously this only
  // triggered when the values were exactly equal, which left a dead zone where the
  // two handles sat on top of each other but got no separation.
  const proximityThreshold = Math.max(1, Math.ceil(span / 40)); // ~2.5% of visible span
  const valueGap = displayEndValue - displayStartValue;
  const isOverlapping = valueGap === 0;
  const isClose = !isOverlapping && valueGap <= proximityThreshold;

  const handleStyle = (percentage) => ({
    left: `${percentage}%`,
    ...(isOverlapping ? { '--handle-position': `${percentage}%` } : {}),
  });

  return (
    <div className="dual-range-slider" role="group" aria-label={label}>
      <div ref={containerRef} className="slider-container">
        <div
          ref={sliderRef}
          className="slider-track"
          onClick={handleTrackClick}
          onMouseMove={handleMouseMove}
          onTouchMove={handleMouseMove}
          onMouseLeave={handleTrackMouseLeave}
          onTouchEnd={handleTrackMouseLeave}
        >
          <ActivityChart activityData={activityData} />
        </div>

        <div
          className="slider-range"
          style={{
            left: `${startPercentage}%`,
            width: `${endPercentage - startPercentage}%`,
          }}
        />

        <div
          className={`slider-handle start${isDragging === 'start' ? ' dragging' : ''}${isOverlapping ? ' overlap start' : ''}${isClose ? ' close start' : ''}`}
          style={handleStyle(startPercentage)}
          onMouseDown={handleMouseDown('start')}
          onTouchStart={handleTouchStart('start')}
          onKeyDown={handleKeyDown('start')}
          tabIndex={0}
          role="slider"
          aria-label="Start value"
          aria-valuemin={min}
          aria-valuemax={displayEndValue}
          aria-valuenow={displayStartValue}
          aria-valuetext={startLabel}
        />
        <div
          className={`slider-handle end${isDragging === 'end' ? ' dragging' : ''}${isOverlapping ? ' overlap end' : ''}${isClose ? ' close end' : ''}`}
          style={handleStyle(endPercentage)}
          onMouseDown={handleMouseDown('end')}
          onTouchStart={handleTouchStart('end')}
          onKeyDown={handleKeyDown('end')}
          tabIndex={0}
          role="slider"
          aria-label="End value"
          aria-valuemin={displayStartValue}
          aria-valuemax={max}
          aria-valuenow={displayEndValue}
          aria-valuetext={endLabel}
        />

        <div className="slider-annotations" aria-hidden="true">
          <span
            ref={minBoundRef}
            className={`slider-annotation slider-axis-label${annotationLayout.showMin ? '' : ' slider-annotation--hidden'}`}
            style={annotationLayout.minStyle || undefined}
          >
            {minLabel}
          </span>

          <span
            ref={startAnnotationRef}
            className={`slider-annotation slider-annotation--start${annotationLayout.merged ? ' slider-annotation--hidden' : ''}`}
            style={annotationLayout.startStyle}
          >
            {startLabel}
          </span>

          <span
            ref={mergedAnnotationRef}
            className={`slider-annotation slider-annotation--merged${annotationLayout.merged ? '' : ' slider-annotation--hidden'}`}
            style={annotationLayout.mergedStyle || undefined}
          >
            {mergedLabel}
          </span>

          <span
            ref={endAnnotationRef}
            className={`slider-annotation slider-annotation--end${annotationLayout.merged ? ' slider-annotation--hidden' : ''}`}
            style={annotationLayout.endStyle}
          >
            {endLabel}
          </span>

          <span
            ref={maxBoundRef}
            className={`slider-annotation slider-axis-label${annotationLayout.showMax ? '' : ' slider-annotation--hidden'}`}
            style={annotationLayout.maxStyle || undefined}
          >
            {maxLabel}
          </span>
        </div>

        <SliderTooltip
          isVisible={(hoverValue !== null || showActivityTooltip) && !isDragging}
          position={hoverPosition}
          hoverValue={hoverValue}
          activityHoverData={activityHoverData}
          activityGranularity={activityData?.granularity}
          formatValue={formatValue}
          formatAmount={formatAmount}
          formatPeriod={formatPeriod}
        />

        {isDragging && (
          <div
            className="drag-feedback-tooltip"
            style={{ left: `${isDragging === 'start' ? startPercentage : endPercentage}%` }}
          >
            {isDragging === 'start' ? startLabel : endLabel}
          </div>
        )}
      </div>

      <div className="slider-zoom-controls" role="group" aria-label="Zoom controls">
        <button
          type="button"
          className="zoom-button"
          onClick={zoomOut}
          disabled={!isZoomed}
          title="Zoom out"
          aria-label="Zoom out"
        >
          −
        </button>
        <button
          type="button"
          className="zoom-button"
          onClick={zoomIn}
          disabled={zoomSpan <= 2}
          title="Zoom in"
          aria-label="Zoom in"
        >
          +
        </button>
        {isZoomed && (
          <button
            type="button"
            className="zoom-button zoom-reset"
            onClick={resetZoom}
            title="Reset to full range"
            aria-label="Reset zoom"
          >
            ⤢
          </button>
        )}
      </div>
    </div>
  );
};

export default DualRangeSlider;
