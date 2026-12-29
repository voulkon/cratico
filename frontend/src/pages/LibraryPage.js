import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Folder,
  Star,
  BookOpen,
  Clock,
  Edit2,
  Trash2,
  FileText,
  X,
  Eye,
  ArrowRight,
  Plus,
  Globe,
  GlobeLock,
  GripVertical,
  NotebookPen,
  Share2,
  Copy
} from 'lucide-react';
import { updateBookmark, deleteBookmark, reorderBookmarks } from '../api/bookmarks';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import useLibraryData from '../hooks/useLibraryData';
import useFolderModal from '../hooks/useFolderModal';
import useShareLinks from '../hooks/useShareLinks';
import FolderModal from '../components/FolderModal';
import './LibraryPage.css';

/**
 * Library Page - Full-featured bookmark and folder management
 * Layout: Folders (left) | Bookmarks (center) | Details (right)
 */
export default function LibraryPage() {
  useDocumentTitle('Library');
  const navigate = useNavigate();

  // Data
  const { folders, bookmarks, isLoading, loadData, loadBookmarks, loadFolders } = useLibraryData();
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

  // State
  const [selectedFolder, setSelectedFolder] = useState(null);
  const [selectedBookmark, setSelectedBookmark] = useState(null);
  const [viewMode, setViewMode] = useState('all'); // 'all', 'favorites', 'recent'
  const [expandedBookmark, setExpandedBookmark] = useState(null);
  const [editingTitleId, setEditingTitleId] = useState(null);
  const [titleDraft, setTitleDraft] = useState('');
  const [draggingBookmarkId, setDraggingBookmarkId] = useState(null);
  const [dragOverFolderId, setDragOverFolderId] = useState(null);
  const [dragOverBookmark, setDragOverBookmark] = useState(null);
  const notesDraftRef = useRef({});
  const titleInputRef = useRef(null);

  const refreshBookmarks = useCallback(async () => {
    const params = {};
    if (selectedFolder) {
      params.folder = selectedFolder.id;
    }
    if (viewMode === 'favorites') {
      params.favorites = 'true';
    }
    const sortRecent = viewMode === 'recent'
      ? (data) => [...data].sort(
          (a, b) => new Date(b.last_visited || b.updated_at) - new Date(a.last_visited || a.updated_at)
        )
      : undefined;
    await loadBookmarks(params, sortRecent);
  }, [selectedFolder, viewMode, loadBookmarks]);

  const reloadLibrary = useCallback(async () => {
    await Promise.all([refreshBookmarks(), loadFolders()]);
  }, [refreshBookmarks, loadFolders]);

  const {
    shareFeedback,
    copyBookmarkLink,
    copyFolderLink,
    toggleBookmarkPublicState,
    toggleFolderPublicState,
    unshareBookmark,
    unshareFolder,
  } = useShareLinks({
    onBookmarksChange: (bookmark) => {
      refreshBookmarks();
      setSelectedBookmark((prev) =>
        prev?.id === bookmark.id ? { ...prev, is_public: !bookmark.is_public } : prev
      );
    },
    onFoldersChange: () => {
      loadFolders();
    },
  });

  useEffect(() => {
    loadData();
    // eslint-disable-next-line no-restricted-syntax
  }, [loadData]);

  useEffect(() => {
    refreshBookmarks();
    // eslint-disable-next-line no-restricted-syntax
  }, [refreshBookmarks]);

  function handleFolderClick(folder) {
    setSelectedFolder(folder?.id === selectedFolder?.id ? null : folder);
    setSelectedBookmark(null);
  }

  function handleBookmarkClick(bookmark) {
    setSelectedBookmark(bookmark);
  }

  function handleNavigateToBookmark(bookmark) {
    navigate(bookmark.url);
  }

  async function handleToggleFavorite(bookmark, e) {
    e?.stopPropagation();
    try {
      const nextValue = !bookmark.is_favorite;
      await updateBookmark(bookmark.id, { is_favorite: nextValue });
      refreshBookmarks();
      setSelectedBookmark((prev) =>
        prev?.id === bookmark.id ? { ...prev, is_favorite: nextValue } : prev
      );
    } catch (error) {
      console.error('Failed to toggle favorite:', error);
    }
  }

  async function handleDeleteBookmark(bookmarkId, e) {
    e?.stopPropagation();
    if (!window.confirm('Delete this bookmark?')) return;
    try {
      await deleteBookmark(bookmarkId);
      refreshBookmarks();
      loadFolders();
      if (selectedBookmark?.id === bookmarkId) {
        setSelectedBookmark(null);
      }
    } catch (error) {
      console.error('Failed to delete bookmark:', error);
    }
  }

  async function handleSaveFolder() {
    try {
      await saveFolder();
    } catch (error) {
      alert('Failed to save folder: ' + error.message);
    }
  }

  async function handleDeleteFolder(folderId) {
    if (!window.confirm('Delete this folder? Bookmarks will be moved to root.')) return;
    try {
      await deleteFolderAndRefresh(folderId);
      if (selectedFolder?.id === folderId) {
        setSelectedFolder(null);
      }
    } catch (error) {
      console.error('Failed to delete folder:', error);
    }
  }

  // ── Inline notes editing ──────────────────────────────────────────

  function handleStartNotesEdit(bookmark, e) {
    e.stopPropagation();
    if (expandedBookmark && expandedBookmark !== bookmark.id && notesDraftRef.current[expandedBookmark] !== undefined) {
      const prevId = expandedBookmark;
      const draft = notesDraftRef.current[prevId];
      delete notesDraftRef.current[prevId];
      const prevBookmark = bookmarks.find(b => b.id === prevId);
      if (draft !== (prevBookmark?.notes || '')) {
        updateBookmark(prevId, { notes: draft })
          .then(() => {
            setSelectedBookmark((prev) =>
              prev?.id === prevId ? { ...prev, notes: draft } : prev
            );
            refreshBookmarks();
          })
          .catch(console.error);
      }
    }
    notesDraftRef.current[bookmark.id] = bookmark.notes || '';
    setExpandedBookmark(bookmark.id);
  }

  function handleNotesBlur(bookmark) {
    const draft = notesDraftRef.current[bookmark.id];
    delete notesDraftRef.current[bookmark.id];
    if (draft !== undefined && draft !== (bookmark.notes || '')) {
      updateBookmark(bookmark.id, { notes: draft })
        .then(() => {
          setSelectedBookmark((prev) =>
            prev?.id === bookmark.id ? { ...prev, notes: draft } : prev
          );
          refreshBookmarks();
        })
        .catch(console.error);
    }
    setExpandedBookmark(prev => (prev === bookmark.id ? null : prev));
  }

  // ── Inline title rename ───────────────────────────────────────────

  function startTitleEdit(bookmark, e) {
    e.stopPropagation();
    if (expandedBookmark && notesDraftRef.current[expandedBookmark] !== undefined) {
      const draft = notesDraftRef.current[expandedBookmark];
      delete notesDraftRef.current[expandedBookmark];
      const prevBookmark = bookmarks.find(b => b.id === expandedBookmark);
      if (draft !== (prevBookmark?.notes || '')) {
        updateBookmark(expandedBookmark, { notes: draft })
          .then(() => {
            setSelectedBookmark((prev) =>
              prev?.id === expandedBookmark ? { ...prev, notes: draft } : prev
            );
            refreshBookmarks();
          })
          .catch(console.error);
      }
      setExpandedBookmark(null);
    }
    setTitleDraft(bookmark.title);
    setEditingTitleId(bookmark.id);
    requestAnimationFrame(() => {
      titleInputRef.current?.focus();
      titleInputRef.current?.select();
    });
  }

  function commitTitleEdit(bookmarkId) {
    const bookmark = bookmarks.find(b => b.id === bookmarkId);
    const trimmed = titleDraft.trim();
    if (trimmed !== '' && trimmed !== bookmark?.title) {
      updateBookmark(bookmarkId, { title: trimmed })
        .then(() => {
          setSelectedBookmark((prev) =>
            prev?.id === bookmarkId ? { ...prev, title: trimmed } : prev
          );
          refreshBookmarks();
        })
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
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    setDragOverBookmark(null);
    setDragOverFolderId(folderId);
  }, []);

  const handleDragLeaveFolder = useCallback((folderId, e) => {
    if (e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) return;
    setDragOverFolderId(prev => (prev === folderId ? null : prev));
  }, []);

  const handleDropOnFolder = useCallback((folderId, e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragOverFolderId(null);
    setDragOverBookmark(null);
    setDraggingBookmarkId(null);

    const bookmarkId =
      parseInt(e.dataTransfer.getData('text/plain'), 10) || draggingBookmarkId;
    if (!bookmarkId) return;

    const targetFolderId = folderId === '__root__' ? null : folderId;
    const folderName = targetFolderId
      ? folders.find(f => f.id === targetFolderId)?.name ?? null
      : null;

    updateBookmark(bookmarkId, { folder_id: targetFolderId })
      .then(() => {
        setSelectedBookmark((prev) =>
          prev?.id === bookmarkId
            ? { ...prev, folder_id: targetFolderId, folder_name: folderName }
            : prev
        );
        return reloadLibrary();
      })
      .catch(console.error);
  }, [draggingBookmarkId, folders, reloadLibrary]);

  const handleDragOverBookmark = useCallback((bookmarkId, e) => {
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
    setDragOverBookmark(prev =>
      prev && prev.id === bookmarkId && prev.position === position
        ? prev
        : { id: bookmarkId, position }
    );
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
        setSelectedBookmark((prev) =>
          prev?.id === sourceId ? { ...prev, folder_id: targetFolderId } : prev
        );
        return reloadLibrary();
      })
      .catch(console.error);
  }, [bookmarks, reloadLibrary]);

  const handleDropOnBookmark = useCallback((targetBookmark, e) => {
    e.preventDefault();
    e.stopPropagation();
    const rect = e.currentTarget.getBoundingClientRect();
    const position = e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
    const sourceId =
      draggingBookmarkId || parseInt(e.dataTransfer.getData('text/plain'), 10);

    setDragOverFolderId(null);
    setDragOverBookmark(null);
    setDraggingBookmarkId(null);

    if (!sourceId || sourceId === targetBookmark.id) return;
    moveBookmark(sourceId, targetBookmark.id, targetBookmark.folder_id ?? null, position);
  }, [draggingBookmarkId, moveBookmark]);

  // ── Render a bookmark card ────────────────────────────────────────

  function renderBookmarkCard(bookmark) {
    const isEditingNotes = expandedBookmark === bookmark.id;
    const isDragging = draggingBookmarkId === bookmark.id;
    const dropPosition =
      dragOverBookmark && dragOverBookmark.id === bookmark.id
        ? dragOverBookmark.position
        : null;

    return (
      <div
        key={bookmark.id}
        className={`library-bookmark-card-wrapper ${dropPosition ? `drop-${dropPosition}` : ''}`}
        onDragOver={(e) => handleDragOverBookmark(bookmark.id, e)}
        onDragLeave={(e) => handleDragLeaveBookmark(bookmark.id, e)}
        onDrop={(e) => handleDropOnBookmark(bookmark, e)}
      >
        <div
          onClick={() => handleBookmarkClick(bookmark)}
          className={`library-bookmark-card ${selectedBookmark?.id === bookmark.id ? 'selected' : ''} ${isDragging ? 'dragging' : ''}`}
          draggable
          onDragStart={(e) => handleDragStart(bookmark, e)}
          onDragEnd={handleDragEnd}
        >
          <div className="library-bookmark-card-content">
            <div
              className="library-bookmark-grip"
              onClick={(e) => e.stopPropagation()}
              title="Drag to reorder"
            >
              <GripVertical size={16} />
            </div>

            <div className="library-bookmark-body">
              <div className="library-bookmark-main">
                <div className="library-bookmark-info">
                  {editingTitleId === bookmark.id ? (
                    <input
                      ref={titleInputRef}
                      className="library-bookmark-title-input"
                      value={titleDraft}
                      onChange={(e) => setTitleDraft(e.target.value)}
                      onBlur={() => commitTitleEdit(bookmark.id)}
                      onKeyDown={(e) => handleTitleKeyDown(bookmark.id, e)}
                      onClick={(e) => e.stopPropagation()}
                    />
                  ) : (
                    <div
                      className="library-bookmark-title editable"
                      title={`${bookmark.title} — Click to rename`}
                      onClick={(e) => startTitleEdit(bookmark, e)}
                    >
                      {bookmark.title}
                    </div>
                  )}

                  <div className="library-bookmark-url">
                    {bookmark.url}
                  </div>

                  <div className="library-bookmark-meta">
                    {bookmark.folder_name && (
                      <span className="library-bookmark-meta-item">
                        <Folder size={12} /> {bookmark.folder_name}
                      </span>
                    )}
                    {bookmark.visit_count > 0 && (
                      <span className="library-bookmark-meta-item">
                        <Eye size={12} /> {bookmark.visit_count}
                      </span>
                    )}
                    {bookmark.last_visited && (
                      <span className="library-bookmark-meta-item">
                        Last: {new Date(bookmark.last_visited).toLocaleDateString()}
                      </span>
                    )}
                  </div>
                </div>

                <div className="library-bookmark-actions" onClick={(e) => e.stopPropagation()}>
                  <button
                    onClick={(e) => handleToggleFavorite(bookmark, e)}
                    className={`library-bookmark-favorite-btn ${bookmark.is_favorite ? 'favorited' : ''}`}
                    title={bookmark.is_favorite ? 'Remove from favorites' : 'Add to favorites'}
                  >
                    <Star size={18} fill={bookmark.is_favorite ? 'currentColor' : 'none'} />
                  </button>

                  <button
                    onClick={(e) => toggleBookmarkPublicState(bookmark, e)}
                    className={`bookmark-globe-toggle-btn ${bookmark.is_public ? 'public' : 'private'}`}
                    title={bookmark.is_public ? 'Make private' : 'Make public'}
                  >
                    {bookmark.is_public ? <Globe size={18} /> : <GlobeLock size={18} />}
                  </button>

                  <button
                    onClick={(e) => copyBookmarkLink(bookmark, e)}
                    className={`library-bookmark-share-btn ${bookmark.is_public ? 'shared' : ''}`}
                    title="Copy share link"
                  >
                    <Share2 size={18} />
                  </button>

                  <button
                    onClick={(e) => handleDeleteBookmark(bookmark.id, e)}
                    className="library-bookmark-delete-btn"
                    title="Delete bookmark"
                  >
                    <X size={18} />
                  </button>
                </div>
              </div>

              <div
                className={`library-bookmark-notes-area ${isEditingNotes ? 'editing' : ''}`}
                onClick={(e) => e.stopPropagation()}
              >
                {isEditingNotes ? (
                  <>
                    <div className="library-bookmark-notes-header">
                      <span className="library-bookmark-notes-label">
                        <NotebookPen size={14} /> Notes
                      </span>
                    </div>
                    <textarea
                      className="library-bookmark-notes-textarea"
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
                      placeholder="Add notes about this bookmark..."
                      autoFocus
                    />
                  </>
                ) : (
                  <button
                    type="button"
                    className="library-bookmark-notes-trigger"
                    onClick={(e) => handleStartNotesEdit(bookmark, e)}
                    title="Notes"
                  >
                    <span className="library-bookmark-notes-label">
                      <NotebookPen size={14} /> Notes
                    </span>
                    <span className={`library-bookmark-notes-preview ${bookmark.notes ? '' : 'empty'}`}>
                      {bookmark.notes || 'Add notes about this bookmark...'}
                    </span>
                  </button>
                )}
              </div>

              <div className="library-bookmark-footer" onClick={(e) => e.stopPropagation()}>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    handleNavigateToBookmark(bookmark);
                  }}
                  className="library-bookmark-open-btn"
                >
                  Open <ArrowRight size={14} />
                </button>
              </div>
            </div>
          </div>

          {shareFeedback?.type === 'bookmark' && shareFeedback.id === bookmark.id && (
            <div className={`library-share-feedback-toast ${shareFeedback.notShared ? 'not-shared' : ''}`}>
              {shareFeedback.notShared ? (
                <span>Not shared</span>
              ) : (
                <>
                  <Copy size={12} />
                  <span>Link copied!</span>
                  <button
                    className="library-share-feedback-unshare"
                    onClick={(e) => unshareBookmark(bookmark, e)}
                  >
                    Make private
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    );
  }

  if (isLoading) {
    return (
      <div className="library-loading">
        <div className="library-loading-spinner"></div>
        <div>Loading your library...</div>
      </div>
    );
  }

  return (
    <div className="library-page">
      {/* LEFT: Folders Sidebar */}
      <div className="library-folders-sidebar">
        <div className="library-sidebar-header">
          <h2 className="library-sidebar-title">Folders</h2>
          <button
            onClick={() => openFolderModal()}
            className="library-new-folder-btn"
          >
            <Plus size={16} />
            New
          </button>
        </div>

        {/* View Mode Filter */}
        <div className="library-view-modes">
          {['all', 'favorites', 'recent'].map(mode => {
            const isRootDropTarget = mode === 'all';
            return (
              <button
                key={mode}
                onClick={() => {
                  setViewMode(mode);
                  setSelectedFolder(null);
                }}
                className={`library-view-mode-btn ${viewMode === mode ? 'active' : ''} ${isRootDropTarget && draggingBookmarkId ? 'drop-candidate' : ''} ${isRootDropTarget && dragOverFolderId === '__root__' ? 'drag-over-root' : ''}`}
                onDragOver={isRootDropTarget ? (e) => handleDragOverFolder('__root__', e) : undefined}
                onDragLeave={isRootDropTarget ? (e) => handleDragLeaveFolder('__root__', e) : undefined}
                onDrop={isRootDropTarget ? (e) => handleDropOnFolder('__root__', e) : undefined}
              >
                <span className="library-view-mode-icon">
                  {mode === 'all' && <BookOpen size={18} />}
                  {mode === 'favorites' && <Star size={18} />}
                  {mode === 'recent' && <Clock size={18} />}
                </span>
                {mode === 'all' && 'All Bookmarks'}
                {mode === 'favorites' && 'Favorites'}
                {mode === 'recent' && 'Recent'}
              </button>
            );
          })}
        </div>

        <div className="library-divider" />

        {/* Folder List */}
        <div className="library-folder-list">
          {folders.map(folder => (
            <div
              key={folder.id}
              className={`library-folder-item ${selectedFolder?.id === folder.id ? 'active' : ''} ${dragOverFolderId === folder.id ? 'drag-over' : ''} ${draggingBookmarkId ? 'drop-candidate' : ''}`}
              onClick={() => handleFolderClick(folder)}
              onDragOver={(e) => handleDragOverFolder(folder.id, e)}
              onDragLeave={(e) => handleDragLeaveFolder(folder.id, e)}
              onDrop={(e) => handleDropOnFolder(folder.id, e)}
            >
              <div className="library-folder-main">
                <span className="library-folder-icon">
                  <Folder size={18} />
                </span>
                <span className="library-folder-name">
                  {folder.name}
                </span>
                <span className="library-folder-count">
                  {folder.bookmark_count}
                </span>
              </div>
              <div className="library-folder-actions">
                <button
                  onClick={(e) => copyFolderLink(folder, e)}
                  className={`library-folder-action-btn ${folder.is_public ? 'shared' : ''}`}
                  title={folder.is_public ? 'Copy share link' : 'Not shared'}
                >
                  <Share2 size={14} />
                </button>
                <button
                  onClick={(e) => toggleFolderPublicState(folder, e)}
                  className={`library-folder-action-btn ${folder.is_public ? 'public' : ''}`}
                  title={folder.is_public ? 'Make private' : 'Make public'}
                >
                  {folder.is_public ? <Globe size={14} /> : <GlobeLock size={14} />}
                </button>
                {/* Share feedback toast for folder */}
                {shareFeedback?.type === 'folder' && shareFeedback.id === folder.id && (
                  <div className={`library-share-feedback-toast ${shareFeedback.notShared ? 'not-shared' : ''}`}>
                    {shareFeedback.notShared ? (
                      <span>Not shared</span>
                    ) : (
                      <>
                        <span>Link copied!</span>
                        <button
                          className="library-share-feedback-unshare"
                          onClick={(e) => unshareFolder(folder, e)}
                        >
                          Make private
                        </button>
                      </>
                    )}
                  </div>
                )}
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    openFolderModal(folder);
                  }}
                  className="library-folder-action-btn"
                  title="Edit folder"
                >
                  <Edit2 size={14} />
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    handleDeleteFolder(folder.id);
                  }}
                  className="library-folder-action-btn delete"
                  title="Delete folder"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* CENTER: Bookmarks List */}
      <div className="library-bookmarks-main">
        <div className="library-bookmarks-header">
          <h2 className="library-bookmarks-title">
            {selectedFolder ? `${selectedFolder.name}` : viewMode === 'all' ? 'All Bookmarks' : viewMode === 'favorites' ? 'Favorites' : 'Recent'}
          </h2>
          <span className="library-bookmarks-count">
            {bookmarks.length} bookmark{bookmarks.length !== 1 ? 's' : ''}
          </span>
        </div>

        {bookmarks.length === 0 ? (
          <div className="library-empty-state">
            <div className="library-empty-icon">
              <FileText size={48} />
            </div>
            <div className="library-empty-title">No bookmarks yet</div>
            <div className="library-empty-hint">
              Use the ☆ button on any page to create your first bookmark
            </div>
          </div>
        ) : (
          <div className="library-bookmarks-grid">
            {bookmarks.map(bookmark => renderBookmarkCard(bookmark))}
          </div>
        )}
      </div>

      {/* RIGHT: Bookmark Details Editor */}
      {selectedBookmark && (
        <BookmarkEditor
          bookmark={selectedBookmark}
          folders={folders}
          onSave={async (updates) => {
            await updateBookmark(selectedBookmark.id, updates);
            refreshBookmarks();
            setSelectedBookmark({ ...selectedBookmark, ...updates });
          }}
          onDelete={() => handleDeleteBookmark(selectedBookmark.id)}
          onClose={() => setSelectedBookmark(null)}
        />
      )}

      {showFolderModal && (
        <FolderModal
          editingFolder={editingFolder}
          formData={folderFormData}
          onFieldChange={updateFormField}
          onSave={handleSaveFolder}
          onClose={closeFolderModal}
        />
      )}
    </div>
  );
}

/**
 * Bookmark Editor Panel - Shows on the right when a bookmark is selected
 */
function BookmarkEditor({ bookmark, folders, onSave, onDelete, onClose }) {
  const [isEditing, setIsEditing] = useState(false);
  const [formData, setFormData] = useState({
    title: bookmark.title,
    notes: bookmark.notes,
    folder_id: bookmark.folder_id,
    is_favorite: bookmark.is_favorite
  });

  async function handleSave() {
    await onSave(formData);
    setIsEditing(false);
  }

  return (
    <div className="library-editor-panel">
      <div className="library-editor-header">
        <h3 className="library-editor-title">Details</h3>
        <button
          onClick={onClose}
          className="library-editor-close-btn"
        >
          <X size={20} />
        </button>
      </div>

      {isEditing ? (
        <>
          <div className="library-form-group">
            <label className="library-form-label">
              Title
            </label>
            <input
              type="text"
              value={formData.title}
              onChange={(e) => setFormData({ ...formData, title: e.target.value })}
              className="library-form-input"
            />
          </div>

          <div className="library-form-group">
            <label className="library-form-label">
              Folder
            </label>
            <select
              value={formData.folder_id || ''}
              onChange={(e) => setFormData({ ...formData, folder_id: e.target.value || null })}
              className="library-form-select"
            >
              <option value="">No folder</option>
              {folders.map(f => (
                <option key={f.id} value={f.id}>{f.name}</option>
              ))}
            </select>
          </div>

          <div className="library-form-group">
            <label className="library-form-label">
              Notes
            </label>
            <textarea
              value={formData.notes}
              onChange={(e) => setFormData({ ...formData, notes: e.target.value })}
              className="library-form-textarea"
              placeholder="Add your research notes here..."
            />
          </div>

          <div className="library-form-actions">
            <button
              onClick={() => setIsEditing(false)}
              className="library-form-btn secondary"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              className="library-form-btn"
            >
              Save
            </button>
          </div>
        </>
      ) : (
        <div className="library-editor-view">
          <div className="library-editor-section">
            <h4 className="library-editor-bookmark-title">
              {bookmark.title}
            </h4>
            <div className="library-editor-bookmark-url">
              {bookmark.url}
            </div>
          </div>

          {bookmark.folder_name && (
            <div className="library-editor-section">
              <span style={{ fontWeight: '500' }}>Folder:</span> {bookmark.folder_name}
            </div>
          )}

          <div className="library-editor-section">
            <div className="library-editor-section-title">
              Notes
            </div>
            <div className="library-editor-notes-display">
              {bookmark.notes || <span className="library-editor-notes-empty">No notes yet</span>}
            </div>
          </div>

          <div className="library-editor-stats">
            <div>Views: {bookmark.visit_count}</div>
            <div>Created: {new Date(bookmark.created_at).toLocaleString()}</div>
            {bookmark.last_visited && (
              <div>Last visited: {new Date(bookmark.last_visited).toLocaleString()}</div>
            )}
          </div>

          <div className="library-form-actions">
            <button
              onClick={() => setIsEditing(true)}
              className="library-form-btn"
            >
              <Edit2 size={16} /> Edit
            </button>
            <button
              onClick={onDelete}
              className="library-form-btn danger"
            >
              <Trash2 size={16} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
