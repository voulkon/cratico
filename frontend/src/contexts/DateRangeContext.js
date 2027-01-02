import React, { createContext, useContext, useState, useMemo, useEffect, useRef, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import apiClient from '../api/client';
import {
  DEFAULT_OPERATIONAL_DAY_START_HOUR,
  fromLocalISODate,
  operationalAnchor,
  startOfLocalDay,
  subtractCalendarMonths,
  subtractCalendarYears,
  toLocalISODate,
} from '../utils/dateUtils';

const DateRangeContext = createContext();

// Export the raw context so components can use useContext(DateRangeContext)
// directly for safe optional access (returns undefined when no provider exists).
export { DateRangeContext };

export const useDateRange = () => {
  const context = useContext(DateRangeContext);
  if (!context) {
    throw new Error('useDateRange must be used within DateRangeProvider');
  }
  return context;
};

// Periods the selector/context accepts.  'today' is enabled so first views
// of today's data hit the window the backend warms hourly.
export const validPeriods = ['today', 'yesterday', 'week', 'month', 'year', 'custom'];

// The server's /system/data-anchor/ value wins once it arrives; the local
// operational anchor only covers first paint and offline/error cases.
const ANCHOR_REFRESH_MS = 5 * 60 * 1000;

/**
 * Calculate a period's date range relative to the active data day (anchor).
 *
 * Windows match the backend's warmed windows (``_calendar_windows(anchor)``):
 *   today:     (anchor, anchor)
 *   yesterday: (anchor - 1d, anchor - 1d)
 *   week:      (anchor - 7d, anchor)
 *   month:     (anchor - 1 calendar month, anchor)
 *   year:      (anchor - 1 calendar year, anchor)
 */
export const calculateDateRange = (period, anchorDate) => {
  if (period === 'custom') {
    // Will be set manually
    return null;
  }

  const anchor = anchorDate instanceof Date
    ? startOfLocalDay(anchorDate)
    : (fromLocalISODate(anchorDate) || operationalAnchor());

  const end = startOfLocalDay(anchor);
  const start = startOfLocalDay(anchor);

  switch (period) {
    case 'today':
      break;
    case 'yesterday':
      start.setDate(start.getDate() - 1);
      end.setDate(end.getDate() - 1);
      break;
    case 'week':
      start.setDate(start.getDate() - 7);
      break;
    case 'month':
      return {
        start_date: toLocalISODate(subtractCalendarMonths(start, 1)),
        end_date: toLocalISODate(end),
      };
    case 'year':
      return {
        start_date: toLocalISODate(subtractCalendarYears(start, 1)),
        end_date: toLocalISODate(end),
      };
    default:
      start.setDate(start.getDate() - 7); // Default to week
      break;
  }

  return {
    start_date: toLocalISODate(start),
    end_date: toLocalISODate(end),
  };
};

export const DateRangeProvider = ({ children, defaultPeriod = 'today' }) => {
  const [searchParams, setSearchParams] = useSearchParams();

  // Read initial period from URL (?period=today) falling back to defaultPeriod
  const urlPeriod = searchParams.get('period');
  const initialPeriod =
    urlPeriod && validPeriods.includes(urlPeriod) ? urlPeriod : defaultPeriod;

  const [period, setPeriod] = useState(initialPeriod);
  const [customRange, setCustomRange] = useState(null);
  const [anchorInfo, setAnchorInfo] = useState(() => ({
    anchorDate: operationalAnchor(),
    dayStartHour: DEFAULT_OPERATIONAL_DAY_START_HOUR,
    latestPublishDate: null,
    anchorHasData: null,
    fromServer: false,
  }));
  const anchorRequestRef = useRef(0);

  const applyAnchorPayload = useCallback((data) => {
    if (!data) return;
    const dayStartHour = Number.isInteger(data.day_start_hour)
      ? data.day_start_hour
      : DEFAULT_OPERATIONAL_DAY_START_HOUR;
    const anchorDate = fromLocalISODate(data.anchor_date)
      || operationalAnchor(new Date(), dayStartHour);

    setAnchorInfo((prev) => {
      const sameAnchor = prev.anchorDate.getTime() === anchorDate.getTime();
      if (
        sameAnchor
        && prev.dayStartHour === dayStartHour
        && prev.latestPublishDate === (data.latest_publish_date ?? null)
        && prev.anchorHasData === (data.anchor_has_data ?? null)
      ) {
        return prev;
      }
      return {
        anchorDate,
        dayStartHour,
        latestPublishDate: data.latest_publish_date ?? null,
        anchorHasData: data.anchor_has_data ?? null,
        fromServer: true,
      };
    });
  }, []);

  const fetchAnchor = useCallback(async () => {
    const requestId = anchorRequestRef.current + 1;
    anchorRequestRef.current = requestId;
    try {
      const response = await apiClient.get('/system/data-anchor/');
      if (anchorRequestRef.current !== requestId) return;
      applyAnchorPayload(response.data || {});
    } catch {
      // Keep the local operational anchor; the next refresh will retry.
    }
  }, [applyAnchorPayload]);

  useEffect(() => {
    fetchAnchor();
    const timer = setInterval(fetchAnchor, ANCHOR_REFRESH_MS);
    return () => {
      clearInterval(timer);
      anchorRequestRef.current += 1;
    };
  }, [fetchAnchor]);

  // Keep URL in sync when period changes (so refresh preserves the selection).
  // The period is always written to the URL, including the default, so the
  // first view shows an explicit `?period=today` instead of an empty query.
  useEffect(() => {
    const current = searchParams.get('period');
    if (current !== period) {
      const next = new URLSearchParams(searchParams);
      next.set('period', period);
      setSearchParams(next, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [period]);

  // If the URL changes externally (e.g. back/forward), reflect it in state
  useEffect(() => {
    const p = searchParams.get('period');
    if (p && validPeriods.includes(p) && p !== period) {
      setPeriod(p);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const dateRange = useMemo(() => {
    if (period === 'custom' && customRange) {
      return customRange;
    }
    return calculateDateRange(period, anchorInfo.anchorDate);
  }, [period, customRange, anchorInfo.anchorDate]);

  const anchorIso = toLocalISODate(anchorInfo.anchorDate);
  const localTodayIso = toLocalISODate(new Date());

  const value = {
    period,
    setPeriod,
    dateRange,
    setCustomRange,
    // Active data day ("anchor").  Windows roll over at the operational day
    // start, not at local midnight.
    anchorDate: anchorIso,
    dayStartHour: anchorInfo.dayStartHour,
    latestPublishDate: anchorInfo.latestPublishDate,
    anchorHasData: anchorInfo.anchorHasData,
    isAnchorToday: anchorIso === localTodayIso,
    showingPreviousDay: anchorIso < localTodayIso,
    refetchAnchor: fetchAnchor,
    // Convenience methods
    isToday: period === 'today',
    isWeek: period === 'week',
    isMonth: period === 'month',
    isYear: period === 'year',
    isCustom: period === 'custom'
  };

  return (
    <DateRangeContext.Provider value={value}>
      {children}
    </DateRangeContext.Provider>
  );
};
