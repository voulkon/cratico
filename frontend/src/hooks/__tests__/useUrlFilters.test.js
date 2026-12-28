import { renderHook, act } from '@testing-library/react';
import { useSearchParams } from 'react-router-dom';
import useUrlFilters from '../useUrlFilters';

jest.mock('react-router-dom', () => ({
  ...jest.requireActual('react-router-dom'),
  useSearchParams: jest.fn(),
}));

beforeEach(() => {
  jest.clearAllMocks();
});

test('updateUrl replaces the history entry by default', () => {
  const setSearchParams = jest.fn();
  useSearchParams.mockReturnValue([new URLSearchParams(), setSearchParams]);

  const { result } = renderHook(() => useUrlFilters({ sortBy: 'amount_desc' }));

  act(() => {
    result.current.updateUrl({ sortBy: 'recent' });
  });

  expect(setSearchParams).toHaveBeenCalledTimes(1);
  const [params, options] = setSearchParams.mock.calls[0];
  expect(params).toBeInstanceOf(URLSearchParams);
  expect(options).toEqual({ replace: true });
});

test('updateUrl can push a history entry when explicitly requested', () => {
  const setSearchParams = jest.fn();
  useSearchParams.mockReturnValue([new URLSearchParams(), setSearchParams]);

  const { result } = renderHook(() => useUrlFilters());

  act(() => {
    result.current.updateUrl({ sortBy: 'recent' }, { replace: false });
  });

  expect(setSearchParams).toHaveBeenCalledWith(expect.any(URLSearchParams), { replace: false });
});
