import React from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from '../contexts/TranslationContext';
import AppDialog from './AppDialog';
import './FolderModal.css';

/**
 * Shared create/edit folder modal for the library sidebar and library page.
 */
export default function FolderModal({ editingFolder, formData, onFieldChange, onSave, onClose }) {
  const { t } = useTranslation();

  return createPortal(
    <AppDialog
      open
      title={editingFolder ? t('library.editFolder') : t('library.newFolder')}
      onClose={onClose}
      className="folder-dialog"
      actions={
        <>
          <button
            type="button"
            className="app-dialog-btn app-dialog-btn-outline"
            onClick={onClose}
          >
            {t('library.cancel')}
          </button>
          <button
            type="button"
            className="app-dialog-btn app-dialog-btn-primary"
            onClick={onSave}
            disabled={!formData.name.trim()}
          >
            {editingFolder ? t('library.save') : t('library.create')}
          </button>
        </>
      }
    >
      <div className="folder-field">
        <label className="folder-label">{t('library.nameRequired')}</label>
        <input
          type="text"
          value={formData.name}
          onChange={(e) => onFieldChange('name', e.target.value)}
          className="folder-input"
          placeholder="Work Research"
        />
      </div>

      <div className="folder-field">
        <label className="folder-label">{t('library.description')}</label>
        <textarea
          value={formData.description}
          onChange={(e) => onFieldChange('description', e.target.value)}
          className="folder-textarea"
          placeholder={t('library.descriptionPlaceholder')}
        />
      </div>

      <div className="folder-row">
        <div className="folder-field">
          <label className="folder-label">{t('library.icon')}</label>
          <input
            type="text"
            value={formData.icon}
            onChange={(e) => onFieldChange('icon', e.target.value)}
            className="folder-input"
            placeholder="📁"
          />
        </div>

        <div className="folder-field">
          <label className="folder-label">{t('library.color')}</label>
          <input
            type="color"
            value={formData.color}
            onChange={(e) => onFieldChange('color', e.target.value)}
            className="folder-color"
          />
        </div>
      </div>
    </AppDialog>,
    document.body
  );
}
