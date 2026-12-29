import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import LibraryPage from '../LibraryPage';
import * as api from '../../api/bookmarks';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({ useNavigate: () => mockNavigate }));

jest.mock('../../api/bookmarks');

const foldersFixture = [
  {
    id: 1,
    name: 'Research',
    description: 'Work',
    color: '',
    icon: '',
    bookmark_count: 1,
    is_public: false,
    public_slug: null,
  },
  {
    id: 2,
    name: 'Shared',
    description: '',
    color: '',
    icon: '',
    bookmark_count: 0,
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
    created_at: '2026-01-01T00:00:00Z',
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
    created_at: '2026-02-01T00:00:00Z',
  },
];

const writeText = jest.fn().mockResolvedValue();

const renderPage = () =>
  render(
    <TranslationProvider>
      <LibraryPage />
    </TranslationProvider>
  );

const bookmarkCard = (title) =>
  screen.getByText(title).closest('.library-bookmark-card');

const folderItem = (container, name) =>
  Array.from(container.querySelectorAll('.library-folder-item')).find(
    (el) => el.querySelector('.library-folder-name')?.textContent === name
  );

const getBookmarkCalls = () => api.getBookmarks.mock.calls.map(([params]) => params);

beforeEach(() => {
  jest.clearAllMocks();
  localStorage.clear();
  localStorage.setItem('preferred-language', 'en');
  window.confirm = jest.fn(() => true);
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });
  api.getFolders.mockImplementation(() =>
    Promise.resolve(foldersFixture.map((f) => ({ ...f })))
  );
  api.getBookmarks.mockImplementation(() =>
    Promise.resolve(bookmarksFixture.map((b) => ({ ...b })))
  );
  api.createFolder.mockResolvedValue({});
  api.updateFolder.mockResolvedValue({});
  api.deleteFolder.mockResolvedValue({});
  api.updateBookmark.mockResolvedValue({});
  api.reorderBookmarks.mockResolvedValue({ reordered: 2 });
  api.deleteBookmark.mockResolvedValue({});
  api.toggleBookmarkPublic.mockResolvedValue({});
  api.toggleFolderPublic.mockResolvedValue({});
});

describe('LibraryPage loading and layout', () => {
  test('loads folders and bookmarks and renders the three-column layout', async () => {
    const { container } = renderPage();

    await waitFor(() =>
      expect(container.querySelector('.library-bookmarks-title').textContent).toBe(
        'All Bookmarks'
      )
    );
    expect(screen.getByText('Alpha')).toBeInTheDocument();
    expect(screen.getByText('Beta')).toBeInTheDocument();
    expect(screen.getByText('2 bookmarks')).toBeInTheDocument();
    expect(folderItem(container, 'Research').querySelector('.library-folder-count').textContent).toBe(
      '1'
    );
    expect(document.title).toBe('Library | CratiCo');
  });

  test('shows the empty state when there are no bookmarks', async () => {
    api.getBookmarks.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText('No bookmarks yet')).toBeInTheDocument();
  });
});

describe('LibraryPage filtering', () => {
  test('selecting a folder requests that folder and deselecting requests all', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(folderItem(container, 'Research'));
    await waitFor(() =>
      expect(getBookmarkCalls()).toContainEqual({ folder: 1 })
    );
    expect(await screen.findByText('Research', { selector: 'h2' })).toBeInTheDocument();

    fireEvent.click(folderItem(container, 'Research'));
    await waitFor(() =>
      expect(getBookmarkCalls().filter((p) => p && p.folder === 1)).toHaveLength(1)
    );
  });

  test('favorites view mode requests favorites', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(screen.getByRole('button', { name: 'Favorites' }));

    await waitFor(() =>
      expect(getBookmarkCalls()).toContainEqual({ favorites: 'true' })
    );
  });

  test('recent view mode sorts by last visited', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(screen.getByRole('button', { name: 'Recent' }));

    await waitFor(() => {
      const titles = Array.from(container.querySelectorAll('.library-bookmark-title')).map(
        (el) => el.textContent
      );
      expect(titles).toEqual(['Beta', 'Alpha']);
    });
  });
});

describe('LibraryPage bookmark actions', () => {
  test('toggles favorite from the card', async () => {
    renderPage();
    await screen.findByText('Alpha');
    const callsBefore = api.getBookmarks.mock.calls.length;

    fireEvent.click(bookmarkCard('Alpha').querySelector('.library-bookmark-favorite-btn'));

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { is_favorite: true })
    );
    await waitFor(() =>
      expect(api.getBookmarks.mock.calls.length).toBeGreaterThan(callsBefore)
    );
  });

  test('opens a bookmark in the app', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha').querySelector('.library-bookmark-open-btn'));

    expect(mockNavigate).toHaveBeenCalledWith('/decision/1');
  });

  test('selects a bookmark and edits it in the details panel', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha'));
    expect(screen.getByText('Details')).toBeInTheDocument();
    expect(document.querySelector('.library-editor-notes-display').textContent).toBe(
      'fuel payment'
    );

    fireEvent.click(
      Array.from(document.querySelectorAll('.library-editor-panel button')).find((b) =>
        b.textContent.includes('Edit')
      )
    );
    fireEvent.change(screen.getByDisplayValue('Alpha'), {
      target: { value: 'Alpha Updated' },
    });
    fireEvent.change(screen.getByDisplayValue('fuel payment'), {
      target: { value: 'new notes' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(
        10,
        expect.objectContaining({
          title: 'Alpha Updated',
          notes: 'new notes',
          folder_id: 1,
          is_favorite: false,
        })
      )
    );
  });

  test('deletes a bookmark from the details panel after confirmation', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha'));
    fireEvent.click(document.querySelector('.library-editor-panel .library-form-btn.danger'));

    await waitFor(() => expect(api.deleteBookmark).toHaveBeenCalledWith(10));
    expect(window.confirm).toHaveBeenCalledWith('Delete this bookmark?');
    await waitFor(() => expect(screen.queryByText('Details')).toBeNull());
  });
});

describe('LibraryPage sharing', () => {
  test('copies a public bookmark link and can unshare it', async () => {
    renderPage();
    await screen.findByText('Beta');

    fireEvent.click(bookmarkCard('Beta').querySelector('.library-bookmark-share-btn'));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        `${window.location.origin}/share/bookmark/bookmark-slug`
      )
    );
    expect(await screen.findByText('Link copied!')).toBeInTheDocument();

    const toast = (await screen.findByText('Link copied!')).closest('.library-share-feedback-toast');
    fireEvent.click(toast.querySelector('.library-share-feedback-unshare'));
    await waitFor(() => expect(api.toggleBookmarkPublic).toHaveBeenCalledWith(11, false));
  });

  test('informs when a private bookmark is not shared', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha').querySelector('.library-bookmark-share-btn'));

    expect(await screen.findByText('Not shared')).toBeInTheDocument();
    expect(writeText).not.toHaveBeenCalled();
  });

  test('copies a public folder link and can unshare it', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(folderItem(container, 'Shared').querySelector('.library-folder-action-btn'));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        `${window.location.origin}/share/folder/folder-slug`
      )
    );
    expect(await screen.findByText('Link copied!')).toBeInTheDocument();

    const toast = (await screen.findByText('Link copied!')).closest('.library-share-feedback-toast');
    fireEvent.click(toast.querySelector('.library-share-feedback-unshare'));
    await waitFor(() => expect(api.toggleFolderPublic).toHaveBeenCalledWith(2, false));
  });

  test('informs when a private folder is not shared', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(folderItem(container, 'Research').querySelector('.library-folder-action-btn'));

    expect(await screen.findByText('Not shared')).toBeInTheDocument();
    expect(writeText).not.toHaveBeenCalled();
  });
});

describe('LibraryPage folder management', () => {
  test('creates a new folder', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');
    const folderLoadsBefore = api.getFolders.mock.calls.length;

    fireEvent.click(container.querySelector('.library-new-folder-btn'));
    fireEvent.change(screen.getByPlaceholderText('Work Research'), {
      target: { value: 'Taxes' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    await waitFor(() =>
      expect(api.createFolder).toHaveBeenCalledWith(
        expect.objectContaining({ name: 'Taxes' })
      )
    );
    await waitFor(() =>
      expect(api.getFolders.mock.calls.length).toBeGreaterThan(folderLoadsBefore)
    );
  });

  test('edits an existing folder', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(folderItem(container, 'Research').querySelector('[title="Edit folder"]'));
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
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(folderItem(container, 'Research').querySelector('[title="Delete folder"]'));

    await waitFor(() => expect(api.deleteFolder).toHaveBeenCalledWith(1));
    expect(window.confirm).toHaveBeenCalledWith(
      'Delete this folder? Bookmarks will be moved to root.'
    );
  });
});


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

describe('LibraryPage inline editing', () => {
  test('renames a bookmark inline and commits on Enter', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha').querySelector('.library-bookmark-title'));
    const input = screen.getByDisplayValue('Alpha');
    fireEvent.change(input, { target: { value: 'Alpha Renamed' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { title: 'Alpha Renamed' })
    );
  });

  test('cancels inline rename on Escape', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha').querySelector('.library-bookmark-title'));
    const input = screen.getByDisplayValue('Alpha');
    fireEvent.change(input, { target: { value: 'Alpha Renamed' } });
    fireEvent.keyDown(input, { key: 'Escape' });

    expect(api.updateBookmark).not.toHaveBeenCalled();
    expect(bookmarkCard('Alpha').querySelector('.library-bookmark-title').textContent).toBe('Alpha');
  });

  test('edits notes inline and saves on blur', async () => {
    renderPage();
    await screen.findByText('Alpha');

    const card = bookmarkCard('Alpha');
    fireEvent.click(card.querySelector('.library-bookmark-notes-trigger'));
    const textarea = card.querySelector('.library-bookmark-notes-textarea');
    fireEvent.change(textarea, { target: { value: 'updated notes' } });
    fireEvent.blur(textarea);

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { notes: 'updated notes' })
    );
    expect(card.querySelector('.library-bookmark-notes-textarea')).toBeNull();
  });
});

describe('LibraryPage drag and drop', () => {
  test('shows the insertion line and reorders bookmarks on drop', async () => {
    api.getBookmarks.mockResolvedValue([
      { ...bookmarksFixture[1], id: 20, title: 'First', folder_id: null, folder_name: null },
      { ...bookmarksFixture[1], id: 21, title: 'Second', folder_id: null, folder_name: null },
    ]);
    renderPage();
    await screen.findByText('First');
    const dataTransfer = makeDataTransfer();

    fireEvent.dragStart(bookmarkCard('First'), { dataTransfer });
    const targetWrapper = bookmarkCard('Second').closest('.library-bookmark-card-wrapper');
    fireEvent.dragOver(targetWrapper, { dataTransfer });
    expect(targetWrapper.className).toContain('drop-after');

    fireEvent.drop(targetWrapper, { dataTransfer });

    await waitFor(() =>
      expect(api.reorderBookmarks).toHaveBeenCalledWith(null, [21, 20])
    );
  });

  test('moves a bookmark into a folder on drop', async () => {
    const { container } = renderPage();
    await screen.findByText('Beta');
    const dataTransfer = makeDataTransfer();

    fireEvent.dragStart(bookmarkCard('Beta'), { dataTransfer });
    fireEvent.dragOver(folderItem(container, 'Research'), { dataTransfer });
    fireEvent.drop(folderItem(container, 'Research'), { dataTransfer });

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(11, { folder_id: 1 })
    );
  });

  test('moves a bookmark to root on drop over All Bookmarks', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');
    const dataTransfer = makeDataTransfer();

    fireEvent.dragStart(bookmarkCard('Alpha'), { dataTransfer });
    const rootTarget = Array.from(container.querySelectorAll('.library-view-mode-btn')).find((b) =>
      b.textContent.includes('All Bookmarks')
    );
    fireEvent.drop(rootTarget, { dataTransfer });

    await waitFor(() =>
      expect(api.updateBookmark).toHaveBeenCalledWith(10, { folder_id: null })
    );
  });
});

describe('LibraryPage public toggles and deletion', () => {
  test('toggles bookmark public state from the card', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha').querySelector('.bookmark-globe-toggle-btn'));

    await waitFor(() => expect(api.toggleBookmarkPublic).toHaveBeenCalledWith(10, true));
  });

  test('toggles folder public state from the folder row', async () => {
    const { container } = renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(
      folderItem(container, 'Research').querySelector('[title="Make public"]')
    );

    await waitFor(() => expect(api.toggleFolderPublic).toHaveBeenCalledWith(1, true));
  });

  test('deletes a bookmark from the card after confirmation', async () => {
    renderPage();
    await screen.findByText('Alpha');

    fireEvent.click(bookmarkCard('Alpha').querySelector('.library-bookmark-delete-btn'));

    await waitFor(() => expect(api.deleteBookmark).toHaveBeenCalledWith(10));
    expect(window.confirm).toHaveBeenCalledWith('Delete this bookmark?');
  });
});
