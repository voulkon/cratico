import {
  DEFAULT_OPERATIONAL_DAY_START_HOUR,
  fromLocalISODate,
  operationalAnchor,
  startOfLocalDay,
  subtractCalendarMonths,
  subtractCalendarYears,
  toLocalISODate,
} from '../dateUtils';

describe('toLocalISODate / fromLocalISODate', () => {
  it('round-trips a local date', () => {
    const date = new Date(2026, 2, 15);
    expect(toLocalISODate(date)).toBe('2026-03-15');
    expect(toLocalISODate(fromLocalISODate('2026-03-15'))).toBe('2026-03-15');
  });

  it('rejects malformed and impossible dates', () => {
    expect(fromLocalISODate('')).toBeNull();
    expect(fromLocalISODate(null)).toBeNull();
    expect(fromLocalISODate('15/03/2026')).toBeNull();
    expect(fromLocalISODate('2026-13-01')).toBeNull();
    expect(fromLocalISODate('2026-02-31')).toBeNull();
  });
});

describe('startOfLocalDay', () => {
  it('drops the time-of-day part', () => {
    const start = startOfLocalDay(new Date(2026, 2, 15, 23, 59, 59));
    expect(start.getFullYear()).toBe(2026);
    expect(start.getMonth()).toBe(2);
    expect(start.getDate()).toBe(15);
    expect(start.getHours()).toBe(0);
  });
});

describe('operationalAnchor', () => {
  it('defaults to a 06:00 day start', () => {
    expect(DEFAULT_OPERATIONAL_DAY_START_HOUR).toBe(6);
  });

  it('is the local calendar day after the day-start hour', () => {
    expect(toLocalISODate(operationalAnchor(new Date(2026, 2, 15, 12, 0, 0)))).toBe('2026-03-15');
    expect(toLocalISODate(operationalAnchor(new Date(2026, 2, 15, 6, 0, 0)))).toBe('2026-03-15');
  });

  it('stays on the previous calendar day before the day-start hour', () => {
    expect(toLocalISODate(operationalAnchor(new Date(2026, 2, 15, 0, 30, 0)))).toBe('2026-03-14');
    expect(toLocalISODate(operationalAnchor(new Date(2026, 2, 15, 5, 59, 59)))).toBe('2026-03-14');
  });

  it('honours a custom day-start hour', () => {
    expect(toLocalISODate(operationalAnchor(new Date(2026, 2, 15, 4, 0, 0), 3))).toBe('2026-03-15');
    expect(toLocalISODate(operationalAnchor(new Date(2026, 2, 15, 2, 59, 0), 3))).toBe('2026-03-14');
  });
});

describe('subtractCalendarMonths', () => {
  it('clamps at month end (31 Mar - 1 month → 28 Feb)', () => {
    expect(toLocalISODate(subtractCalendarMonths(new Date(2026, 2, 31), 1))).toBe('2026-02-28');
  });

  it('crosses the year boundary', () => {
    expect(toLocalISODate(subtractCalendarMonths(new Date(2026, 0, 31), 1))).toBe('2025-12-31');
  });
});

describe('subtractCalendarYears', () => {
  it('clamps leap day (29 Feb 2024 - 1 year → 28 Feb 2023)', () => {
    expect(toLocalISODate(subtractCalendarYears(new Date(2024, 1, 29), 1))).toBe('2023-02-28');
  });

  it('keeps the same date in a common year', () => {
    expect(toLocalISODate(subtractCalendarYears(new Date(2026, 2, 15), 1))).toBe('2025-03-15');
  });
});
