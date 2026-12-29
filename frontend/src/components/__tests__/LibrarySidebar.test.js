import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import { useAuth } from '../../contexts/AuthContext';
import LibrarySidebar from '../LibrarySidebar';
import * as api from '../../api/bookmarks';

jest.mock('../../contexts/AuthContext', () => ({ useAuth: jest.fn() }));

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({ useNavigate: () => mockNavigate }));

jest.mock('../../api/bookmarks');

const foldersFixture = [
  {
    id: 1,
    name: 'Research',
    description: '',
    color: '',
    icon: '',
    is_public: false,
    public_slug: null,
  },
  {
    id: 2,
    name: 'Shared',
    description: '',
    color: '',
    icon: '',
    is_public: true,
    public_slug: 'folder-slug',
  },
];

const bookmarksFixture = [
  {
    id: 10,
    title: 'Alpha',
    url: '/decision/1',
    notes: 'fuel payment',
    folder_id: 1,
    folder_name: 'Research',
    is_favorite: false,
    is_public: false,
    public_slug: null,
    visit_count: 2,
    last_visited: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    id: 11,
    title: 'Beta',
    url: '/entity/2',
    notes: '',
    folder_id: null,
    folder_name: null,
    is_favorite: true,
    is_public: true,
    public_slug: 'bookmark-slug',
    visit_count: 0,
    last_visited: '2026-02-01T00:00:00Z',
    updated_at: '2026-02-01T00:00:00Z',
  },
];

const writeText = jest.fn().mockResolvedValue();

const renderSidebar = (props = {}) =>
  render(
    <TranslationProvider>
      <LibrarySidebar isOpen onClose={jest.fn()} {...props} />
    </TranslationProvider>
  );

const bookmarkWrapper = (title) =>
  screen.getByText(title).closest('.library-bookmark-item-wrapper');

const folderHeader = (container, name) =>
  Array.from(container.querySelectorAll('.library-folder-tree-header')).find((el) =>
    el.querySelector('.folder-name')?.textContent === name
  );

const expandFolder = (container, name) => {
  fireEvent.click(folderHeader(container, name));
};

const renderSidebarWithResearchExpanded = async (props = {}) => {
  const utils = renderSidebar(props);
  await screen.findByText('Beta');
  expandFolder(utils.container, 'Research');
  await screen.findByText('Alpha');
  return utils;
};

const makeDataTransfer = () => ({
  data: {},
  setData(type, value) {
    this.data[type] = value;
  },
  getData(type) {
    return this.data[type] || '';
  },
  effectAllowed: '',
  dropEffect: '',
});

beforeEach(() => {
  jest.clearAllMocks();
  localStorage.clear();
  localStorage.setItem('preferred-language', 'en');
  window.confirm = jest.fn(() => true);
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });
  useAuth.mockReturnValue({ isLoaded: true, isSignedIn: true });
  api.getFolders.mockResolvedValue(foldersFixture);
  api.getBookmarks.mockResolvedValue(bookmarksFixture);
  api.updateBookmark.mockResolvedValue({});
  api.reorderBookmarks.mockResolvedValue({ reordered: 2 });
  api.deleteBookmark.mockResolvedValue({});
  api.toggleBookmarkPublic.mockResolvedValue({});
  api.toggleFolderPublic.mockResolvedValue({});
  api.createFolder.mockResolvedValue({});
  api.updateFolder.mockResolvedValue({});
  api.deleteFolder.mockResolvedValue({});
});

describe('LibrarySidebar loading and tree rendering', () => {
  test('loads folders first, starts collapsed, expands on click, and reports the count', async () => {
    const onBookmarkCountChange = jest.fn();
    const { container } = renderSidebar({ onBookmarkCountChange });

    expect(await screen.findByText('Beta')).toBeInTheDocument();
    await waitFor(() => expect(onBookmarkCountChange).toHaveBeenCalledWith(2));

    const researchHeader = folderHeader(container, 'Research');
    expect(researchHeader).not.toBeNull();
    expect(researchHeader.querySelector('.folder-count').textContent).toBe('1');
    expect(researchHeader.querySelector('.folder-chevron').innerHTML).not.toBe('');
    expect(screen.queryByText('Alpha')).toBeNull();
    expect(container.querySelector('.library-folder-children')).toBeNull();

    const foldersHeader = container.querySelector('.library-folders-header');
    const rootSection = container.querySelector('.library-root-section');
    expect(
      foldersHeader.compareDocumentPosition(rootSection) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();

    fireEvent.click(researchHeader);
    expect(await screen.findByText('Alpha')).toBeInTheDocument();
    expect(container.querySelector('.library-folder-children')).not.toBeNull();
  });

  test('expands and collapses a folder on header click', async () => {
    const { container } = renderSidebar();
    await screen.findByText('Beta');
    expect(screen.queryByText('Alpha')).toBeNull();

    fireEvent.click(folderHeader(container, 'Research'));
    expect(screen.getByText('Alpha')).toBeInTheDocument();

    fireEvent.click(folderHeader(container, 'Research'));
    expect(screen.queryByText('Alpha')).toBeNull();
  });

  test('shows the empty state when there are no bookmarks or folders', async () => {
    api.getFolders.mockResolvedValue([]);
    api.getBookmarks.mockResolvedValue([]);
    renderSidebar();

    expect(await screen.findByText('No bookmarks yet')).toBeInTheDocument();
  });
});

describe('LibrarySidebar filtering', () => {
  test('search matches title and notes', async () => {
    const { container } = await renderSidebarWithResearchExpanded();
    const search = container.querySelector('.library-search-input');

    fireEvent.change(search, { target: { value: 'beta' } });
    expect(screen.queryByText('Alpha')).toBeNull();
    expect(screen.getByText('Beta')).toBeInTheDocument();

    fireEvent.change(search, { target: { value: 'fuel' } });
    expect(screen.getByText('Alpha')).toBeInTheDocument();
    expect(screen.queryByText('Beta')).toBeNull();
  });

  test('favorites tab shows only favorites', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    const favoritesTab = Array.from(container.querySelectorAll('.library-tab')).find((b) =>
      b.textContent.includes('Favorites')
    );
    fireEvent.click(favoritesTab);

    expect(screen.getByText('Beta')).toBeInTheDocument();
    expect(screen.queryByText('Alpha')).toBeNull();
  });

  test('recent tab sorts by last visited', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    const recentTab = Array.from(container.querySelectorAll('.library-tab')).find((b) =>
      b.textContent.includes('Recent')
    );
    fireEvent.click(recentTab);

    const titles = Array.from(container.querySelectorAll('.bookmark-title')).map(
      (el) => el.textContent
    );
    expect(titles).toEqual(['Alpha', 'Beta']);
  });
});

describe('LibrarySidebar bookmark actions', () => {
  test('toggles favorite', async () => {
    await renderSidebarWithResearchExpanded();

    fireEvent.click(bookmarkWrapper('Alpha').querySelector('.bookmark-favorite-btn'));

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { is_favorite: true })
    );
    await waitFor(() => expect(api.getBookmarks).toHaveBeenCalledTimes(2));
  });

  test('renames a bookmark inline and commits on Enter', async () => {
    await renderSidebarWithResearchExpanded();

    fireEvent.click(bookmarkWrapper('Alpha').querySelector('.bookmark-title'));
    const input = screen.getByDisplayValue('Alpha');
    fireEvent.change(input, { target: { value: 'Alpha Renamed' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { title: 'Alpha Renamed' })
    );
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  test('cancels inline rename on Escape', async () => {
    await renderSidebarWithResearchExpanded();

    fireEvent.click(bookmarkWrapper('Alpha').querySelector('.bookmark-title'));
    const input = screen.getByDisplayValue('Alpha');
    fireEvent.change(input, { target: { value: 'Changed' } });
    fireEvent.keyDown(input, { key: 'Escape' });

    expect(screen.getByText('Alpha')).toBeInTheDocument();
    expect(api.updateBookmark).not.toHaveBeenCalled();
  });

  test('edits notes and saves on blur', async () => {
    await renderSidebarWithResearchExpanded();

    const wrapper = bookmarkWrapper('Alpha');
    fireEvent.click(wrapper.querySelector('.bookmark-notes-trigger'));
    const textarea = wrapper.querySelector('.notes-textarea');
    fireEvent.change(textarea, { target: { value: 'updated notes' } });
    fireEvent.blur(textarea);

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { notes: 'updated notes' })
    );
  });

  test('exits notes editing when the textarea loses focus', async () => {
    await renderSidebarWithResearchExpanded();

    const wrapper = bookmarkWrapper('Alpha');
    fireEvent.click(wrapper.querySelector('.bookmark-notes-trigger'));
    const textarea = wrapper.querySelector('.notes-textarea');
    fireEvent.blur(textarea);

    expect(wrapper.querySelector('.notes-textarea')).toBeNull();
    expect(wrapper.querySelector('.bookmark-notes-trigger')).not.toBeNull();
  });

  test('deletes a bookmark after confirmation', async () => {
    await renderSidebarWithResearchExpanded();

    fireEvent.click(bookmarkWrapper('Alpha').querySelector('.bookmark-delete-btn'));

    await waitFor(() => expect(api.deleteBookmark).toHaveBeenCalledWith(10));
    expect(window.confirm).toHaveBeenCalledWith('Delete this bookmark?');
    await waitFor(() => expect(api.getBookmarks).toHaveBeenCalledTimes(2));
  });

  test('opens a bookmark and closes the sidebar on row click', async () => {
    const onClose = jest.fn();
    renderSidebar({ onClose });
    await screen.findByText('Beta');

    fireEvent.click(bookmarkWrapper('Beta').querySelector('.library-bookmark-item'));

    expect(mockNavigate).toHaveBeenCalledWith('/entity/2');
    expect(onClose).toHaveBeenCalled();
  });

  test('drags a bookmark into a folder', async () => {
    const { container } = renderSidebar();
    await screen.findByText('Beta');
    const dataTransfer = makeDataTransfer();

    fireEvent.dragStart(bookmarkWrapper('Beta').querySelector('.library-bookmark-item'), {
      dataTransfer,
    });
    const header = folderHeader(container, 'Research');
    fireEvent.dragOver(header, { dataTransfer });
    fireEvent.drop(header, { dataTransfer });

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(11, { folder_id: 1 })
    );
    await waitFor(() => expect(api.getBookmarks).toHaveBeenCalledTimes(2));
  });

  test('shows the insertion line and reorders bookmarks on drop', async () => {
    api.getBookmarks.mockResolvedValue([
      { ...bookmarksFixture[1], id: 20, title: 'First', folder_id: null, folder_name: null },
      { ...bookmarksFixture[1], id: 21, title: 'Second', folder_id: null, folder_name: null },
    ]);
    renderSidebar();
    await screen.findByText('First');
    const dataTransfer = makeDataTransfer();

    fireEvent.dragStart(bookmarkWrapper('First').querySelector('.library-bookmark-item'), {
      dataTransfer,
    });
    const targetWrapper = bookmarkWrapper('Second');
    fireEvent.dragOver(targetWrapper, { dataTransfer });
    expect(targetWrapper.className).toContain('drop-after');

    fireEvent.drop(targetWrapper, { dataTransfer });

    await waitFor(() =>
      expect(api.reorderBookmarks).toHaveBeenCalledWith(null, [21, 20])
    );
  });

  test('navigates to the full library from the footer', async () => {
    const onClose = jest.fn();
    const { container } = await renderSidebarWithResearchExpanded({ onClose });

    fireEvent.click(container.querySelector('.library-full-link'));

    expect(mockNavigate).toHaveBeenCalledWith('/library');
    expect(onClose).toHaveBeenCalled();
  });
});

describe('LibrarySidebar sharing', () => {
  test('toggles bookmark public state with the globe button', async () => {
    await renderSidebarWithResearchExpanded();

    fireEvent.click(bookmarkWrapper('Alpha').querySelector('.bookmark-globe-toggle-btn'));

    await waitFor(() => expect(api.toggleBookmarkPublic).toHaveBeenCalledWith(10, true));
    await waitFor(() => expect(api.getBookmarks).toHaveBeenCalledTimes(2));
  });

  test('copies a public bookmark link and can unshare it', async () => {
    renderSidebar();
    await screen.findByText('Beta');

    fireEvent.click(bookmarkWrapper('Beta').querySelector('.bookmark-share-btn'));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/share/bookmark/bookmark-slug`)
    );
    expect(await screen.findByText('Link copied!')).toBeInTheDocument();

    fireEvent.click(bookmarkWrapper('Beta').querySelector('.share-feedback-unshare'));
    await waitFor(() => expect(api.toggleBookmarkPublic).toHaveBeenCalledWith(11, false));
  });

  test('informs when a private bookmark is not shared', async () => {
    await renderSidebarWithResearchExpanded();

    fireEvent.click(bookmarkWrapper('Alpha').querySelector('.bookmark-share-btn'));

    expect(await screen.findByText('Not public – make public to share')).toBeInTheDocument();
    expect(writeText).not.toHaveBeenCalled();
  });

  test('toggles folder public state with the globe button', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    fireEvent.click(folderHeader(container, 'Research').querySelector('.folder-globe-toggle-btn'));

    await waitFor(() => expect(api.toggleFolderPublic).toHaveBeenCalledWith(1, true));
    await waitFor(() => expect(api.getFolders).toHaveBeenCalledTimes(2));
  });

  test('copies a public folder link and can unshare it', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    fireEvent.click(folderHeader(container, 'Shared').querySelector('.folder-share-btn'));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/share/folder/folder-slug`)
    );
    expect(await screen.findByText('Link copied!')).toBeInTheDocument();

    fireEvent.click(container.querySelector('.share-feedback-unshare'));
    await waitFor(() => expect(api.toggleFolderPublic).toHaveBeenCalledWith(2, false));
  });
});

describe('LibrarySidebar folder management', () => {
  test('creates a new folder', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    fireEvent.click(container.querySelector('.library-btn-sm'));
    expect(await screen.findByText('New Folder')).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText('Work Research'), {
      target: { value: 'Taxes' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    await waitFor(() =>
      expect(api.createFolder).toHaveBeenCalledWith(
        expect.objectContaining({ name: 'Taxes' })
      )
    );
    await waitFor(() => expect(api.getFolders).toHaveBeenCalledTimes(2));
  });

  test('edits an existing folder', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    const header = folderHeader(container, 'Research');
    fireEvent.click(header.querySelectorAll('.folder-actions button')[0]);
    expect(await screen.findByText('Edit Folder')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Research')).toBeInTheDocument();

    fireEvent.change(screen.getByDisplayValue('Research'), {
      target: { value: 'Research 2' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(api.updateFolder).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ name: 'Research 2' })
      )
    );
  });

  test('deletes a folder after confirmation', async () => {
    const { container } = await renderSidebarWithResearchExpanded();

    const header = folderHeader(container, 'Research');
    fireEvent.click(header.querySelectorAll('.folder-actions button')[1]);

    await waitFor(() => expect(api.deleteFolder).toHaveBeenCalledWith(1));
    expect(window.confirm).toHaveBeenCalledWith(
      'Delete this folder? Bookmarks will be moved to root.'
    );
    await waitFor(() => expect(api.getFolders).toHaveBeenCalledTimes(2));
  });
});
