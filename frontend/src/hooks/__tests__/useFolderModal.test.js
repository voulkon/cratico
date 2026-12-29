import { renderHook, act } from '@testing-library/react';
import useFolderModal, {
  DEFAULT_FOLDER_COLOR,
  DEFAULT_FOLDER_ICON,
} from '../useFolderModal';
import * as api from '../../api/bookmarks';

jest.mock('../../api/bookmarks');

beforeEach(() => {
  jest.clearAllMocks();
  api.createFolder.mockResolvedValue({});
  api.updateFolder.mockResolvedValue({});
  api.deleteFolder.mockResolvedValue({});
});

describe('useFolderModal', () => {
  test('opens a new folder form with defaults', () => {
    const { result } = renderHook(() => useFolderModal());

    expect(result.current.showFolderModal).toBe(false);
    act(() => result.current.openFolderModal());

    expect(result.current.showFolderModal).toBe(true);
    expect(result.current.editingFolder).toBeNull();
    expect(result.current.folderFormData).toEqual({
      name: '',
      description: '',
      color: DEFAULT_FOLDER_COLOR,
      icon: DEFAULT_FOLDER_ICON,
    });
  });

  test('creates a folder and notifies the caller', async () => {
    const onFolderChange = jest.fn();
    const { result } = renderHook(() => useFolderModal({ onFolderChange }));

    act(() => result.current.openFolderModal());
    act(() => result.current.updateFormField('name', 'Taxes'));
    await act(async () => {
      await result.current.saveFolder();
    });

    expect(api.createFolder).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'Taxes' })
    );
    expect(result.current.showFolderModal).toBe(false);
    expect(onFolderChange).toHaveBeenCalledTimes(1);
  });

  test('opens an existing folder with its values and updates it', async () => {
    const onFolderChange = jest.fn();
    const folder = {
      id: 5,
      name: 'Research',
      description: 'Notes',
      color: '#ff0000',
      icon: '📚',
    };
    const { result } = renderHook(() => useFolderModal({ onFolderChange }));

    act(() => result.current.openFolderModal(folder));
    expect(result.current.editingFolder).toBe(folder);
    expect(result.current.folderFormData).toEqual({
      name: 'Research',
      description: 'Notes',
      color: '#ff0000',
      icon: '📚',
    });

    act(() => result.current.updateFormField('name', 'Research 2'));
    await act(async () => {
      await result.current.saveFolder();
    });

    expect(api.updateFolder).toHaveBeenCalledWith(
      5,
      expect.objectContaining({ name: 'Research 2', color: '#ff0000', icon: '📚' })
    );
    expect(result.current.showFolderModal).toBe(false);
    expect(onFolderChange).toHaveBeenCalledTimes(1);
  });

  test('closes the modal and resets the editing folder', () => {
    const { result } = renderHook(() => useFolderModal());

    act(() => result.current.openFolderModal({ id: 1, name: 'X' }));
    act(() => result.current.closeFolderModal());

    expect(result.current.showFolderModal).toBe(false);
    expect(result.current.editingFolder).toBeNull();
  });

  test('deletes a folder and notifies the caller', async () => {
    const onFolderChange = jest.fn();
    const { result } = renderHook(() => useFolderModal({ onFolderChange }));

    await act(async () => {
      await result.current.handleDeleteFolder(7);
    });

    expect(api.deleteFolder).toHaveBeenCalledWith(7);
    expect(onFolderChange).toHaveBeenCalledTimes(1);
  });

  test('logs and rethrows when saving fails', async () => {
    const consoleSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
    api.createFolder.mockRejectedValue(new Error('boom'));
    const { result } = renderHook(() => useFolderModal());

    act(() => result.current.openFolderModal());
    await expect(result.current.saveFolder()).rejects.toThrow('boom');
    expect(consoleSpy).toHaveBeenCalled();
    consoleSpy.mockRestore();
  });
});
