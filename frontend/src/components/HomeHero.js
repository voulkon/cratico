import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import SuperSearch from './SuperSearch';
import LogoGlyph from './LogoGlyph';
import { ListIcon } from './Icons';
import './HomeHero.css';

const HomeHero = () => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [searchExpanded, setSearchExpanded] = useState(false);

  return (
    <section
      className={
        'hero-section' + (searchExpanded ? ' hero-section--search-expanded' : '')
      }
      data-tour="home-hero"
    >
      <div className="hero-content">
        <div className="hero-brand">
          <LogoGlyph size={40} />
          <div className="hero-wordmark">
            <h1 className="hero-title">
              {t('homepage.title')}
            </h1>
            <p className="hero-tagline">
              {t('homepage.tagline')}
            </p>
          </div>
        </div>

        <div className="hero-action-bar">
          <div className="hero-search" data-tour="home-search">
            <SuperSearch
              placeholder={t('homepage.searchPlaceholder')}
              autoFocus={false}
              showFullResults={true}
              className="hero-super-search"
              onActiveChange={setSearchExpanded}
            />
          </div>
          <button
            className="homepage-browse-btn"
            data-tour="home-browse"
            onClick={() => navigate('/browse')}
            title={t('homepage.browse')}
            aria-label={t('homepage.browse')}
          >
            <ListIcon size={18} />
            <span className="homepage-browse-label">{t('homepage.browse')}</span>
          </button>
        </div>
      </div>
    </section>
  );
};

export default HomeHero;
