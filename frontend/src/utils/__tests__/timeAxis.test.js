import {
  buildActivityBuckets,
  buildTicks,
  dayNumberFromISO,
  formatRangeDays,
  formatValueForSpan,
  getActivityBounds,
  isoFromDayNumber,
  parsePeriodToRange,
} from '../timeAxis';

const day = (iso) => dayNumberFromISO(iso);

describe('timeAxis formatting', () => {
  test('formats a single day', () => {
    expect(formatRangeDays(day('2026-12-28'), day('2026-12-28'))).toBe('28 Dec 2026');
  });

  test('formats a range inside one month', () => {
    expect(formatRangeDays(day('2026-12-24'), day('2026-12-30'))).toBe('24 \u2013 30 Dec 2026');
  });

  test('formats a range across months in one year', () => {
    expect(formatRangeDays(day('2026-11-28'), day('2026-12-03'))).toBe('28 Nov \u2013 3 Dec 2026');
  });

  test('formats a range across years', () => {
    expect(formatRangeDays(day('2025-12-28'), day('2026-01-03'))).toBe('28 Dec 2025 \u2013 3 Jan 2026');
  });

  test('changes value formatting with the visible span', () => {
    const value = day('2026-12-28');
    expect(formatValueForSpan(value, 7)).toBe('28 Dec 2026');
    expect(formatValueForSpan(value, 200)).toBe('Dec 2026');
    expect(formatValueForSpan(value, 2000)).toBe('2026');
  });
});

describe('parsePeriodToRange', () => {
  test('parses a day period', () => {
    const range = parsePeriodToRange('2026-12-24', 'day');
    expect(range.endDay - range.startDay).toBe(1);
    expect(range.label).toBe('24 Dec 2026');
  });

  test('parses a month period as a full month', () => {
    const range = parsePeriodToRange('2026-12-01', 'month');
    expect(isoFromDayNumber(range.startDay)).toBe('2026-12-01');
    expect(isoFromDayNumber(range.endDay)).toBe('2027-01-01');
    expect(range.label).toBe('Dec 2026');
  });

  test('parses a year period as a full year', () => {
    const range = parsePeriodToRange('2026', 'year');
    expect(isoFromDayNumber(range.startDay)).toBe('2026-01-01');
    expect(isoFromDayNumber(range.endDay)).toBe('2027-01-01');
    expect(range.label).toBe('2026');
  });
});

describe('buildActivityBuckets', () => {
  const shortActivity = {
    granularity: 'day',
    stats: { max_amount: 702324.19, max_count: 25 },
    data: [
      { period: '2026-12-24', count: 1, amount: 0 },
      { period: '2026-12-27', count: 1, amount: 3000 },
      { period: '2026-12-28', count: 20, amount: 702324.19 },
      { period: '2026-12-29', count: 25, amount: 0 },
      { period: '2026-12-30', count: 1, amount: 365611.2 },
      { period: '2027-01-02', count: 9, amount: 10 },
    ],
  };

  test('places day buckets at their true offsets and drops buckets outside the range', () => {
    const minDay = day('2026-12-24');
    const maxDay = day('2026-12-30');
    const { buckets, maxAmount, maxCount } = buildActivityBuckets(
      shortActivity,
      minDay,
      maxDay + 1,
    );

    expect(buckets.map((bucket) => [bucket.startOffset, bucket.endOffset])).toEqual([
      [0, 1],
      [3, 4],
      [4, 5],
      [5, 6],
      [6, 7],
    ]);
    expect(buckets.map((bucket) => bucket.count)).toEqual([1, 1, 20, 25, 1]);
    expect(maxAmount).toBeCloseTo(702324.19);
    expect(maxCount).toBe(25);
  });

  test('clips a month bucket that starts before the range', () => {
    const activity = {
      granularity: 'month',
      stats: { max_amount: 50 },
      data: [{ period: '2026-12-01', count: 5, amount: 50 }],
    };
    const { buckets } = buildActivityBuckets(
      activity,
      day('2026-12-24'),
      day('2026-12-30') + 1,
    );

    expect(buckets).toHaveLength(1);
    expect(buckets[0].startOffset).toBe(0);
    expect(buckets[0].endOffset).toBe(7);
  });

  test('gets bounds from activity periods', () => {
    expect(getActivityBounds(shortActivity)).toEqual({
      earliest: '2026-12-24',
      latest: '2027-01-02',
      span_days: 9,
    });
  });
});

describe('buildTicks', () => {
  test('places interior day ticks for a 7-day view', () => {
    const ticks = buildTicks(day('2026-12-24'), day('2026-12-31'), 480);
    expect(ticks.map((tick) => tick.label)).toEqual(['26 Dec', '28 Dec', '30 Dec']);
  });

  test('places year ticks for a 10-year view', () => {
    const ticks = buildTicks(day('2016-01-15'), day('2026-12-01'), 600);
    expect(ticks.map((tick) => tick.label)).toEqual(['2018', '2020', '2022', '2024', '2026']);
  });

  test('places month ticks for a 6-month view', () => {
    const ticks = buildTicks(day('2026-01-01'), day('2026-07-01'), 600);
    expect(ticks.map((tick) => tick.label)).toEqual([
      'Feb 2026',
      'Mar 2026',
      'Apr 2026',
      'May 2026',
      'Jun 2026',
    ]);
  });

  test('returns no ticks for a 1-day view', () => {
    expect(buildTicks(day('2026-12-24'), day('2026-12-25'), 480)).toEqual([]);
  });
});
