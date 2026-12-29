import { renderHook, act } from '@testing-library/react';
import useShareLinks, { buildShareUrl, copyShareUrl } from '../useShareLinks';
import * as api from '../../api/bookmarks';

jest.mock('../../api/bookmarks');

const writeText = jest.fn().mockResolvedValue();

const publicBookmark = { id: 10, is_public: true, public_slug: 'bm-slug' };
const privateBookmark = { id: 11, is_public: false, public_slug: null };
const publicFolder = { id: 20, is_public: true, public_slug: 'fd-slug' };
const privateFolder = { id: 21, is_public: false, public_slug: null };

beforeEach(() => {
  jest.clearAllMocks();
  jest.useRealTimers();
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });
  api.toggleBookmarkPublic.mockResolvedValue({});
  api.toggleFolderPublic.mockResolvedValue({});
});

describe('useShareLinks copy behavior', () => {
  test('copies a public bookmark link and sets feedback', async () => {
    const { result } = renderHook(() => useShareLinks());

    await act(async () => {
      await result.current.copyBookmarkLink(publicBookmark);
    });

    expect(writeText).toHaveBeenCalledWith(
      `${window.location.origin}/share/bookmark/bm-slug`
    );
    expect(result.current.shareFeedback).toEqual({
      id: 10,
      type: 'bookmark',
      slug: 'bm-slug',
    });
  });

  test('marks a private bookmark as not shared', async () => {
    const { result } = renderHook(() => useShareLinks());

    await act(async () => {
      await result.current.copyBookmarkLink(privateBookmark);
    });

    expect(writeText).not.toHaveBeenCalled();
    expect(result.current.shareFeedback).toEqual({
      id: 11,
      type: 'bookmark',
      notShared: true,
    });
  });

  test('copies a public folder link and marks a private folder as not shared', async () => {
    const { result } = renderHook(() => useShareLinks());

    await act(async () => {
      await result.current.copyFolderLink(publicFolder);
    });
    expect(writeText).toHaveBeenCalledWith(
      `${window.location.origin}/share/folder/fd-slug`
    );
    expect(result.current.shareFeedback).toEqual({
      id: 20,
      type: 'folder',
      slug: 'fd-slug',
    });

    await act(async () => {
      await result.current.copyFolderLink(privateFolder);
    });
    expect(result.current.shareFeedback).toEqual({
      id: 21,
      type: 'folder',
      notShared: true,
    });
  });

  test('clears feedback after three seconds', async () => {
    jest.useFakeTimers();
    const { result } = renderHook(() => useShareLinks());

    await act(async () => {
      await result.current.copyBookmarkLink(privateBookmark);
    });
    expect(result.current.shareFeedback).not.toBeNull();

    act(() => {
      jest.advanceTimersByTime(3000);
    });
    expect(result.current.shareFeedback).toBeNull();
    jest.useRealTimers();
  });

  test('falls back to execCommand when the clipboard API fails', async () => {
    writeText.mockRejectedValueOnce(new Error('denied'));
    document.execCommand = jest.fn(() => true);
    const url = buildShareUrl('bookmark', 'slug');

    await copyShareUrl(url);

    expect(document.execCommand).toHaveBeenCalledWith('copy');
  });
});

describe('useShareLinks public toggles and unshare', () => {
  test('toggles bookmark public state and notifies the bookmark callback', async () => {
    const onBookmarksChange = jest.fn();
    const { result } = renderHook(() => useShareLinks({ onBookmarksChange }));

    await act(async () => {
      await result.current.toggleBookmarkPublicState(privateBookmark);
    });

    expect(api.toggleBookmarkPublic).toHaveBeenCalledWith(11, true);
    expect(onBookmarksChange).toHaveBeenCalledWith(privateBookmark);
    expect(result.current.shareFeedback).toBeNull();
  });

  test('toggles folder public state and notifies the folder callback', async () => {
    const onFoldersChange = jest.fn();
    const { result } = renderHook(() => useShareLinks({ onFoldersChange }));

    await act(async () => {
      await result.current.toggleFolderPublicState(privateFolder);
    });

    expect(api.toggleFolderPublic).toHaveBeenCalledWith(21, true);
    expect(onFoldersChange).toHaveBeenCalledWith(privateFolder);
  });

  test('unshares bookmarks and folders', async () => {
    const onBookmarksChange = jest.fn();
    const onFoldersChange = jest.fn();
    const { result } = renderHook(() =>
      useShareLinks({ onBookmarksChange, onFoldersChange })
    );

    await act(async () => {
      await result.current.unshareBookmark(publicBookmark);
    });
    expect(api.toggleBookmarkPublic).toHaveBeenCalledWith(10, false);
    expect(onBookmarksChange).toHaveBeenCalledWith(publicBookmark);

    await act(async () => {
      await result.current.unshareFolder(publicFolder);
    });
    expect(api.toggleFolderPublic).toHaveBeenCalledWith(20, false);
    expect(onFoldersChange).toHaveBeenCalledWith(publicFolder);
  });
});
