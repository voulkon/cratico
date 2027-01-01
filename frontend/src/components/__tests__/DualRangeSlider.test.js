import React from 'react';
import { fireEvent, render } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import DualRangeSlider from '../DualRangeSlider';

const SHORT_ACTIVITY = {
  granularity: 'day',
  stats: { max_amount: 702324.19, max_count: 25 },
  data: [
    { period: '2026-12-24', count: 1, amount: 0 },
    { period: '2026-12-27', count: 1, amount: 3000 },
    { period: '2026-12-28', count: 20, amount: 702324.19 },
    { period: '2026-12-29', count: 25, amount: 0 },
    { period: '2026-12-30', count: 1, amount: 365611.2 },
  ],
};

const MULTI_YEAR_ACTIVITY = {
  granularity: 'year',
  stats: { max_amount: 10 },
  data: [
    { period: '2016', count: 1, amount: 3 },
    { period: '2020', count: 2, amount: 6 },
    { period: '2024', count: 3, amount: 10 },
    { period: '2025', count: 2, amount: 5 },
  ],
};

const renderSlider = (props = {}) => {
  const onChange = props.onChange || jest.fn();
  const utils = render(
    <TranslationProvider>
      <DualRangeSlider
        label="Time range"
        minDate="2026-12-24"
        maxDate="2026-12-30"
        startDate="2026-12-24"
        endDate="2026-12-30"
        activityData={SHORT_ACTIVITY}
        onChange={onChange}
        {...props}
      />
    </TranslationProvider>,
  );
  return { ...utils, onChange };
};

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe('DualRangeSlider', () => {
  test('shows the full short range at both edges and hides zoom controls', () => {
    const { getByRole, getByText, queryByText } = renderSlider();
    const start = getByRole('slider', { name: 'Start date' });
    const end = getByRole('slider', { name: 'End date' });

    expect(start).toHaveAttribute('aria-valuetext', '24 Dec 2026');
    expect(end).toHaveAttribute('aria-valuetext', '30 Dec 2026');
    expect(getByText('24 \u2013 30 Dec 2026 · 7 days')).toBeInTheDocument();
    expect(queryByText('Focus selection')).toBeNull();
  });

  test('moves each handle with the keyboard and emits ISO dates', () => {
    const { getByRole, onChange } = renderSlider();
    const start = getByRole('slider', { name: 'Start date' });
    const end = getByRole('slider', { name: 'End date' });

    fireEvent.keyDown(start, { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith('2026-12-25', '2026-12-30');
    expect(start).toHaveAttribute('aria-valuetext', '25 Dec 2026');

    fireEvent.keyDown(end, { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith('2026-12-25', '2026-12-29');
    expect(end).toHaveAttribute('aria-valuetext', '29 Dec 2026');
  });

  test('supports Shift+Arrow for a one-week step', () => {
    const { getByRole, onChange } = renderSlider({
      minDate: '2026-01-01',
      maxDate: '2026-12-31',
      startDate: '2026-06-01',
      endDate: '2026-06-30',
      activityData: null,
    });
    const start = getByRole('slider', { name: 'Start date' });

    fireEvent.keyDown(start, { key: 'ArrowRight', shiftKey: true });
    expect(onChange).toHaveBeenLastCalledWith('2026-06-08', '2026-06-30');
  });

  test('renders a single-day selection without errors', () => {
    const { getByRole, getByText } = renderSlider({
      startDate: '2026-12-28',
      endDate: '2026-12-28',
    });

    expect(getByRole('slider', { name: 'Start date' })).toHaveAttribute(
      'aria-valuetext',
      '28 Dec 2026',
    );
    expect(getByRole('slider', { name: 'End date' })).toHaveAttribute(
      'aria-valuetext',
      '28 Dec 2026',
    );
    expect(getByText('28 Dec 2026 · 1 day')).toBeInTheDocument();
  });

  test('renders joined split handles when the selection is narrower than a handle', () => {
    jest.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      left: 0,
      top: 0,
      right: 100,
      bottom: 78,
      width: 100,
      height: 78,
      x: 0,
      y: 0,
      toJSON: () => {},
    });
    const { getByRole } = renderSlider({
      startDate: '2026-12-28',
      endDate: '2026-12-28',
    });
    const start = getByRole('slider', { name: 'Start date' });
    const end = getByRole('slider', { name: 'End date' });

    expect(start).toHaveClass('is-joined');
    expect(end).toHaveClass('is-joined');
    const startLeft = parseFloat(start.style.left);
    const endLeft = parseFloat(end.style.left);
    expect(endLeft - startLeft).toBe(26);
  });

  test('moves the nearest handle on a plot click', () => {
    jest.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      left: 0,
      top: 0,
      right: 200,
      bottom: 78,
      width: 200,
      height: 78,
      x: 0,
      y: 0,
      toJSON: () => {},
    });
    const { container, onChange } = renderSlider();
    const plot = container.querySelector('.slider-plot');

    fireEvent.click(plot, { clientX: 120 });
    expect(onChange).toHaveBeenLastCalledWith('2026-12-24', '2026-12-28');
  });

  test('zooms on the selection and resets to the full range', () => {
    const { getByRole, queryByText } = renderSlider({
      minDate: '2016-01-15',
      maxDate: '2026-11-30',
      startDate: '2024-01-01',
      endDate: '2026-11-30',
      activityData: MULTI_YEAR_ACTIVITY,
    });

    const focusButton = getByRole('button', { name: 'Focus selection' });
    const zoomOutButton = getByRole('button', { name: 'Zoom out' });
    const showAllButton = getByRole('button', { name: 'Show all' });

    expect(zoomOutButton).toBeDisabled();
    expect(showAllButton).toBeDisabled();

    fireEvent.click(focusButton);
    expect(zoomOutButton).not.toBeDisabled();
    expect(showAllButton).not.toBeDisabled();
    expect(queryByText(/^Viewing:/)).not.toBeNull();

    fireEvent.click(showAllButton);
    expect(zoomOutButton).toBeDisabled();
    expect(showAllButton).toBeDisabled();
    expect(queryByText(/^Viewing:/)).toBeNull();
  });

  test('overview renders the payment series by amount when provided', () => {
    const { container } = renderSlider({
      minDate: '2016-01-15',
      maxDate: '2026-11-30',
      startDate: '2024-01-01',
      endDate: '2026-11-30',
      activityData: MULTI_YEAR_ACTIVITY,
      paymentsData: {
        granularity: 'year',
        stats: { max_amount: 100 },
        data: [
          { period: '2020', count: 500, amount: 1 },
          { period: '2024', count: 1, amount: 100 },
        ],
      },
    });

    const mainBars = container.querySelectorAll('.activity-chart--main rect');
    const overviewBars = container.querySelectorAll('.activity-chart--overview rect');

    expect(mainBars).toHaveLength(4);
    expect(overviewBars).toHaveLength(2);
    expect(Array.from(overviewBars).map((bar) => bar.getAttribute('height'))).toEqual([
      '6',
      '100',
    ]);
  });

  test('overview falls back to the activity series without payment data', () => {
    const { container } = renderSlider({
      minDate: '2016-01-15',
      maxDate: '2026-11-30',
      startDate: '2024-01-01',
      endDate: '2026-11-30',
      activityData: MULTI_YEAR_ACTIVITY,
    });

    expect(container.querySelectorAll('.activity-chart--main rect')).toHaveLength(4);
    expect(container.querySelectorAll('.activity-chart--overview rect')).toHaveLength(4);
  });
});
