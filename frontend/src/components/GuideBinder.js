import React, { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import { useTour } from '../tour/TourContext';
import { findTourForPath } from '../tour/tours';
import './GuideBinder.css';

const HERO_SEEN_KEY = 'crat.tour.binder.v1.seen';

const WIRE_PATH =
  'M108 106V148A37 37 0 0 1 34 148V48A27 27 0 0 1 88 48V144A17 17 0 0 1 54 144V132';
const BROW_LEFT_PATH = 'M29 47Q40 40 52 43';
const BROW_RIGHT_PATH = 'M70 43Q82 40 93 47';
const MOUTH_PATH = 'M51 109C55 117 67 118 72 107';

const readHeroSeen = () => {
  try {
    return localStorage.getItem(HERO_SEEN_KEY) === '1';
  } catch (error) {
    return false;
  }
};

const markHeroSeen = () => {
  try {
    localStorage.setItem(HERO_SEEN_KEY, '1');
  } catch (error) {
    // Storage can be blocked by the browser. The binder still works.
  }
};

/**
 * GuideBinder — paperclip guide assistant.
 * Starts large with a speech bubble on the first visit, then docks to the
 * lower-right corner. Clicking starts the tour for the current page.
 */
const GuideBinder = ({ autoDockDelay = 6000, forceHero = false, tourId = null }) => {
  const { t } = useTranslation();
  const location = useLocation();
  const { startTour, activeTourId } = useTour();
  const pageTour = tourId ? { id: tourId } : findTourForPath(location.pathname);
  const [docked, setDocked] = useState(() => !forceHero && readHeroSeen());

  useEffect(() => {
    if (docked) return undefined;
    const timer = setTimeout(() => {
      setDocked(true);
      if (!forceHero) {
        markHeroSeen();
      }
    }, autoDockDelay);
    return () => clearTimeout(timer);
  }, [docked, autoDockDelay, forceHero]);

  if (!pageTour) return null;

  const isHidden = Boolean(activeTourId);

  const handleClick = () => {
    if (!forceHero) {
      markHeroSeen();
    }
    setDocked(true);
    startTour(pageTour.id);
  };

  return (
    <div
      className={`guide-binder ${
        docked ? 'guide-binder--docked' : 'guide-binder--hero'
      }${isHidden ? ' guide-binder--hidden' : ''}`}
    >
      <button
        type="button"
        className="guide-binder__button"
        onClick={handleClick}
        aria-label={t('tour.binder.label')}
        title={t('tour.binder.label')}
      >
        {!docked && (
          <span className="guide-binder__bubble" aria-hidden="true">
            {t('tour.binder.intro')}
          </span>
        )}

        <svg
          className="guide-binder__svg"
          viewBox="0 0 140 200"
          aria-hidden="true"
          focusable="false"
        >
          <g fill="none" strokeLinecap="round" strokeLinejoin="round">
            <path className="guide-binder__wire" d={WIRE_PATH} strokeWidth="11" />
            <path
              className="guide-binder__wire-highlight"
              d={WIRE_PATH}
              strokeWidth="6"
              transform="translate(-0.8 -0.8)"
            />
          </g>

          <g className="guide-binder__brows" fill="none" strokeLinecap="round">
            <path className="guide-binder__brow-edge" d={BROW_LEFT_PATH} strokeWidth="9" />
            <path className="guide-binder__brow-line" d={BROW_LEFT_PATH} strokeWidth="5" />
            <path className="guide-binder__brow-edge" d={BROW_RIGHT_PATH} strokeWidth="9" />
            <path className="guide-binder__brow-line" d={BROW_RIGHT_PATH} strokeWidth="5" />
          </g>

          <g className="guide-binder__eyes">
            <ellipse
              className="guide-binder__eye-white"
              cx="40"
              cy="76"
              rx="19.5"
              ry="22"
              strokeWidth="3"
            />
            <ellipse
              className="guide-binder__eye-white"
              cx="82"
              cy="76"
              rx="19.5"
              ry="22"
              strokeWidth="3"
            />
            <g className="guide-binder__pupils">
              <circle className="guide-binder__pupil" cx="42" cy="77" r="9.5" />
              <circle className="guide-binder__pupil" cx="80" cy="77" r="9.5" />
              <circle className="guide-binder__eye-glint" cx="39" cy="73.5" r="3" />
              <circle className="guide-binder__eye-glint" cx="77" cy="73.5" r="3" />
            </g>
          </g>

          <g className="guide-binder__mouth" fill="none" strokeLinecap="round">
            <path className="guide-binder__mouth-edge" d={MOUTH_PATH} strokeWidth="9" />
            <path className="guide-binder__mouth-line" d={MOUTH_PATH} strokeWidth="5" />
          </g>
        </svg>

        {docked && (
          <span className="guide-binder__label" aria-hidden="true">
            {t('tour.binder.label')}
          </span>
        )}
      </button>
    </div>
  );
};

export default GuideBinder;
