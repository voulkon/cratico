import { renderHook, act } from '@testing-library/react';
import useLibraryData from '../useLibraryData';
import * as api from '../../api/bookmarks';

jest.mock('../../api/bookmarks');

const folders = [{ id: 1, name: 'Research' }];
const bookmarks = [{ id: 10, title: 'Alpha' }, { id: 11, title: 'Beta' }];

beforeEach(() => {
  jest.clearAllMocks();
  api.getFolders.mockResolvedValue(folders);
  api.getBookmarks.mockResolvedValue(bookmarks);
});

describe('useLibraryData', () => {
  test('starts loading and populates folders and bookmarks', async () => {
    const onBookmarksLoaded = jest.fn();
    const { result } = renderHook(() => useLibraryData({ onBookmarksLoaded }));

    expect(result.current.isLoading).toBe(true);

    await act(async () => {
      await result.current.loadData();
    });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.folders).toEqual(folders);
    expect(result.current.bookmarks).toEqual(bookmarks);
    expect(onBookmarksLoaded).toHaveBeenCalledWith(2);
  });

  test('keeps existing data and stops loading when fetching fails', async () => {
    const consoleSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
    api.getFolders.mockResolvedValue(folders);
    api.getBookmarks.mockResolvedValue(bookmarks);
    const { result } = renderHook(() => useLibraryData());

    await act(async () => {
      await result.current.loadData();
    });

    api.getBookmarks.mockRejectedValue(new Error('boom'));
    await act(async () => {
      await result.current.loadData();
    });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.folders).toEqual(folders);
    expect(result.current.bookmarks).toEqual(bookmarks);
    expect(consoleSpy).toHaveBeenCalled();
    consoleSpy.mockRestore();
  });

  test('loadBookmarks passes filters and applies a transform', async () => {
    const { result } = renderHook(() => useLibraryData());

    await act(async () => {
      await result.current.loadBookmarks({ folder: 1 }, (data) => [...data].reverse());
    });

    expect(api.getBookmarks).toHaveBeenCalledWith({ folder: 1 });
    expect(result.current.bookmarks).toEqual([...bookmarks].reverse());
  });
});
