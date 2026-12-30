import { createDynamicDateRangeUtils, resolveInitialDateRange } from '../dateUtils';

const dateRangePayload = {
  has_data: true,
  date_range: { earliest: '2024-01-15', latest: '2026-09-28', span_days: 987 },
  activity_chart: {
    granularity: 'month',
    stats: { max_amount: 7 },
    data: [
      { period: '2025-09-01', count: 0, amount: 0 },
      { period: '2026-08-01', count: 0, amount: 0 },
      { period: '2026-09-01', count: 7, amount: 7 },
    ],
  },
};

const dateUtils = createDynamicDateRangeUtils(dateRangePayload);

const shortRangePayload = {
  has_data: true,
  date_range: { earliest: '2026-12-24', latest: '2026-12-30', span_days: 6 },
  activity_chart: {
    granularity: 'day',
    stats: { max_amount: 702324.19 },
    data: [
      { period: '2026-12-24', count: 1, amount: 0 },
      { period: '2026-12-27', count: 1, amount: 3000 },
      { period: '2026-12-28', count: 20, amount: 702324.19 },
      { period: '2026-12-29', count: 25, amount: 0 },
      { period: '2026-12-30', count: 1, amount: 365611.2 },
    ],
  },
};

const shortDateUtils = createDynamicDateRangeUtils(shortRangePayload);

describe('resolveInitialDateRange', () => {
  test('uses the URL window verbatim when it is inside the data span', () => {
    const { timeRange } = resolveInitialDateRange(
      dateUtils,
      '2025-09-29',
      '2026-09-28'
    );

    expect(timeRange).toEqual({
      startDate: '2025-09-29',
      endDate: '2026-09-28',
    });
  });

  test('clamps the window to the exact data days when it reaches before the span', () => {
    const { timeRange } = resolveInitialDateRange(
      dateUtils,
      '2023-01-01',
      '2026-09-28'
    );

    expect(timeRange).toEqual({
      startDate: '2024-01-15',
      endDate: '2026-09-28',
    });
  });

  test('clamps an end date that reaches past the data span', () => {
    const { timeRange } = resolveInitialDateRange(
      dateUtils,
      '2026-09-01',
      '2030-01-01'
    );

    expect(timeRange).toEqual({
      startDate: '2026-09-01',
      endDate: '2026-09-28',
    });
  });

  test('falls back to the progressive default when the URL has no window', () => {
    const { timeRange } = resolveInitialDateRange(
      dateUtils,
      undefined,
      undefined,
      dateRangePayload.activity_chart
    );

    expect(timeRange).toEqual({
      startDate: '2026-09-01',
      endDate: '2026-09-28',
    });
  });

  test('ignores malformed URL dates and falls back to the default', () => {
    const { timeRange } = resolveInitialDateRange(
      dateUtils,
      'not-a-date',
      'also-bad',
      dateRangePayload.activity_chart
    );

    expect(timeRange).toEqual({
      startDate: '2026-09-01',
      endDate: '2026-09-28',
    });
  });

  test('normalises a reversed URL window', () => {
    const { timeRange } = resolveInitialDateRange(
      dateUtils,
      '2026-09-28',
      '2025-09-29'
    );

    expect(timeRange).toEqual({
      startDate: '2025-09-29',
      endDate: '2026-09-28',
    });
  });

  test('clamps a month-wide URL window to a short day-granularity span', () => {
    const { timeRange } = resolveInitialDateRange(
      shortDateUtils,
      '2026-12-01',
      '2026-12-31'
    );

    expect(timeRange).toEqual({
      startDate: '2026-12-24',
      endDate: '2026-12-30',
    });
  });

  test('uses day buckets for the progressive default on a short span', () => {
    const { timeRange } = resolveInitialDateRange(
      shortDateUtils,
      undefined,
      undefined,
      shortRangePayload.activity_chart
    );

    expect(timeRange).toEqual({
      startDate: '2026-12-29',
      endDate: '2026-12-30',
    });
  });
});
