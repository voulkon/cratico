const DAY_MS = 86400000;
const MONTHS_SHORT = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
];
const DAY_STEPS = [1, 2, 3, 5, 7, 10, 14];
const WEEK_STEPS = [1, 2, 3, 4, 6, 8, 12];
const MONTH_STEPS = [1, 2, 3, 6, 12, 24, 60, 120, 240, 600, 1200, 2400, 6000];

const clamp = (value, min, max) => Math.min(Math.max(value, min), Math.max(min, max));

const pickStep = (rawStep, options) => (
  options.find((step) => step >= rawStep) || options[options.length - 1]
);

export const dayNumberFromParts = (year, month, day) => (
  Math.floor(Date.UTC(year, month, day) / DAY_MS)
);

export const partsFromDayNumber = (dayNumber) => {
  const date = new Date(dayNumber * DAY_MS);
  return {
    year: date.getUTCFullYear(),
    month: date.getUTCMonth(),
    day: date.getUTCDate(),
  };
};

export const parseLocalISODate = (iso) => {
  if (typeof iso !== 'string') return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso.trim());
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]) - 1;
  const day = Number(match[3]);
  const date = new Date(year, month, day);
  if (
    date.getFullYear() !== year
    || date.getMonth() !== month
    || date.getDate() !== day
  ) {
    return null;
  }
  return date;
};

export const dayNumberFromISO = (iso) => {
  const date = parseLocalISODate(iso);
  if (!date) return null;
  return dayNumberFromParts(date.getFullYear(), date.getMonth(), date.getDate());
};

export const dayNumberFromDate = (date) => {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return null;
  return dayNumberFromParts(date.getFullYear(), date.getMonth(), date.getDate());
};

export const isoFromDayNumber = (dayNumber) => {
  const { year, month, day } = partsFromDayNumber(dayNumber);
  return `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
};

export const formatDayNumber = (dayNumber, style = 'day') => {
  const { year, month, day } = partsFromDayNumber(dayNumber);
  const monthShort = MONTHS_SHORT[month];
  switch (style) {
    case 'day':
      return `${day} ${monthShort}`;
    case 'dayYear':
      return `${day} ${monthShort} ${year}`;
    case 'month':
      return `${monthShort} ${year}`;
    case 'year':
      return String(year);
    default:
      return isoFromDayNumber(dayNumber);
  }
};

export const formatRangeDays = (startDay, endDay) => {
  if (startDay === endDay) {
    return formatDayNumber(startDay, 'dayYear');
  }
  const a = partsFromDayNumber(startDay);
  const b = partsFromDayNumber(endDay);
  if (a.year === b.year && a.month === b.month) {
    return `${a.day} \u2013 ${b.day} ${MONTHS_SHORT[b.month]} ${b.year}`;
  }
  if (a.year === b.year) {
    return `${a.day} ${MONTHS_SHORT[a.month]} \u2013 ${b.day} ${MONTHS_SHORT[b.month]} ${b.year}`;
  }
  return `${a.day} ${MONTHS_SHORT[a.month]} ${a.year} \u2013 ${b.day} ${MONTHS_SHORT[b.month]} ${b.year}`;
};

export const formatValueForSpan = (dayNumber, viewSpanDays) => {
  if (viewSpanDays <= 60) return formatDayNumber(dayNumber, 'dayYear');
  if (viewSpanDays <= 730) return formatDayNumber(dayNumber, 'month');
  return formatDayNumber(dayNumber, 'year');
};

export const parsePeriodToRange = (period, granularity) => {
  if (period == null) return null;
  const raw = String(period).trim();
  if (!raw) return null;

  if (/^\d{4}$/.test(raw)) {
    const year = Number(raw);
    return {
      startDay: dayNumberFromParts(year, 0, 1),
      endDay: dayNumberFromParts(year + 1, 0, 1),
      label: String(year),
    };
  }

  const monthOnly = /^(\d{4})-(\d{2})$/.exec(raw);
  if (monthOnly) {
    const year = Number(monthOnly[1]);
    const month = Number(monthOnly[2]) - 1;
    const startDay = dayNumberFromParts(year, month, 1);
    return {
      startDay,
      endDay: dayNumberFromParts(year, month + 1, 1),
      label: formatDayNumber(startDay, 'month'),
    };
  }

  const fullMatch = /^(\d{4})-(\d{2})-(\d{2})/.exec(raw);
  if (!fullMatch) return null;
  const year = Number(fullMatch[1]);
  const month = Number(fullMatch[2]) - 1;
  const day = Number(fullMatch[3]);
  const effectiveGranularity = granularity || 'day';

  if (effectiveGranularity === 'month') {
    const startDay = dayNumberFromParts(year, month, 1);
    return {
      startDay,
      endDay: dayNumberFromParts(year, month + 1, 1),
      label: formatDayNumber(startDay, 'month'),
    };
  }

  const startDay = dayNumberFromParts(year, month, day);
  return {
    startDay,
    endDay: startDay + 1,
    label: formatDayNumber(startDay, 'dayYear'),
  };
};

export const buildActivityBuckets = (activityData, rangeStartDay, rangeEndDay) => {
  const data = activityData?.data || [];
  if (!data.length) return { buckets: [], maxAmount: 0, maxCount: 0 };
  const granularity = activityData?.granularity;

  const buckets = [];
  for (const item of data) {
    const range = parsePeriodToRange(item.period ?? item.month, granularity);
    if (!range) continue;
    const start = Math.max(range.startDay, rangeStartDay);
    const end = Math.min(range.endDay, rangeEndDay);
    if (end <= start) continue;
    buckets.push({
      startOffset: start - rangeStartDay,
      endOffset: end - rangeStartDay,
      count: Number(item.count) || 0,
      amount: Number(item.amount) || 0,
      label: range.label,
    });
  }
  buckets.sort((a, b) => a.startOffset - b.startOffset);

  const maxAmount = Math.max(
    Number(activityData?.stats?.max_amount) || 0,
    ...buckets.map((bucket) => bucket.amount),
  );
  const maxCount = Math.max(
    Number(activityData?.stats?.max_count) || 0,
    ...buckets.map((bucket) => bucket.count),
  );
  return { buckets, maxAmount, maxCount };
};

export const getActivityBounds = (activityData) => {
  const data = activityData?.data || [];
  const granularity = activityData?.granularity;
  let earliestDay = null;
  let latestDay = null;
  for (const item of data) {
    const range = parsePeriodToRange(item.period ?? item.month, granularity);
    if (!range) continue;
    const bucketEnd = range.endDay - 1;
    earliestDay = earliestDay == null ? range.startDay : Math.min(earliestDay, range.startDay);
    latestDay = latestDay == null ? bucketEnd : Math.max(latestDay, bucketEnd);
  }
  if (earliestDay == null || latestDay == null) return null;
  return {
    earliest: isoFromDayNumber(earliestDay),
    latest: isoFromDayNumber(latestDay),
    span_days: latestDay - earliestDay,
  };
};

const resolveMaxTicks = (widthPx) => {
  if (!Number.isFinite(widthPx) || widthPx <= 0) return 4;
  return clamp(Math.floor(widthPx / 90), 2, 6);
};

export const buildTicks = (viewStartDay, viewEndDay, widthPx) => {
  const span = viewEndDay - viewStartDay;
  if (span <= 0) return [];
  const maxTicks = resolveMaxTicks(widthPx);
  const ticks = [];

  if (span <= 21) {
    const rawStep = Math.max(1, Math.ceil(span / (maxTicks + 1)));
    const step = pickStep(rawStep, DAY_STEPS);
    for (let day = viewStartDay + step; day < viewEndDay; day += step) {
      ticks.push({ day, label: formatDayNumber(day, 'day') });
    }
    return ticks;
  }

  if (span <= 120) {
    const rawWeeks = Math.max(1, Math.ceil(span / 7 / (maxTicks + 1)));
    const stepWeeks = pickStep(rawWeeks, WEEK_STEPS);
    const weekday = ((viewStartDay % 7) + 7) % 7;
    let delta = (4 - weekday + 7) % 7;
    if (delta === 0) delta = 7;
    for (let day = viewStartDay + delta; day < viewEndDay; day += stepWeeks * 7) {
      ticks.push({ day, label: formatDayNumber(day, 'day') });
    }
    return ticks;
  }

  const monthsTotal = span / 30.4375;
  const rawMonths = Math.max(1, Math.ceil(monthsTotal / (maxTicks + 1)));
  const stepMonths = pickStep(rawMonths, MONTH_STEPS);

  if (stepMonths >= 12 && stepMonths % 12 === 0) {
    const stepYears = stepMonths / 12;
    const startParts = partsFromDayNumber(viewStartDay);
    let year = Math.ceil((startParts.year + 1) / stepYears) * stepYears;
    for (;; year += stepYears) {
      const day = dayNumberFromParts(year, 0, 1);
      if (day >= viewEndDay) break;
      ticks.push({ day, label: String(year) });
    }
    return ticks;
  }

  const startParts = partsFromDayNumber(viewStartDay);
  const startMonthIndex = startParts.year * 12 + startParts.month;
  for (
    let monthIndex = Math.ceil((startMonthIndex + 1) / stepMonths) * stepMonths;
    ;
    monthIndex += stepMonths
  ) {
    const year = Math.floor(monthIndex / 12);
    const month = monthIndex % 12;
    const day = dayNumberFromParts(year, month, 1);
    if (day >= viewEndDay) break;
    ticks.push({ day, label: formatDayNumber(day, 'month') });
  }
  return ticks;
};
