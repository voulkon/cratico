import { useState, useRef, useEffect, useCallback } from 'react';
import {
  toggleBookmarkPublic as apiToggleBookmarkPublic,
  toggleFolderPublic as apiToggleFolderPublic,
} from '../api/bookmarks';

export function buildShareUrl(type, slug) {
  return `${window.location.origin}/share/${type}/${slug}`;
}

export async function copyShareUrl(url) {
  try {
    await navigator.clipboard.writeText(url);
  } catch {
    const input = document.createElement('input');
    input.value = url;
    document.body.appendChild(input);
    input.select();
    document.execCommand('copy');
    document.body.removeChild(input);
  }
}

/**
 * Shared share-link state and handlers for bookmarks and folders.
 * Callbacks receive the affected bookmark or folder after the server updates.
 */
export default function useShareLinks({ onBookmarksChange, onFoldersChange } = {}) {
  const [shareFeedback, setShareFeedback] = useState(null);
  const timeoutRef = useRef(null);
  const callbacksRef = useRef({ onBookmarksChange, onFoldersChange });
  callbacksRef.current = { onBookmarksChange, onFoldersChange };

  useEffect(() => {
    if (shareFeedback) {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      timeoutRef.current = setTimeout(() => setShareFeedback(null), 3000);
    }
    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
    };
  }, [shareFeedback]);

  const copyBookmarkLink = useCallback(async (bookmark, e) => {
    e?.stopPropagation();
    try {
      if (bookmark.is_public) {
        const url = buildShareUrl('bookmark', bookmark.public_slug);
        await copyShareUrl(url);
        setShareFeedback({ id: bookmark.id, type: 'bookmark', slug: bookmark.public_slug });
      } else {
        setShareFeedback({ id: bookmark.id, type: 'bookmark', notShared: true });
      }
    } catch (error) {
      console.error('Failed to copy bookmark URL:', error);
    }
  }, []);

  const copyFolderLink = useCallback(async (folder, e) => {
    e?.stopPropagation();
    try {
      if (folder.is_public) {
        const url = buildShareUrl('folder', folder.public_slug);
        await copyShareUrl(url);
        setShareFeedback({ id: folder.id, type: 'folder', slug: folder.public_slug });
      } else {
        setShareFeedback({ id: folder.id, type: 'folder', notShared: true });
      }
    } catch (error) {
      console.error('Failed to copy folder URL:', error);
    }
  }, []);

  const toggleBookmarkPublicState = useCallback(async (bookmark, e) => {
    e?.stopPropagation();
    try {
      await apiToggleBookmarkPublic(bookmark.id, !bookmark.is_public);
      setShareFeedback(null);
      callbacksRef.current.onBookmarksChange?.(bookmark);
    } catch (error) {
      console.error('Failed to toggle bookmark public:', error);
    }
  }, []);

  const toggleFolderPublicState = useCallback(async (folder, e) => {
    e?.stopPropagation();
    try {
      await apiToggleFolderPublic(folder.id, !folder.is_public);
      setShareFeedback(null);
      callbacksRef.current.onFoldersChange?.(folder);
    } catch (error) {
      console.error('Failed to toggle folder public:', error);
    }
  }, []);

  const unshareBookmark = useCallback(async (bookmark, e) => {
    e?.stopPropagation();
    try {
      await apiToggleBookmarkPublic(bookmark.id, false);
      setShareFeedback(null);
      callbacksRef.current.onBookmarksChange?.(bookmark);
    } catch (error) {
      console.error('Failed to unshare bookmark:', error);
    }
  }, []);

  const unshareFolder = useCallback(async (folder, e) => {
    e?.stopPropagation();
    try {
      await apiToggleFolderPublic(folder.id, false);
      setShareFeedback(null);
      callbacksRef.current.onFoldersChange?.(folder);
    } catch (error) {
      console.error('Failed to unshare folder:', error);
    }
  }, []);

  return {
    shareFeedback,
    setShareFeedback,
    copyBookmarkLink,
    copyFolderLink,
    toggleBookmarkPublicState,
    toggleFolderPublicState,
    unshareBookmark,
    unshareFolder,
  };
}
