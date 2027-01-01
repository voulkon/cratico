import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import SliderTooltip from './SliderTooltip';
import ActivityChart from './ActivityChart';
import PaymentPointsChart from './PaymentPointsChart';
import { useSliderFormatters } from '../hooks/useSliderFormatters';
import { formatCompactAmount } from '../utils/format';
import { useTranslation } from '../contexts/TranslationContext';
import {
  buildActivityBuckets,
  buildTicks,
  dayNumberFromISO,
  formatDayNumber,
  formatRangeDays,
  formatValueForSpan,
  isoFromDayNumber,
} from '../utils/timeAxis';
import './DualRangeSlider.css';

const MIN_ZOOM_DAYS = 7;
const ZOOM_MIN_TOTAL_DAYS = 90;
const HANDLE_JOIN_GAP_PX = 26;
const HANDLE_CLOSE_PX = 44;

const clamp = (value, min, max) => Math.min(Math.max(value, min), Math.max(min, max));

const DualRangeSlider = ({
  minDate,
  maxDate,
  startDate,
  endDate,
  onChange,
  label,
  activityData = null,
  paymentsData = null,
}) => {
  const { t } = useTranslation();
  const { formatAmount } = useSliderFormatters();

  const minDay = dayNumberFromISO(minDate);
  const maxDay = dayNumberFromISO(maxDate);
  const hasRange = minDay != null && maxDay != null && maxDay >= minDay;
  const rangeMinDay = hasRange ? minDay : 0;
  const totalDays = hasRange ? maxDay - minDay + 1 : 1;
  const lastOffset = totalDays - 1;

  const toOffset = useCallback((iso, fallback) => {
    const day = dayNumberFromISO(iso);
    if (day == null) return fallback;
    return clamp(day - rangeMinDay, 0, lastOffset);
  }, [rangeMinDay, lastOffset]);

  const startProp = toOffset(startDate, 0);
  const endProp = Math.max(startProp, toOffset(endDate, lastOffset));

  const [range, setRange] = useState({ start: startProp, end: endProp });
  const [dragging, setDragging] = useState(null);
  const [hover, setHover] = useState(null);
  const [overviewHover, setOverviewHover] = useState(null);
  const [view, setView] = useState({ start: 0, end: totalDays });
  const [width, setWidth] = useState(0);

  const plotRef = useRef(null);
  const overviewRef = useRef(null);
  const trackRef = useRef(null);
  const dragRef = useRef(null);
  const rangeRef = useRef(range);
  const viewRef = useRef(view);
  const onChangeRef = useRef(onChange);

  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  useEffect(() => {
    if (dragRef.current) return;
    const next = { start: startProp, end: endProp };
    rangeRef.current = next;
    setRange(next);
  }, [startProp, endProp]);

  const setViewState = useCallback((nextView) => {
    viewRef.current = nextView;
    setView(nextView);
  }, []);

  useEffect(() => {
    const nextView = { start: 0, end: totalDays };
    viewRef.current = nextView;
    setView(nextView);
  }, [totalDays, rangeMinDay]);

  useLayoutEffect(() => {
    const el = plotRef.current;
    if (!el) return;
    setWidth(el.getBoundingClientRect().width);
  }, []);

  useEffect(() => {
    const el = plotRef.current;
    if (!el) return undefined;
    const updateWidth = () => setWidth(el.getBoundingClientRect().width);
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateWidth);
      return () => window.removeEventListener('resize', updateWidth);
    }
    const observer = new ResizeObserver(updateWidth);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const { buckets, maxAmount, maxCount } = useMemo(
    () => buildActivityBuckets(activityData, rangeMinDay, rangeMinDay + totalDays),
    [activityData, rangeMinDay, totalDays],
  );
  const valueKey = maxCount > 0 ? 'count' : 'amount';
  const maxValue = maxCount > 0 ? maxCount : maxAmount;

  const hasPaymentSeries = Boolean(paymentsData && Array.isArray(paymentsData.data));
  const paymentBucketsResult = useMemo(
    () => buildActivityBuckets(paymentsData, rangeMinDay, rangeMinDay + totalDays),
    [paymentsData, rangeMinDay, totalDays],
  );
  const overviewBuckets = hasPaymentSeries ? paymentBucketsResult.buckets : buckets;
  const overviewValueKey = hasPaymentSeries ? 'amount' : valueKey;
  const overviewMaxValue = hasPaymentSeries ? paymentBucketsResult.maxAmount : maxValue;

  const viewSpan = Math.max(1, view.end - view.start);
  const isZoomed = view.start > 0 || view.end < totalDays;
  const showZoomControls = totalDays > ZOOM_MIN_TOTAL_DAYS;

  const toPercent = (boundaryOffset) => clamp(
    ((boundaryOffset - view.start) / viewSpan) * 100,
    0,
    100,
  );
  const startPercent = toPercent(range.start);
  const endPercent = toPercent(range.end + 1);
  const startRawPx = (startPercent / 100) * width;
  const endRawPx = (endPercent / 100) * width;
  const isClose = width > 0 && (endRawPx - startRawPx) < HANDLE_CLOSE_PX;
  const isJoined = isClose && (endRawPx - startRawPx) < HANDLE_JOIN_GAP_PX;

  let startPx = startRawPx;
  let endPx = endRawPx;
  if (isJoined) {
    const mid = (startRawPx + endRawPx) / 2;
    startPx = mid - HANDLE_JOIN_GAP_PX / 2;
    endPx = mid + HANDLE_JOIN_GAP_PX / 2;
    if (startPx < 0) {
      endPx -= startPx;
      startPx = 0;
    }
    if (endPx > width) {
      startPx -= endPx - width;
      endPx = width;
      if (startPx < 0) startPx = 0;
    }
  }
  const handleStyle = (percent, px) => (
    width > 0 ? { left: `${px}px` } : { left: `${percent}%` }
  );

  const ticks = useMemo(() => buildTicks(
    rangeMinDay + view.start,
    rangeMinDay + view.end,
    width,
  ), [rangeMinDay, view.start, view.end, width]);

  const selectedStartDay = rangeMinDay + range.start;
  const selectedEndDay = rangeMinDay + range.end;
  const selectedDays = range.end - range.start + 1;
  const durationText = selectedDays === 1
    ? t('exploration.dayCountOne')
    : t('exploration.dayCountMany', { days: selectedDays });
  const summaryText = t('exploration.selectionSummary', {
    range: formatRangeDays(selectedStartDay, selectedEndDay),
    duration: durationText,
  });
  const viewRangeText = formatRangeDays(rangeMinDay + view.start, rangeMinDay + view.end - 1);
  const viewSpanDays = view.end - view.start;

  const applyRange = useCallback((next, notify = false) => {
    rangeRef.current = next;
    setRange(next);

    const currentView = viewRef.current;
    const span = currentView.end - currentView.start;
    let nextViewStart = currentView.start;
    let nextViewEnd = currentView.end;
    if (next.start < nextViewStart) {
      nextViewStart = next.start;
      nextViewEnd = nextViewStart + span;
    } else if (next.end + 1 > nextViewEnd) {
      nextViewEnd = next.end + 1;
      nextViewStart = nextViewEnd - span;
    }
    if (nextViewStart < 0) {
      nextViewStart = 0;
      nextViewEnd = Math.min(totalDays, span);
    }
    if (nextViewEnd > totalDays) {
      nextViewEnd = totalDays;
      nextViewStart = Math.max(0, nextViewEnd - span);
    }
    if (nextViewStart !== currentView.start || nextViewEnd !== currentView.end) {
      setViewState({ start: nextViewStart, end: nextViewEnd });
    }

    if (notify && onChangeRef.current) {
      onChangeRef.current(
        isoFromDayNumber(rangeMinDay + next.start),
        isoFromDayNumber(rangeMinDay + next.end),
      );
    }
  }, [rangeMinDay, totalDays, setViewState]);

  const commitRange = useCallback((next) => {
    if (next.start === rangeRef.current.start && next.end === rangeRef.current.end) return;
    applyRange(next, true);
  }, [applyRange]);

  const getViewCoord = useCallback((clientX) => {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return null;
    const fraction = clamp((clientX - rect.left) / rect.width, 0, 1);
    return viewRef.current.start + fraction * (viewRef.current.end - viewRef.current.start);
  }, []);

  const startDrag = (which) => (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const coord = getViewCoord(e.clientX);
    if (coord == null) return;
    e.preventDefault();
    e.stopPropagation();
    const current = rangeRef.current;
    const boundary = which === 'start' ? current.start : current.end + 1;
    dragRef.current = {
      which,
      pointerId: e.pointerId,
      grabOffset: coord - boundary,
      start: current.start,
      end: current.end,
    };
    if (typeof e.currentTarget.setPointerCapture === 'function') {
      e.currentTarget.setPointerCapture(e.pointerId);
    }
    setDragging(which);
    setHover(null);
  };

  const handleDragMove = (e) => {
    const drag = dragRef.current;
    if (!drag || e.pointerId !== drag.pointerId) return;
    const coord = getViewCoord(e.clientX);
    if (coord == null) return;
    if (e.cancelable) e.preventDefault();
    const boundary = coord - drag.grabOffset;
    let next;
    if (drag.which === 'start') {
      next = {
        start: clamp(Math.round(boundary), 0, drag.end),
        end: drag.end,
      };
    } else {
      next = {
        start: drag.start,
        end: clamp(Math.round(boundary) - 1, drag.start, lastOffset),
      };
    }
    if (next.start !== rangeRef.current.start || next.end !== rangeRef.current.end) {
      applyRange(next);
    }
  };

  const endDrag = (e) => {
    const drag = dragRef.current;
    if (!drag || e.pointerId !== drag.pointerId) return;
    dragRef.current = null;
    if (typeof e.currentTarget.releasePointerCapture === 'function') {
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch (err) {
        // Pointer capture may already be released.
      }
    }
    setDragging(null);
    const next = rangeRef.current;
    if (next.start !== startProp || next.end !== endProp) {
      applyRange(next, true);
    }
  };

  const handlePlotClick = (e) => {
    if (dragRef.current) return;
    const coord = getViewCoord(e.clientX);
    if (coord == null) return;
    const current = rangeRef.current;
    const dayCell = clamp(Math.floor(coord), 0, lastOffset);
    const startBoundary = current.start;
    const endBoundary = current.end + 1;
    const clickBoundary = clamp(coord, 0, totalDays);
    const moveStart = Math.abs(clickBoundary - startBoundary)
      < Math.abs(clickBoundary - endBoundary);
    const next = moveStart
      ? { start: Math.min(dayCell, current.end), end: current.end }
      : { start: current.start, end: Math.max(dayCell, current.start) };
    commitRange(next);
  };

  const handlePlotPointerMove = (e) => {
    if (dragRef.current) return;
    if (e.pointerType === 'touch') return;
    if (
      typeof Element !== 'undefined'
      && e.target instanceof Element
      && e.target.closest('.slider-handle')
    ) {
      return;
    }
    const coord = getViewCoord(e.clientX);
    if (coord == null) return;
    const dayOffset = clamp(Math.floor(coord), 0, lastOffset);
    const bucket = buckets.find(
      (item) => dayOffset >= item.startOffset && dayOffset < item.endOffset,
    ) || null;
    setHover({
      x: e.clientX,
      y: e.clientY,
      dateLabel: formatDayNumber(rangeMinDay + dayOffset, 'dayYear'),
      activityHover: bucket && (bucket.count > 0 || bucket.amount > 0)
        ? { label: bucket.label, count: bucket.count, amount: bucket.amount }
        : null,
    });
  };

  const handlePlotPointerLeave = () => {
    if (!dragRef.current) setHover(null);
  };

  const handleOverviewPointerMove = (e) => {
    if (!hasPaymentSeries || dragRef.current) return;
    if (e.pointerType === 'touch') return;
    const rect = overviewRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;
    const pointerX = clamp(e.clientX - rect.left, 0, rect.width);
    let nearest = null;
    for (const bucket of overviewBuckets) {
      if (bucket.amount <= 0) continue;
      const start = Math.max(bucket.startOffset, 0);
      const end = Math.min(bucket.endOffset, totalDays);
      if (end <= start) continue;
      const center = (start + end) / 2;
      const centerX = (center / totalDays) * rect.width;
      const distance = Math.abs(pointerX - centerX);
      if (!nearest || distance < nearest.distance) {
        nearest = {
          bucket,
          centerX,
          distance,
          threshold: Math.max(
            10,
            ((end - start) / totalDays) * rect.width / 2,
          ),
        };
      }
    }
    if (!nearest || nearest.distance > nearest.threshold) {
      setOverviewHover(null);
      return;
    }
    setOverviewHover({
      x: rect.left + nearest.centerX,
      y: rect.top,
      periodLabel: nearest.bucket.label,
      amount: nearest.bucket.amount,
    });
  };

  const handleOverviewPointerLeave = () => {
    setOverviewHover(null);
  };

  const handleKeyDown = (which) => (e) => {
    const current = rangeRef.current;
    const step = e.shiftKey ? 7 : 1;
    const bigStep = Math.max(1, Math.round(viewSpanDays / 5));
    let next = null;
    switch (e.key) {
      case 'ArrowLeft':
      case 'ArrowDown':
        e.preventDefault();
        next = which === 'start'
          ? { start: clamp(current.start - step, 0, current.end), end: current.end }
          : { start: current.start, end: clamp(current.end - step, current.start, lastOffset) };
        break;
      case 'ArrowRight':
      case 'ArrowUp':
        e.preventDefault();
        next = which === 'start'
          ? { start: clamp(current.start + step, 0, current.end), end: current.end }
          : { start: current.start, end: clamp(current.end + step, current.start, lastOffset) };
        break;
      case 'PageUp':
        e.preventDefault();
        next = which === 'start'
          ? { start: clamp(current.start + bigStep, 0, current.end), end: current.end }
          : { start: current.start, end: clamp(current.end + bigStep, current.start, lastOffset) };
        break;
      case 'PageDown':
        e.preventDefault();
        next = which === 'start'
          ? { start: clamp(current.start - bigStep, 0, current.end), end: current.end }
          : { start: current.start, end: clamp(current.end - bigStep, current.start, lastOffset) };
        break;
      case 'Home':
        e.preventDefault();
        next = which === 'start'
          ? { start: 0, end: current.end }
          : { start: current.start, end: current.start };
        break;
      case 'End':
        e.preventDefault();
        next = which === 'start'
          ? { start: current.end, end: current.end }
          : { start: current.start, end: lastOffset };
        break;
      default:
        return;
    }
    if (next) commitRange(next);
  };

  const clampView = useCallback((start, span) => {
    const safeSpan = clamp(Math.round(span), 1, totalDays);
    const maxStart = totalDays - safeSpan;
    const safeStart = clamp(Math.round(start), 0, Math.max(0, maxStart));
    return { start: safeStart, end: safeStart + safeSpan };
  }, [totalDays]);

  const selectionCenter = (range.start + range.end + 1) / 2;
  const minZoomSpan = Math.min(MIN_ZOOM_DAYS, totalDays);
  const canFocus = showZoomControls && viewSpan > minZoomSpan;

  const focusSelection = () => {
    if (!canFocus) return;
    const selectedSpan = range.end - range.start + 1;
    const paddedSpan = Math.max(selectedSpan * 2, minZoomSpan);
    let targetSpan = paddedSpan < viewSpan ? paddedSpan : Math.round(viewSpan / 2);
    targetSpan = clamp(targetSpan, minZoomSpan, viewSpan - 1);
    setViewState(clampView(selectionCenter - targetSpan / 2, targetSpan));
  };

  const zoomOut = () => {
    if (!isZoomed) return;
    const targetSpan = Math.min(totalDays, Math.round(viewSpan * 2));
    setViewState(clampView(selectionCenter - targetSpan / 2, targetSpan));
  };

  const showAll = () => {
    if (!isZoomed) return;
    setViewState({ start: 0, end: totalDays });
  };

  if (!hasRange) return null;

  const activeDay = rangeMinDay + (dragging === 'start' ? range.start : range.end);
  const activePercent = dragging === 'start' ? startPercent : endPercent;
  const overviewSelectionLeft = clamp((range.start / totalDays) * 100, 0, 100);
  const overviewSelectionWidth = clamp(selectedDays / totalDays * 100, 0, 100);
  const overviewViewLeft = clamp((view.start / totalDays) * 100, 0, 100);
  const overviewViewWidth = clamp((viewSpan / totalDays) * 100, 0, 100);

  const startClassName = [
    'slider-handle',
    'slider-handle--start',
    dragging === 'start' ? 'is-dragging' : '',
    isClose ? 'is-close' : '',
    isJoined ? 'is-joined' : '',
  ].filter(Boolean).join(' ');
  const endClassName = [
    'slider-handle',
    'slider-handle--end',
    dragging === 'end' ? 'is-dragging' : '',
    isClose ? 'is-close' : '',
    isJoined ? 'is-joined' : '',
  ].filter(Boolean).join(' ');

  return (
    <div className="dual-range-slider" role="group" aria-label={label}>
      <div className="slider-summary">{summaryText}</div>

      <div
        ref={plotRef}
        className="slider-plot"
        onClick={handlePlotClick}
        onPointerMove={handlePlotPointerMove}
        onPointerLeave={handlePlotPointerLeave}
      >
        <ActivityChart
          buckets={buckets}
          valueKey={valueKey}
          maxValue={maxValue}
          viewStart={view.start}
          viewEnd={view.end}
          selectionStart={range.start}
          selectionEnd={range.end}
          highlightSelection
          className="activity-chart--main"
        />

        <div className="slider-range" aria-hidden="true" style={{
          left: `${startPercent}%`,
          width: `${Math.max(0, endPercent - startPercent)}%`,
        }} />

        <div ref={trackRef} className="slider-track" aria-hidden="true" />

        <div className="slider-ticks" aria-hidden="true">
          {ticks.map((tick) => {
            const left = ((tick.day - (rangeMinDay + view.start)) / viewSpan) * 100;
            return (
              <span
                key={tick.day}
                className="slider-tick"
                style={{ left: `${left}%` }}
              >
                {tick.label}
              </span>
            );
          })}
        </div>

        <div
          className={startClassName}
          style={handleStyle(startPercent, startPx)}
          onPointerDown={startDrag('start')}
          onPointerMove={handleDragMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          onLostPointerCapture={endDrag}
          onPointerEnter={() => { if (!dragRef.current) setHover(null); }}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={handleKeyDown('start')}
          tabIndex={0}
          role="slider"
          aria-label={t('exploration.startValue')}
          aria-orientation="horizontal"
          aria-valuemin={0}
          aria-valuemax={range.end}
          aria-valuenow={range.start}
          aria-valuetext={formatDayNumber(selectedStartDay, 'dayYear')}
        />

        <div
          className={endClassName}
          style={handleStyle(endPercent, endPx)}
          onPointerDown={startDrag('end')}
          onPointerMove={handleDragMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          onLostPointerCapture={endDrag}
          onPointerEnter={() => { if (!dragRef.current) setHover(null); }}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={handleKeyDown('end')}
          tabIndex={0}
          role="slider"
          aria-label={t('exploration.endValue')}
          aria-orientation="horizontal"
          aria-valuemin={range.start}
          aria-valuemax={lastOffset}
          aria-valuenow={range.end}
          aria-valuetext={formatDayNumber(selectedEndDay, 'dayYear')}
        />

        {dragging && (
          <div
            className="drag-feedback-tooltip"
            style={{ left: `${activePercent}%` }}
            aria-hidden="true"
          >
            {formatValueForSpan(activeDay, viewSpanDays)}
          </div>
        )}
      </div>

      {showZoomControls && (
        <div className="slider-zoom">
          {hasPaymentSeries && (
            <p className="slider-overview-caption">
              {t('exploration.paymentsOverviewCaption')}
            </p>
          )}
          <div className="slider-overview-row">
            <div
              ref={overviewRef}
              className={`slider-overview${hasPaymentSeries ? ' is-interactive' : ''}`}
              role="img"
              aria-label={hasPaymentSeries
                ? t('exploration.paymentsOverview')
                : undefined}
              onPointerMove={handleOverviewPointerMove}
              onPointerLeave={handleOverviewPointerLeave}
            >
              {hasPaymentSeries ? (
                <PaymentPointsChart
                  buckets={overviewBuckets}
                  maxValue={overviewMaxValue}
                  viewStart={0}
                  viewEnd={totalDays}
                  width={width}
                  selectionStart={range.start}
                  selectionEnd={range.end}
                  highlightSelection
                />
              ) : (
                <ActivityChart
                  buckets={overviewBuckets}
                  valueKey={overviewValueKey}
                  maxValue={overviewMaxValue}
                  viewStart={0}
                  viewEnd={totalDays}
                  selectionStart={range.start}
                  selectionEnd={range.end}
                  highlightSelection
                  className="activity-chart--overview"
                />
              )}
              <span
                className="slider-overview__selection"
                style={{
                  left: `${overviewSelectionLeft}%`,
                  width: `${overviewSelectionWidth}%`,
                }}
              />
              <span
                className="slider-overview__window"
                style={{
                  left: `${overviewViewLeft}%`,
                  width: `${overviewViewWidth}%`,
                }}
              />
            </div>
            {hasPaymentSeries && overviewMaxValue > 0 && (
              <div className="slider-overview-scale" aria-hidden="true">
                <span>{formatCompactAmount(overviewMaxValue)}</span>
                <span>0</span>
              </div>
            )}
          </div>

          <div
            className="slider-zoom-controls"
            role="group"
            aria-label={t('exploration.zoomControls')}
          >
            {isZoomed && (
              <span className="slider-view-status">
                {t('exploration.viewWindow', { range: viewRangeText })}
              </span>
            )}
            <button
              type="button"
              className="slider-control-button"
              onClick={focusSelection}
              disabled={!canFocus}
            >
              {t('exploration.focusSelection')}
            </button>
            <button
              type="button"
              className="slider-control-button"
              onClick={zoomOut}
              disabled={!isZoomed}
            >
              {t('exploration.zoomOut')}
            </button>
            <button
              type="button"
              className="slider-control-button"
              onClick={showAll}
              disabled={!isZoomed}
            >
              {t('exploration.showAll')}
            </button>
          </div>
        </div>
      )}

      <SliderTooltip
        isVisible={hover !== null && !dragging}
        position={hover || { x: 0, y: 0 }}
        dateLabel={hover?.dateLabel || ''}
        activityHover={hover?.activityHover || null}
        formatAmount={formatAmount}
      />

      <SliderTooltip
        isVisible={overviewHover !== null}
        position={overviewHover || { x: 0, y: 0 }}
        dateLabel={overviewHover?.periodLabel || ''}
        activityHover={overviewHover ? {
          label: t('exploration.paymentsPeriodLabel'),
          amount: overviewHover.amount,
        } : null}
        formatAmount={formatAmount}
      />
    </div>
  );
};

export default DualRangeSlider;
