import React from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from '../contexts/TranslationContext';
import './FolderModal.css';

/**
 * Shared create/edit folder modal for the library sidebar and library page.
 */
export default function FolderModal({ editingFolder, formData, onFieldChange, onSave, onClose }) {
  const { t } = useTranslation();

  return createPortal(
    <div className="library-modal-overlay" onClick={onClose}>
      <div className="library-modal" onClick={(e) => e.stopPropagation()}>
        <h3 className="modal-title">
          {editingFolder ? t('library.editFolder') : t('library.newFolder')}
        </h3>

        <div className="modal-field">
          <label className="modal-label">{t('library.nameRequired')}</label>
          <input
            type="text"
            value={formData.name}
            onChange={(e) => onFieldChange('name', e.target.value)}
            className="modal-input"
            placeholder="Work Research"
          />
        </div>

        <div className="modal-field">
          <label className="modal-label">{t('library.description')}</label>
          <textarea
            value={formData.description}
            onChange={(e) => onFieldChange('description', e.target.value)}
            className="modal-textarea"
            placeholder={t('library.descriptionPlaceholder')}
          />
        </div>

        <div className="modal-row">
          <div className="modal-field">
            <label className="modal-label">{t('library.icon')}</label>
            <input
              type="text"
              value={formData.icon}
              onChange={(e) => onFieldChange('icon', e.target.value)}
              className="modal-input"
              placeholder="📁"
            />
          </div>

          <div className="modal-field">
            <label className="modal-label">{t('library.color')}</label>
            <input
              type="color"
              value={formData.color}
              onChange={(e) => onFieldChange('color', e.target.value)}
              className="modal-color"
            />
          </div>
        </div>

        <div className="modal-actions">
          <button className="modal-btn modal-btn-cancel" onClick={onClose}>
            {t('library.cancel')}
          </button>
          <button
            className="modal-btn modal-btn-primary"
            onClick={onSave}
            disabled={!formData.name.trim()}
          >
            {editingFolder ? t('library.save') : t('library.create')}
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
