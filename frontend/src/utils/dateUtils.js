/**
 * Format a Date as YYYY-MM-DD in LOCAL time.
 *
 * NEVER use date.toISOString().split('T')[0] — toISOString() converts
 * to UTC, shifting dates across midnight for timezones ahead of UTC.
 * A midnight Date in Athens (UTC+3) becomes the previous day in UTC.
 */
import {
  dayNumberFromISO,
  isoFromDayNumber,
  parsePeriodToRange,
} from './timeAxis';

export const toLocalISODate = (d) => {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
};

export const createDateRangeUtils = () => {
  const currentYear = new Date().getFullYear();
  const currentMonth = new Date().getMonth();
  const minYear = currentYear - 9;
  const maxYear = currentYear;

  const yearMonthToIndex = (year, month) => {
    return (year - minYear) * 12 + month;
  };

  const indexToYearMonth = (index) => {
    const year = minYear + Math.floor(index / 12);
    const month = index % 12;
    return { year, month };
  };

  const yearMonthToDate = (year, month, isEndDate = false) => {
    if (isEndDate) {
      const lastDay = new Date(year, month + 1, 0).getDate();
      return `${year}-${String(month + 1).padStart(2, '0')}-${String(lastDay).padStart(2, '0')}`;
    }
    return `${year}-${String(month + 1).padStart(2, '0')}-01`;
  };

  const formatMonth = (year, month) => {
    const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                       'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return `${monthNames[month]} ${year}`;
  };

  const defaultStartIndex = yearMonthToIndex(currentYear - 1, currentMonth);
  const defaultEndIndex = yearMonthToIndex(currentYear, currentMonth);

  return {
    currentYear,
    currentMonth,
    minYear,
    maxYear,
    yearMonthToIndex,
    indexToYearMonth,
    yearMonthToDate,
    formatMonth,
    defaultStartIndex,
    defaultEndIndex,
    maxMonthIndex: (maxYear - minYear + 1) * 12 - 1
  };
};

// Re-exported from utils/format.js for backward compatibility.
// Prefer importing directly from '../utils/format' in new code.
export { formatAmount } from './format';

export const formatDate = (dateString, options = {}) => {
  if (!dateString) return '';

  const defaultOptions = {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    ...options
  };

  return new Date(dateString).toLocaleDateString(undefined, defaultOptions);
};

export const createDynamicDateRangeUtils = (entityDateRange) => {
  if (!entityDateRange || !entityDateRange.has_data || !entityDateRange.date_range) {
    return null;
  }

  const minDay = dayNumberFromISO(entityDateRange.date_range.earliest);
  const maxDay = dayNumberFromISO(entityDateRange.date_range.latest);
  if (minDay == null || maxDay == null || maxDay < minDay) {
    return null;
  }

  const totalDays = maxDay - minDay + 1;
  const buildDefaultRange = (startDay) => ({
    startDate: isoFromDayNumber(startDay),
    endDate: isoFromDayNumber(maxDay),
  });

  return {
    minDay,
    maxDay,
    totalDays,
    earliest: isoFromDayNumber(minDay),
    latest: isoFromDayNumber(maxDay),
    spanDays: maxDay - minDay,

    getDefaultRange: () => {
      const defaultSpan = Math.min(totalDays, 90);
      return buildDefaultRange(maxDay - defaultSpan + 1);
    },

    getProgressiveDefaultRange: (activityChart) => {
      const THRESHOLD = 5;
      const MAX_WINDOW_DAYS = 365;
      const data = Array.isArray(activityChart)
        ? activityChart
        : activityChart?.data || [];
      const granularity = Array.isArray(activityChart)
        ? undefined
        : activityChart?.granularity;

      if (data.length === 0) {
        const defaultSpan = Math.min(totalDays, 90);
        return buildDefaultRange(maxDay - defaultSpan + 1);
      }

      const buckets = [];
      for (const item of data) {
        const range = parsePeriodToRange(item.period ?? item.month, granularity);
        if (!range) continue;
        buckets.push({
          startDay: range.startDay,
          count: Number(item.count) || 0,
        });
      }
      if (buckets.length === 0) {
        const defaultSpan = Math.min(totalDays, 90);
        return buildDefaultRange(maxDay - defaultSpan + 1);
      }
      buckets.sort((a, b) => a.startDay - b.startDay);

      const windowFloor = Math.max(minDay, maxDay - MAX_WINDOW_DAYS + 1);
      let cumulative = 0;
      let startDay = null;
      for (let i = buckets.length - 1; i >= 0; i -= 1) {
        const bucket = buckets[i];
        if (bucket.startDay > maxDay) continue;
        cumulative += bucket.count;
        startDay = Math.max(bucket.startDay, windowFloor);
        if (cumulative >= THRESHOLD) break;
        if (startDay <= windowFloor) break;
      }

      const defaultSpan = Math.min(totalDays, 90);
      return buildDefaultRange(startDay ?? maxDay - defaultSpan + 1);
    },
  };
};

export const resolveInitialDateRange = (
  dateUtils,
  urlStartDate,
  urlEndDate,
  activityChart
) => {
  if (!dateUtils) {
    return { timeRange: null };
  }

  if (urlStartDate && urlEndDate) {
    const rawStartDay = dayNumberFromISO(urlStartDate);
    const rawEndDay = dayNumberFromISO(urlEndDate);
    if (rawStartDay != null && rawEndDay != null) {
      const lo = Math.min(rawStartDay, rawEndDay);
      const hi = Math.max(rawStartDay, rawEndDay);
      const clampedLo = Math.max(dateUtils.minDay, Math.min(dateUtils.maxDay, lo));
      const clampedHi = Math.max(dateUtils.minDay, Math.min(dateUtils.maxDay, hi));
      return {
        timeRange: {
          startDate: isoFromDayNumber(clampedLo),
          endDate: isoFromDayNumber(clampedHi),
        },
      };
    }
  }

  return {
    timeRange: dateUtils.getProgressiveDefaultRange(activityChart),
  };
};
