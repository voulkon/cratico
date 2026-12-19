import React, { useState } from 'react';
import DataDrillLoader from '../components/DataDrillLoader';
import { useTheme } from '../contexts/ThemeContext';
import { useTranslation } from '../contexts/TranslationContext';
import './DrillLoaderPreviewPage.css';

const VARIANTS = [
  { id: 'offshore', label: 'Offshore rig' },
  { id: 'land', label: 'Inland rig' },
];

const THEME_OPTIONS = [
  { id: 'light', label: 'Light' },
  { id: 'dark', label: 'Dark' },
  { id: 'solarized-light', label: 'Solarized Light' },
  { id: 'solarized-dark', label: 'Solarized Dark' },
];

const DrillLoaderPreviewPage = () => {
  const { resolvedTheme, changeTheme, palette, changePalette, palettes } = useTheme();
  const { t, language, switchLanguage, availableLanguages } = useTranslation();
  const [variant, setVariant] = useState('offshore');

  return (
    <div className="drill-preview">
      <div className="drill-preview__controls">
        <fieldset className="drill-preview__group">
          <legend className="drill-preview__legend">Variant</legend>
          <div className="drill-preview__options">
            {VARIANTS.map((option) => (
              <button
                key={option.id}
                type="button"
                className="drill-preview__option"
                aria-pressed={variant === option.id}
                onClick={() => setVariant(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="drill-preview__group">
          <legend className="drill-preview__legend">Theme</legend>
          <div className="drill-preview__options">
            {THEME_OPTIONS.map((option) => (
              <button
                key={option.id}
                type="button"
                className="drill-preview__option"
                aria-pressed={resolvedTheme === option.id}
                onClick={() => changeTheme(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="drill-preview__group">
          <legend className="drill-preview__legend">Palette</legend>
          <div className="drill-preview__options">
            {palettes.map((option) => (
              <button
                key={option.id}
                type="button"
                className="drill-preview__option"
                aria-pressed={palette === option.id}
                onClick={() => changePalette(option.id)}
              >
                {option.name}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="drill-preview__group">
          <legend className="drill-preview__legend">Language</legend>
          <div className="drill-preview__options">
            {availableLanguages.map((option) => (
              <button
                key={option.code}
                type="button"
                className="drill-preview__option"
                aria-pressed={language === option.code}
                onClick={() => switchLanguage(option.code)}
              >
                {option.nativeName}
              </button>
            ))}
          </div>
        </fieldset>
      </div>

      <div className="drill-preview__stage">
        <DataDrillLoader
          key={`${variant}-${language}`}
          variant={variant}
          title={t('entityDetail.drillingTitle')}
          detail={t('entityDetail.entityLabel', { entityType: 'organization', entityId: '99219675' })}
        />
      </div>
    </div>
  );
};

export default DrillLoaderPreviewPage;
