/**
 * Tests for the anchored date-range context.
 *
 * The backend's data day starts at the operational day-start hour (06:00
 * Athens by default), so the 'today' preset resolves to the active data day:
 * before 06:00 that is still yesterday's calendar date.  Week/month/year end
 * at the anchor to match the backend's warmed windows.
 */
import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import apiClient from '../../api/client';
import { toLocalISODate } from '../../utils/dateUtils';
import {
  DateRangeProvider,
  useDateRange,
  calculateDateRange,
  validPeriods,
} from '../DateRangeContext';

jest.mock('../../api/client', () => ({
  get: jest.fn(),
}));

// Fixed local time so the local-date formatting is deterministic.
const FIXED_NOW = new Date(2026, 2, 15, 12, 0, 0); // Sun 15 Mar 2026, local

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(FIXED_NOW);
  apiClient.get.mockReset();
  apiClient.get.mockRejectedValue(new Error('offline'));
});

afterEach(() => {
  jest.useRealTimers();
});

const iso = (d) => toLocalISODate(d);

describe('validPeriods', () => {
  it("includes 'today' alongside the existing presets", () => {
    expect(validPeriods).toContain('today');
    expect(validPeriods).toEqual(
      expect.arrayContaining(['today', 'yesterday', 'week', 'month', 'year', 'custom'])
    );
  });
});

describe('calculateDateRange', () => {
  it("resolves 'today' to (anchor, anchor)", () => {
    const today = iso(FIXED_NOW);
    expect(calculateDateRange('today')).toEqual({
      start_date: today,
      end_date: today,
    });
  });

  it("resolves 'yesterday' to the day before the anchor", () => {
    const yesterday = iso(new Date(2026, 2, 14));
    expect(calculateDateRange('yesterday')).toEqual({
      start_date: yesterday,
      end_date: yesterday,
    });
  });

  it("resolves 'week' to (anchor - 7d, anchor)", () => {
    expect(calculateDateRange('week')).toEqual({
      start_date: iso(new Date(2026, 2, 8)),
      end_date: iso(new Date(2026, 2, 15)),
    });
  });

  it("resolves 'month' to (anchor - 1 calendar month, anchor)", () => {
    expect(calculateDateRange('month')).toEqual({
      start_date: iso(new Date(2026, 1, 15)),
      end_date: iso(new Date(2026, 2, 15)),
    });
  });

  it("resolves 'year' to (anchor - 1 calendar year, anchor)", () => {
    expect(calculateDateRange('year')).toEqual({
      start_date: iso(new Date(2025, 2, 15)),
      end_date: iso(new Date(2026, 2, 15)),
    });
  });

  it('uses the anchor passed as an ISO string', () => {
    expect(calculateDateRange('today', '2026-12-31')).toEqual({
      start_date: '2026-12-31',
      end_date: '2026-12-31',
    });
  });

  it('clamps the month start at month end (31 Mar → 28 Feb)', () => {
    expect(calculateDateRange('month', '2026-03-31').start_date).toBe('2026-02-28');
  });

  it('clamps the year start on leap day (29 Feb 2024 → 28 Feb 2023)', () => {
    expect(calculateDateRange('year', '2024-02-29').start_date).toBe('2023-02-28');
  });

  it("returns null for 'custom' (set manually)", () => {
    expect(calculateDateRange('custom')).toBeNull();
  });
});

describe('DateRangeProvider', () => {
  const Probe = () => {
    const { period, dateRange, isToday, anchorDate, showingPreviousDay } = useDateRange();
    return (
      <div>
        <span data-testid="period">{period}</span>
        <span data-testid="range">
          {dateRange ? `${dateRange.start_date}|${dateRange.end_date}` : 'none'}
        </span>
        <span data-testid="is-today">{String(isToday)}</span>
        <span data-testid="anchor">{anchorDate}</span>
        <span data-testid="previous">{String(showingPreviousDay)}</span>
      </div>
    );
  };

  const renderWithPeriod = (entry) =>
    render(
      <MemoryRouter initialEntries={[entry]}>
        <DateRangeProvider>
          <Probe />
        </DateRangeProvider>
      </MemoryRouter>
    );

  it("accepts 'today' from the URL and exposes the (anchor, anchor) range", () => {
    renderWithPeriod('/?period=today');
    const today = iso(FIXED_NOW);
    expect(screen.getByTestId('period')).toHaveTextContent('today');
    expect(screen.getByTestId('range')).toHaveTextContent(`${today}|${today}`);
    expect(screen.getByTestId('is-today')).toHaveTextContent('true');
    expect(screen.getByTestId('anchor')).toHaveTextContent(today);
    expect(screen.getByTestId('previous')).toHaveTextContent('false');
  });

  it("keeps 'today' on the previous day before the day-start hour", () => {
    jest.setSystemTime(new Date(2026, 2, 15, 1, 30, 0));
    renderWithPeriod('/?period=today');
    expect(screen.getByTestId('range')).toHaveTextContent('2026-03-14|2026-03-14');
    expect(screen.getByTestId('anchor')).toHaveTextContent('2026-03-14');
    expect(screen.getByTestId('previous')).toHaveTextContent('true');
  });

  it('uses the server anchor date when the endpoint answers', async () => {
    jest.setSystemTime(new Date(2027, 0, 1, 0, 30, 0)); // 00:30 local, 1 Jan
    apiClient.get.mockResolvedValue({
      data: {
        anchor_date: '2026-12-31',
        day_start_hour: 6,
        latest_publish_date: '2026-12-31',
        anchor_has_data: true,
        generated_at: '2027-01-01T00:10:00+02:00',
      },
    });

    await act(async () => {
      renderWithPeriod('/?period=today');
    });

    await waitFor(() => {
      expect(screen.getByTestId('anchor')).toHaveTextContent('2026-12-31');
    });
    expect(screen.getByTestId('range')).toHaveTextContent('2026-12-31|2026-12-31');
    expect(screen.getByTestId('previous')).toHaveTextContent('true');
  });
});
