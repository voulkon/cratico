import { useState, useCallback, useRef } from 'react';
import { getBookmarks, getFolders } from '../api/bookmarks';

/**
 * Shared data loading for the library sidebar and library page.
 * `loadData` fetches folders and all bookmarks together.
 * `loadBookmarks` fetches bookmarks with filters instead of touching folders.
 */
export default function useLibraryData({ onBookmarksLoaded } = {}) {
  const [folders, setFolders] = useState([]);
  const [bookmarks, setBookmarks] = useState([]);
  const [isLoading, setIsLoading] = useState(true);

  const onBookmarksLoadedRef = useRef(onBookmarksLoaded);
  onBookmarksLoadedRef.current = onBookmarksLoaded;

  const loadData = useCallback(async () => {
    setIsLoading(true);
    try {
      const [foldersData, bookmarksData] = await Promise.all([
        getFolders(),
        getBookmarks(),
      ]);
      setFolders(foldersData);
      setBookmarks(bookmarksData);
      onBookmarksLoadedRef.current?.(bookmarksData.length);
    } catch (error) {
      console.error('Failed to load data:', error);
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadBookmarks = useCallback(async (params = {}, transform) => {
    try {
      const data = await getBookmarks(params);
      setBookmarks(transform ? transform(data) : data);
    } catch (error) {
      console.error('Failed to load bookmarks:', error);
    }
  }, []);

  const loadFolders = useCallback(async () => {
    try {
      const foldersData = await getFolders();
      setFolders(foldersData);
    } catch (error) {
      console.error('Failed to load folders:', error);
    }
  }, []);

  return { folders, bookmarks, isLoading, loadData, loadBookmarks, loadFolders };
}
