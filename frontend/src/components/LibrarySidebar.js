import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { updateBookmark, deleteBookmark, reorderBookmarks } from '../api/bookmarks';
import { useTranslation } from '../contexts/TranslationContext';
import { useAuth } from '../contexts/AuthContext';
import useLibrarySidebarResize from '../hooks/useLibrarySidebarResize';
import useFolderModal from '../hooks/useFolderModal';
import useLibraryData from '../hooks/useLibraryData';
import useShareLinks from '../hooks/useShareLinks';
import FolderModal from './FolderModal';
import { useTour, useAutoTour } from '../tour/TourContext';
import './LibrarySidebar.css';
import {
  LibraryIconInSidebar,
  LibraryFavoriteInSidebar,
  LibraryTimerInSidebar,
  NotebookPenIcon,
  TrashIcon,
  PencilIcon,
  XIcon,
  EyeIcon,
  FolderOpenIcon,
  ChevronRight,
  ChevronDown,
  GripVertical,
  FolderPlusIcon,
  GlobeIcon,
  GlobeLockIcon,
  CopyIcon,
  Share2Icon,
  ClipboardListIcon,
  InfoIcon,
} from './Icons.js';

/**
 * Library Sidebar - Tree-style bookmark manager (like browser bookmarks)
 * Folders expand/collapse in place. Bookmarks can be dragged into folders.
 */
export default function LibrarySidebar({ isOpen, onClose, onBookmarkCountChange }) {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { isSignedIn, isLoaded } = useAuth();
  const { replayTour } = useTour();
  useAutoTour('library', isOpen);

  // Custom hooks
  const { folders, bookmarks, isLoading, loadData } = useLibraryData({
    onBookmarksLoaded: onBookmarkCountChange,
  });
  const { sidebarRef, resizeHandleRef, isResizing, handleResizeStart } = useLibrarySidebarResize();
  const {
    showFolderModal,
    editingFolder,
    folderFormData,
    openFolderModal,
    closeFolderModal,
    updateFormField,
    saveFolder,
    handleDeleteFolder: deleteFolderAndRefresh,
  } = useFolderModal({ onFolderChange: loadData });
  const {
    shareFeedback,
    copyBookmarkLink,
    copyFolderLink,
    toggleBookmarkPublicState,
    toggleFolderPublicState,
    unshareBookmark,
    unshareFolder,
  } = useShareLinks({ onBookmarksChange: loadData, onFoldersChange: loadData });

  // State
  const [expandedFolders, setExpandedFolders] = useState(new Set());
  const [viewMode, setViewMode] = useState('all'); // 'all', 'favorites', 'recent'
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedBookmark, setExpandedBookmark] = useState(null);
  const [dragOverFolderId, setDragOverFolderId] = useState(null); // which folder is being hovered during drag
  const [dragOverBookmark, setDragOverBookmark] = useState(null); // { id, position, containerFolderId } while dragging over a bookmark
  const [draggingBookmarkId, setDraggingBookmarkId] = useState(null);
  const [editingTitleId, setEditingTitleId] = useState(null); // which bookmark's title is being edited inline
  const [titleDraft, setTitleDraft] = useState(''); // draft value for inline title edit
  const notesDraftRef = useRef({});
  const titleInputRef = useRef(null); // ref to the inline title input

  useEffect(() => {
    if (isOpen && isLoaded && isSignedIn) {
      loadData();
    }
    // eslint-disable-next-line no-restricted-syntax
  }, [isOpen, isSignedIn, isLoaded, loadData]);

  // ── Filtering & grouping ──────────────────────────────────────────

  const filteredBookmarks = bookmarks.filter(b => {
    if (viewMode === 'favorites' && !b.is_favorite) return false;
    if (searchQuery === '') return true;
    const q = searchQuery.toLowerCase();
    return (
      b.title.toLowerCase().includes(q) ||
      b.notes?.toLowerCase().includes(q)
    );
  });

  if (viewMode === 'recent') {
    filteredBookmarks.sort(
      (a, b) => new Date(b.last_visited || b.updated_at) - new Date(a.last_visited || a.updated_at)
    );
  }

  // Group into: root bookmarks + bookmarks per folder
  const treeData = React.useMemo(() => {
    const rootBookmarks = [];
    const folderMap = new Map();
    folders.forEach(f => folderMap.set(f.id, { folder: f, bookmarks: [] }));

    filteredBookmarks.forEach(b => {
      if (b.folder_id && folderMap.has(b.folder_id)) {
        folderMap.get(b.folder_id).bookmarks.push(b);
      } else {
        rootBookmarks.push(b);
      }
    });

    return { rootBookmarks, folderMap };
  }, [filteredBookmarks, folders]);

  // ── Drag & Drop ───────────────────────────────────────────────────

  const handleDragStart = useCallback((bookmark, e) => {
    e.dataTransfer.setData('text/plain', bookmark.id.toString());
    e.dataTransfer.effectAllowed = 'move';
    setDragOverBookmark(null);
    setDraggingBookmarkId(bookmark.id);
  }, []);

  const handleDragEnd = useCallback(() => {
    setDraggingBookmarkId(null);
    setDragOverFolderId(null);
    setDragOverBookmark(null);
  }, []);

  const handleDragOverFolder = useCallback((folderId, e) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    setDragOverBookmark(null);
    setDragOverFolderId(folderId);
  }, []);

  const handleDragLeaveFolder = useCallback((folderId, e) => {
    if (e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) return;
    setDragOverFolderId(prev => prev === folderId ? null : prev);
  }, []);

  const handleDropOnFolder = useCallback((folderId, e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragOverFolderId(null);
    setDragOverBookmark(null);
    setDraggingBookmarkId(null);

    const bookmarkId = parseInt(e.dataTransfer.getData('text/plain'), 10);
    if (!bookmarkId) return;

    const targetFolderId = folderId === '__root__' ? null : folderId;

    updateBookmark(bookmarkId, { folder_id: targetFolderId })
      .then(() => {
        // Auto-expand the target folder so the user sees the result
        if (targetFolderId) {
          setExpandedFolders(prev => new Set([...prev, targetFolderId]));
        }
        loadData();
      })
      .catch(console.error);
  }, [loadData]);

  const handleDragOverBookmark = useCallback((bookmarkId, containerFolderId, e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    if (draggingBookmarkId === bookmarkId) {
      setDragOverBookmark(null);
      return;
    }
    const rect = e.currentTarget.getBoundingClientRect();
    const position = e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
    setDragOverFolderId(null);
    setDragOverBookmark(prev => (
      prev &&
      prev.id === bookmarkId &&
      prev.position === position &&
      prev.containerFolderId === containerFolderId
        ? prev
        : { id: bookmarkId, position, containerFolderId }
    ));
  }, [draggingBookmarkId]);

  const handleDragLeaveBookmark = useCallback((bookmarkId, e) => {
    if (e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) return;
    setDragOverBookmark(prev => (prev && prev.id === bookmarkId ? null : prev));
  }, []);

  const moveBookmark = useCallback((sourceId, targetBookmarkId, targetFolderId, position) => {
    const targetIds = bookmarks
      .filter(b => b.id !== sourceId)
      .filter(b => (
        targetFolderId == null ? b.folder_id == null : b.folder_id === targetFolderId
      ))
      .map(b => b.id);

    const targetIndex = targetIds.indexOf(targetBookmarkId);
    if (targetIndex === -1) return;

    targetIds.splice(position === 'before' ? targetIndex : targetIndex + 1, 0, sourceId);

    reorderBookmarks(targetFolderId, targetIds)
      .then(() => {
        if (targetFolderId) {
          setExpandedFolders(prev => new Set([...prev, targetFolderId]));
        }
        loadData();
      })
      .catch(console.error);
  }, [bookmarks, loadData]);

  const handleDropOnBookmark = useCallback((targetBookmark, targetFolderId, e) => {
    e.preventDefault();
    e.stopPropagation();
    const rect = e.currentTarget.getBoundingClientRect();
    const position = e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
    const sourceId = draggingBookmarkId || parseInt(e.dataTransfer.getData('text/plain'), 10);

    setDragOverFolderId(null);
    setDragOverBookmark(null);
    setDraggingBookmarkId(null);

    if (!sourceId || sourceId === targetBookmark.id) return;
    moveBookmark(sourceId, targetBookmark.id, targetFolderId, position);
  }, [draggingBookmarkId, moveBookmark]);

  // ── Folder toggle ─────────────────────────────────────────────────

  const toggleFolder = useCallback((folderId) => {
    setExpandedFolders(prev => {
      const next = new Set(prev);
      if (next.has(folderId)) next.delete(folderId);
      else next.add(folderId);
      return next;
    });
  }, []);

  // ── Bookmark actions ──────────────────────────────────────────────

  function handleBookmarkClick(bookmark) {
    navigate(bookmark.url);
    onClose();
  }

  function handleStartNotesEdit(bookmark, e) {
    e.stopPropagation();
    if (expandedBookmark && expandedBookmark !== bookmark.id && notesDraftRef.current[expandedBookmark] !== undefined) {
      const prevId = expandedBookmark;
      const draft = notesDraftRef.current[prevId];
      delete notesDraftRef.current[prevId];
      const prevBookmark = bookmarks.find(b => b.id === prevId);
      if (draft !== (prevBookmark?.notes || '')) {
        updateBookmark(prevId, { notes: draft }).then(() => loadData()).catch(console.error);
      }
    }
    notesDraftRef.current[bookmark.id] = bookmark.notes || '';
    setExpandedBookmark(bookmark.id);
  }

  function handleNotesBlur(bookmark) {
    const draft = notesDraftRef.current[bookmark.id];
    delete notesDraftRef.current[bookmark.id];
    if (draft !== undefined && draft !== (bookmark.notes || '')) {
      updateBookmark(bookmark.id, { notes: draft }).then(() => loadData()).catch(console.error);
    }
    setExpandedBookmark(prev => (prev === bookmark.id ? null : prev));
  }

  async function handleToggleFavorite(bookmark, e) {
    e.stopPropagation();
    try {
      await updateBookmark(bookmark.id, { is_favorite: !bookmark.is_favorite });
      loadData();
    } catch (error) {
      console.error('Failed to toggle favorite:', error);
    }
  }

  // ── Inline title rename ───────────────────────────────────────────

  function startTitleEdit(bookmark, e) {
    e.stopPropagation();
    // flush any pending notes draft first
    if (expandedBookmark && notesDraftRef.current[expandedBookmark] !== undefined) {
      const draft = notesDraftRef.current[expandedBookmark];
      delete notesDraftRef.current[expandedBookmark];
      updateBookmark(expandedBookmark, { notes: draft }).then(() => loadData()).catch(console.error);
      setExpandedBookmark(null);
    }
    setTitleDraft(bookmark.title);
    setEditingTitleId(bookmark.id);
    // focus the input after render
    requestAnimationFrame(() => {
      titleInputRef.current?.focus();
      titleInputRef.current?.select();
    });
  }

  function commitTitleEdit(bookmarkId) {
    const bookmark = bookmarks.find(b => b.id === bookmarkId);
    if (titleDraft.trim() !== '' && titleDraft.trim() !== bookmark?.title) {
      updateBookmark(bookmarkId, { title: titleDraft.trim() })
        .then(() => loadData())
        .catch(console.error);
    }
    setEditingTitleId(null);
    setTitleDraft('');
  }

  function cancelTitleEdit() {
    setEditingTitleId(null);
    setTitleDraft('');
  }

  function handleTitleKeyDown(bookmarkId, e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      commitTitleEdit(bookmarkId);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cancelTitleEdit();
    }
  }

  async function handleDeleteBookmark(bookmarkId, e) {
    e.stopPropagation();
    if (!window.confirm(t('library.deleteBookmarkConfirm'))) return;
    try {
      await deleteBookmark(bookmarkId);
      loadData();
    } catch (error) {
      console.error('Failed to delete bookmark:', error);
    }
  }

  async function handleDeleteFolder(folderId, e) {
    e.stopPropagation();
    if (!window.confirm(t('library.deleteFolderConfirm'))) return;
    try {
      await deleteFolderAndRefresh(folderId);
    } catch (error) {
      console.error('Failed to delete folder:', error);
    }
  }

  // ── Render a single bookmark row ──────────────────────────────────

  function renderBookmarkRow(bookmark, containerFolderId = null) {
    const isEditingNotes = expandedBookmark === bookmark.id;
    const isDragging = draggingBookmarkId === bookmark.id;
    const isInFolder = containerFolderId != null;
    const dropPosition =
      dragOverBookmark && dragOverBookmark.id === bookmark.id
        ? dragOverBookmark.position
        : null;

    return (
      <div
        key={bookmark.id}
        className={`library-bookmark-item-wrapper ${dropPosition ? `drop-${dropPosition}` : ''}`}
        onDragOver={(e) => handleDragOverBookmark(bookmark.id, containerFolderId, e)}
        onDragLeave={(e) => handleDragLeaveBookmark(bookmark.id, e)}
        onDrop={(e) => handleDropOnBookmark(bookmark, containerFolderId, e)}
      >
        <div
          className={`library-bookmark-item ${isEditingNotes ? 'expanded' : ''} ${isDragging ? 'dragging' : ''} ${isInFolder ? 'indented' : ''}`}
          onClick={() => handleBookmarkClick(bookmark)}
          draggable
          onDragStart={(e) => handleDragStart(bookmark, e)}
          onDragEnd={handleDragEnd}
        >
          {/* Full-height grip area on the left */}
          <div
            className="bookmark-grip-column"
            onClick={(e) => e.stopPropagation()}
            title={t('library.dragToReorder')}
          >
            <span className="bookmark-drag-handle">
              <GripVertical size={14} />
            </span>
          </div>

          <div className="bookmark-body">
            <div className="bookmark-content">
              {editingTitleId === bookmark.id ? (
                <input
                  ref={titleInputRef}
                  className="bookmark-title-input"
                  value={titleDraft}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  onBlur={() => commitTitleEdit(bookmark.id)}
                  onKeyDown={(e) => handleTitleKeyDown(bookmark.id, e)}
                  onClick={(e) => e.stopPropagation()}
                />
              ) : (
                <div
                  className="bookmark-title editable"
                  onClick={(e) => startTitleEdit(bookmark, e)}
                  title={`${bookmark.title} — ${t('library.clickToRename')}`}
                >
                  {bookmark.title}
                </div>
              )}
              <div className="bookmark-url">{bookmark.url}</div>
              <div className="bookmark-meta">
                {bookmark.folder_name && (
                  <span className="bookmark-folder"><FolderOpenIcon size={12} /> {bookmark.folder_name}</span>
                )}
                {bookmark.visit_count > 0 && (
                  <span className="bookmark-visits"><EyeIcon size={12} /> {bookmark.visit_count}</span>
                )}
              </div>
            </div>

          {/* Action row: all actions uniform and spread evenly */}
          <div className="bookmark-actions-row" onClick={(e) => e.stopPropagation()}>
            <div className="bookmark-actions-group">
              <button
                className={`bookmark-favorite-btn ${bookmark.is_favorite ? 'active' : ''}`}
                onClick={(e) => handleToggleFavorite(bookmark, e)}
                title={bookmark.is_favorite ? t('library.unfavorite') : t('library.favorite')}
              >
                <LibraryFavoriteInSidebar
                  size={16}
                  fill={bookmark.is_favorite ? 'currentColor' : 'none'}
                />
              </button>

              <button
                className={`bookmark-globe-toggle-btn ${bookmark.is_public ? 'public' : 'private'}`}
                onClick={(e) => toggleBookmarkPublicState(bookmark, e)}
                title={bookmark.is_public ? t('library.makePrivate') : t('library.makePublic')}
              >
                {bookmark.is_public ? <GlobeIcon size={16} /> : <GlobeLockIcon size={16} />}
              </button>

              <button
                className="bookmark-share-btn"
                onClick={(e) => copyBookmarkLink(bookmark, e)}
                title={t('library.copyLink')}
              >
                <Share2Icon size={16} />
              </button>

              <button
                className="bookmark-delete-btn"
                onClick={(e) => handleDeleteBookmark(bookmark.id, e)}
                title={t('library.delete')}
              >
                <XIcon size={16} />
              </button>
            </div>
          </div>

          {/* Notes: separate horizontal area under the main body and actions */}
          <div className={`bookmark-notes-area ${isEditingNotes ? 'editing' : ''}`} onClick={(e) => e.stopPropagation()}>
            {isEditingNotes ? (
              <>
                <div className="notes-header">
                  <span className="notes-label">
                    <NotebookPenIcon size={14} /> {t('library.notes')}
                  </span>
                </div>
                <textarea
                  className="notes-textarea"
                  defaultValue={bookmark.notes || ''}
                  onChange={(e) => {
                    notesDraftRef.current[bookmark.id] = e.target.value;
                  }}
                  onBlur={() => handleNotesBlur(bookmark)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') {
                      e.preventDefault();
                      e.currentTarget.blur();
                    }
                  }}
                  placeholder={t('library.notesPlaceholder')}
                  autoFocus
                />
              </>
            ) : (
              <button
                type="button"
                className="bookmark-notes-trigger"
                onClick={(e) => handleStartNotesEdit(bookmark, e)}
                title={t('library.notes')}
              >
                <span className="notes-label">
                  <NotebookPenIcon size={14} /> {t('library.notes')}
                </span>
                <span className={`bookmark-notes-preview ${bookmark.notes ? '' : 'empty'}`}>
                  {bookmark.notes || t('library.notesPlaceholder')}
                </span>
              </button>
            )}
          </div>
          </div>
        </div>

        {/* Share feedback */}
        {shareFeedback?.type === 'bookmark' && shareFeedback.id === bookmark.id && (
          <div className={`share-feedback-toast ${shareFeedback.notShared ? 'not-shared' : ''}`}>
            {shareFeedback.notShared ? (
              <span>{t('library.notShared')}</span>
            ) : (
              <>
                <CopyIcon size={12} />
                <span>{t('library.linkCopied')}</span>
                <button
                  className="share-feedback-unshare"
                  onClick={(e) => unshareBookmark(bookmark, e)}
                >
                  {t('library.unshare')}
                </button>
              </>
            )}
          </div>
        )}
      </div>
    );
  }

  // ── Render a folder node ──────────────────────────────────────────

  function renderFolderNode(folder, bookmarksInFolder) {
    const isExpanded = expandedFolders.has(folder.id);
    const isDragOver = dragOverFolderId === folder.id;
    const isDropCandidate = draggingBookmarkId !== null;

    return (
      <div
        key={folder.id}
        className={`library-folder-tree-node ${isDragOver ? 'drag-over' : ''} ${isDropCandidate ? 'drop-candidate' : ''}`}
        onDragOver={(e) => handleDragOverFolder(folder.id, e)}
        onDragLeave={(e) => handleDragLeaveFolder(folder.id, e)}
        onDrop={(e) => handleDropOnFolder(folder.id, e)}
      >
        {/* Folder header – expandable */}
        <div
          className="library-folder-tree-header"
          onClick={() => toggleFolder(folder.id)}
        >
          {/* Expand/collapse chevron */}
          <span className="folder-chevron">
            {isExpanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          </span>

          {/* Icon */}
          <span className="folder-icon">{folder.icon || <FolderOpenIcon size={16} />}</span>

          {/* Name */}
          <span className="folder-name">{folder.name}</span>

          {/* Count badge */}
          <span className="folder-count">{bookmarksInFolder.length}</span>

          {/* Public/Private toggle – always visible globe */}
          <button
            className={`folder-globe-toggle-btn ${folder.is_public ? 'public' : 'private'}`}
            onClick={(e) => toggleFolderPublicState(folder, e)}
            title={folder.is_public ? t('library.makePrivate') : t('library.makePublic')}
          >
            {folder.is_public ? <GlobeIcon size={14} /> : <GlobeLockIcon size={14} />}
          </button>

          {/* Share – always visible; copies URL when public, informs when private */}
          <button
            className="folder-share-btn"
            onClick={(e) => copyFolderLink(folder, e)}
            title={t('library.copyLink')}
          >
            <Share2Icon size={12} />
          </button>

          {/* Actions (visible on hover) */}
          <div className="folder-actions" onClick={(e) => e.stopPropagation()}>
            <button
              className="folder-action-btn"
              onClick={(e) => {
                e.stopPropagation();
                openFolderModal(folder);
              }}
              title={t('library.edit')}
            >
              <PencilIcon size={14} />
            </button>
            <button
              className="folder-action-btn"
              onClick={(e) => handleDeleteFolder(folder.id, e)}
              title={t('library.delete')}
            >
              <TrashIcon size={14} />
            </button>
          </div>
        </div>

        {/* Share feedback: visible even when the folder is collapsed */}
        {shareFeedback?.type === 'folder' && shareFeedback.id === folder.id && (
          <div className={`share-feedback-toast folder-feedback ${shareFeedback.notShared ? 'not-shared' : ''}`}>
            {shareFeedback.notShared ? (
              <span>{t('library.notShared')}</span>
            ) : (
              <>
                <CopyIcon size={12} />
                <span>{t('library.linkCopied')}</span>
                <button
                  className="share-feedback-unshare"
                  onClick={(e) => unshareFolder(folder, e)}
                >
                  {t('library.unshare')}
                </button>
              </>
            )}
          </div>
        )}

        {/* Folder's bookmarks – shown when expanded */}
        {isExpanded && (
          <div className="library-folder-children">
            {bookmarksInFolder.length === 0 ? (
              <div className="library-folder-empty">
                {t('library.dropBookmarksHere')}
              </div>
            ) : (
              bookmarksInFolder.map(b => renderBookmarkRow(b, folder.id))
            )}
          </div>
        )}
      </div>
    );
  }

  // ── Main render ───────────────────────────────────────────────────

  if (!isOpen) return null;

  const { rootBookmarks, folderMap } = treeData;
  const totalVisible = filteredBookmarks.length;

  return (
    <>
      {/* Sidebar */}
      <div ref={sidebarRef} className={`library-sidebar ${isOpen ? 'open' : ''}`}>
        {/* Resize Handle */}
        <div
          ref={resizeHandleRef}
          className={`library-sidebar-resize-handle ${isResizing ? 'resizing' : ''}`}
          onMouseDown={handleResizeStart}
        />

        {/* Header */}
        <div className="library-header">
          <h2 className="library-title">
            <span className="library-title-icon"><ClipboardListIcon /></span>
            {t('library.myLibrary')}
          </h2>
          <div className="library-header-actions">
            <button
              type="button"
              className="library-help"
              onClick={() => replayTour('library')}
              title={t('tour.replay')}
              aria-label={t('tour.replay')}
            >
              <InfoIcon size={18} />
            </button>
            <button className="library-close" onClick={onClose} title={t('library.close')}>
              ✕
            </button>
          </div>
        </div>

        {/* View Mode Tabs */}
        <div className="library-tabs" data-tour="library-tabs">
          {['all', 'favorites', 'recent'].map(mode => (
            <button
              key={mode}
              className={`library-tab ${viewMode === mode ? 'active' : ''}`}
              onClick={() => setViewMode(mode)}
            >
              {mode === 'all' && <><LibraryIconInSidebar /> {t('library.all')}</>}
              {mode === 'favorites' && <><LibraryFavoriteInSidebar /> {t('library.favorites')}</>}
              {mode === 'recent' && <><LibraryTimerInSidebar /> {t('library.recent')}</>}
            </button>
          ))}
        </div>

        {/* Search */}
        <div className="library-search" data-tour="library-search">
          <input
            type="text"
            placeholder={t('library.searchPlaceholder')}
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="library-search-input"
          />
        </div>

        {/* Tree: Root bookmarks (drop zone for removing from folders) */}
        <div className="library-tree-scroll">
          {/* Folders section first, collapsed by default */}
          <div className="library-section-header library-folders-header" data-tour="library-folders">
            <span className="library-section-title">{t('library.folders')}</span>
            <button className="library-btn-sm" onClick={() => openFolderModal()} title={t('library.newFolder')}>
              <FolderPlusIcon size={18} />
            </button>
          </div>

          {/* Folder tree nodes */}
          {Array.from(folderMap.values()).map(({ folder, bookmarks: folderBookmarks }) =>
            renderFolderNode(folder, folderBookmarks)
          )}

          {/* Root bookmarks section */}
          <div
            className={`library-root-section ${dragOverFolderId === '__root__' ? 'drag-over-root' : ''} ${draggingBookmarkId ? 'drop-candidate' : ''}`}
            onDragOver={(e) => handleDragOverFolder('__root__', e)}
            onDragLeave={(e) => handleDragLeaveFolder('__root__', e)}
            onDrop={(e) => handleDropOnFolder('__root__', e)}
          >
            <div className="library-section-header">
              <span className="library-section-title">
                {t('library.bookmarks')}
                <span className="bookmark-count"> ({rootBookmarks.length})</span>
              </span>
            </div>

            {rootBookmarks.map(b => renderBookmarkRow(b, null))}
          </div>

          {/* Loading / Empty state */}
          {isLoading && (
            <div className="library-loading">{t('common.loading')}</div>
          )}
          {!isLoading && totalVisible === 0 && folders.length === 0 && (
            <div className="library-empty">
              <div className="empty-icon"><LibraryIconInSidebar size={48} /></div>
              <div className="empty-text">
                {searchQuery ? t('library.noMatchesFound') : t('library.noBookmarksYet')}
              </div>
              <div className="empty-hint">
                {t('library.useStarButton')}
              </div>
            </div>
          )}
        </div>

        {/* Full Library Link */}
        <div className="library-footer" data-tour="library-footer">
          <button
            className="library-full-link"
            onClick={() => {
              navigate('/library');
              onClose();
            }}
          >
            {t('library.openFullLibrary')}
          </button>
        </div>
      </div>

      {showFolderModal && (
        <FolderModal
          editingFolder={editingFolder}
          formData={folderFormData}
          onFieldChange={updateFormField}
          onSave={saveFolder}
          onClose={closeFolderModal}
        />
      )}
    </>
  );
}
