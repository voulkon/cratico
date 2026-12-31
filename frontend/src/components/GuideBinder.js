import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import { useTour } from '../tour/TourContext';
import { findTourForPath } from '../tour/tours';
import {
  GUIDE_BINDER_RESTORE_EVENT,
  markBinderDismissed,
  readBinderDismissed,
} from '../tour/guideBinderState';
import './GuideBinder.css';

const HERO_SEEN_KEY = 'crat.tour.binder.v1.seen';
const BINDER_POSITION_KEY = 'crat.tour.binder.v1.position';
const EDGE_MARGIN = 8;
const DRAG_THRESHOLD = 6;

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

const readPosition = () => {
  try {
    const raw = localStorage.getItem(BINDER_POSITION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (Number.isFinite(parsed?.left) && Number.isFinite(parsed?.top)) {
      return { left: parsed.left, top: parsed.top };
    }
  } catch (error) {
    // Storage can be blocked by the browser. The binder still works.
  }
  return null;
};

const writePosition = (position) => {
  try {
    localStorage.setItem(BINDER_POSITION_KEY, JSON.stringify(position));
  } catch (error) {
    // Storage can be blocked by the browser. The binder still works.
  }
};

/**
 * GuideBinder — paperclip guide assistant.
 * Starts large with a speech bubble on the first visit, then docks to the
 * lower-right corner. Clicking starts the tour for the current page. The
 * binder can be dragged around the screen and dismissed with the close button.
 */
const GuideBinder = ({ autoDockDelay = 6000, forceHero = false, tourId = null }) => {
  const { t } = useTranslation();
  const location = useLocation();
  const { startTour, activeTourId } = useTour();
  const pageTour = tourId ? { id: tourId } : findTourForPath(location.pathname, t);
  const binderRef = useRef(null);
  const dragRef = useRef(null);
  const dragEndedAtRef = useRef(0);
  const [docked, setDocked] = useState(() => !forceHero && readHeroSeen());
  const [position, setPosition] = useState(() => (forceHero ? null : readPosition()));
  const [dismissed, setDismissed] = useState(() => (forceHero ? false : readBinderDismissed()));
  const [isDragging, setIsDragging] = useState(false);

  const clampPosition = useCallback((left, top) => {
    const node = binderRef.current;
    const width = node?.offsetWidth || 60;
    const height = node?.offsetHeight || 90;
    const maxLeft = Math.max(EDGE_MARGIN, window.innerWidth - width - EDGE_MARGIN);
    const maxTop = Math.max(EDGE_MARGIN, window.innerHeight - height - EDGE_MARGIN);
    return {
      left: Math.min(Math.max(left, EDGE_MARGIN), maxLeft),
      top: Math.min(Math.max(top, EDGE_MARGIN), maxTop),
    };
  }, []);

  useEffect(() => {
    if (docked || isDragging) return undefined;
    const timer = setTimeout(() => {
      setDocked(true);
      if (!forceHero) {
        markHeroSeen();
      }
    }, autoDockDelay);
    return () => clearTimeout(timer);
  }, [docked, autoDockDelay, forceHero, isDragging]);

  useEffect(() => {
    const onRestore = () => {
      setDismissed(false);
      setDocked(true);
      if (!forceHero) {
        markHeroSeen();
      }
    };
    window.addEventListener(GUIDE_BINDER_RESTORE_EVENT, onRestore);
    return () => window.removeEventListener(GUIDE_BINDER_RESTORE_EVENT, onRestore);
  }, [forceHero]);

  const hasPosition = position !== null;
  useEffect(() => {
    if (!hasPosition) return undefined;
    const onResize = () => {
      setPosition((current) => {
        if (!current) return current;
        const next = clampPosition(current.left, current.top);
        if (next.left === current.left && next.top === current.top) {
          return current;
        }
        writePosition(next);
        return next;
      });
    };
    onResize();
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [hasPosition, clampPosition]);

  if (!pageTour || dismissed) return null;

  const isHidden = Boolean(activeTourId);

  const handleClick = () => {
    if (Date.now() - dragEndedAtRef.current < 250) return;
    if (!forceHero) {
      markHeroSeen();
    }
    setDocked(true);
    startTour(pageTour.id);
  };

  const handleDismiss = (event) => {
    event.stopPropagation();
    markBinderDismissed();
    setDismissed(true);
  };

  const handlePointerDown = (event) => {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    const node = binderRef.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      startLeft: rect.left,
      startTop: rect.top,
      moved: false,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const handlePointerMove = (event) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    drag.lastX = event.clientX;
    drag.lastY = event.clientY;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
    if (!drag.moved) {
      drag.moved = true;
      setIsDragging(true);
    }
    event.preventDefault();
    setPosition(clampPosition(drag.startLeft + dx, drag.startTop + dy));
  };

  const finishDrag = (event) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    dragRef.current = null;
    if (!drag.moved) return;
    const clientX = event.type === 'pointercancel' ? drag.lastX : event.clientX;
    const clientY = event.type === 'pointercancel' ? drag.lastY : event.clientY;
    const next = clampPosition(
      drag.startLeft + (clientX - drag.startX),
      drag.startTop + (clientY - drag.startY)
    );
    dragEndedAtRef.current = Date.now();
    setPosition(next);
    writePosition(next);
    setIsDragging(false);
    setDocked(true);
    if (!forceHero) {
      markHeroSeen();
    }
  };

  const style = position
    ? {
        left: `${position.left}px`,
        top: `${position.top}px`,
        right: 'auto',
        bottom: 'auto',
        transform: 'none',
      }
    : undefined;

  return (
    <div
      ref={binderRef}
      className={`guide-binder ${
        docked ? 'guide-binder--docked' : 'guide-binder--hero'
      }${isHidden ? ' guide-binder--hidden' : ''}${
        isDragging ? ' guide-binder--dragging' : ''
      }`}
      style={style}
    >
      <button
        type="button"
        className="guide-binder__button"
        onClick={handleClick}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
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

      <button
        type="button"
        className="guide-binder__dismiss"
        onClick={handleDismiss}
        aria-label={t('tour.binder.dismiss')}
        title={t('tour.binder.dismiss')}
      >
        ×
      </button>
    </div>
  );
};

export default GuideBinder;
