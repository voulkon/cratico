import { useCallback, useEffect, useRef } from 'react';
import { useLocation, useNavigationType } from 'react-router-dom';

const WINDOW_PREFIX = 'scroll:window:';
const INNER_PREFIX = 'scroll:inner:';
const INNER_SELECTORS = ['.decisions-list--scrollable', '.counterparts-scroll-container'];
const RESTORE_TIMEOUT_MS = 15000;

const windowKey = (key) => `${WINDOW_PREFIX}${key}`;
const innerKey = (key, selector) => `${INNER_PREFIX}${key}:${selector}`;

const safeGet = (key) => {
  try {
    return window.sessionStorage.getItem(key);
  } catch (error) {
    return null;
  }
};

const safeSet = (key, value) => {
  try {
    window.sessionStorage.setItem(key, String(value));
  } catch (error) {
    // sessionStorage can be unavailable (private mode, quota); ignore.
  }
};

/**
 * Remembers page and inner-container scroll positions per history entry and
 * restores them after SPA back/forward navigation. Restoration keeps retrying
 * while async content grows the page (for example after a loading placeholder
 * is replaced by data).
 *
 * Render once inside the Router.
 */
const ScrollManager = () => {
  const location = useLocation();
  const navigationType = useNavigationType();
  const currentKeyRef = useRef(location.key);
  const previousPathnameRef = useRef(location.pathname);
  const positionsRef = useRef({});

  const persist = useCallback((key) => {
    if (!key) return;
    const position = positionsRef.current[key];
    if (!position) return;
    safeSet(windowKey(key), position.window || 0);
    INNER_SELECTORS.forEach((selector) => {
      safeSet(innerKey(key, selector), position.inner?.[selector] || 0);
    });
  }, []);

  // Continuously track scroll positions for the current history entry.
  useEffect(() => {
    const bucketFor = (key) => {
      if (!positionsRef.current[key]) {
        positionsRef.current[key] = { window: 0, inner: {} };
      }
      return positionsRef.current[key];
    };

    const onScroll = (event) => {
      const key = currentKeyRef.current;
      if (!key) return;
      const bucket = bucketFor(key);
      const target = event.target;

      if (target === document || target === window || target === document.documentElement) {
        bucket.window = window.scrollY || window.pageYOffset || 0;
      } else if (target?.matches) {
        for (const selector of INNER_SELECTORS) {
          if (target.matches(selector)) {
            bucket.inner[selector] = target.scrollTop;
            break;
          }
        }
      }
    };

    const onPageHide = () => persist(currentKeyRef.current);
    const previousRestoration = window.history?.scrollRestoration;

    if (window.history) {
      window.history.scrollRestoration = 'manual';
    }

    window.addEventListener('scroll', onScroll, { passive: true });
    document.addEventListener('scroll', onScroll, true);
    window.addEventListener('pagehide', onPageHide);

    return () => {
      window.removeEventListener('scroll', onScroll);
      document.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('pagehide', onPageHide);
      if (window.history) {
        window.history.scrollRestoration = previousRestoration || 'auto';
      }
      persist(currentKeyRef.current);
    };
  }, [persist]);

  // Restore scroll when the history entry changes.
  useEffect(() => {
    const previousKey = currentKeyRef.current;
    const previousPathname = previousPathnameRef.current;
    previousPathnameRef.current = location.pathname;

    // Same-page URL replacements (filters, sort, search) must not reset the
    // scroll position or flash the page back to the top.
    if (navigationType === 'REPLACE' && previousPathname === location.pathname) {
      if (previousKey !== location.key) {
        positionsRef.current[location.key] = positionsRef.current[previousKey] || {
          window: window.scrollY || window.pageYOffset || 0,
          inner: {},
        };
      }
      currentKeyRef.current = location.key;
      return undefined;
    }

    if (previousKey && previousKey !== location.key) {
      persist(previousKey);
    }
    currentKeyRef.current = location.key;

    const targetY = Math.max(0, Number(safeGet(windowKey(location.key))) || 0);
    const innerTargets = {};
    INNER_SELECTORS.forEach((selector) => {
      const raw = safeGet(innerKey(location.key, selector));
      const value = Number(raw);
      if (raw != null && Number.isFinite(value) && value > 0) {
        innerTargets[selector] = value;
      }
    });

    const hasSavedPosition = targetY > 0 || Object.keys(innerTargets).length > 0;
    if (!hasSavedPosition) {
      // New history entry: start at the top.
      const currentY = window.scrollY || window.pageYOffset || 0;
      if (currentY > 0 && typeof window.scrollTo === 'function') {
        window.scrollTo(0, 0);
      }
      return undefined;
    }

    let cancelled = false;
    let timeoutId = null;
    let resizeObserver = null;
    let mutationObserver = null;
    let rafIds = [];

    const isWindowRestored = () => {
      if (targetY <= 0) return true;
      const currentY = window.scrollY || window.pageYOffset || 0;
      return Math.abs(currentY - targetY) <= 1;
    };

    const remainingInnerTargets = () => Object.keys(innerTargets).filter((selector) => {
      const element = document.querySelector(selector);
      if (!element) return true;
      return Math.abs(element.scrollTop - innerTargets[selector]) > 1;
    });

    const cleanup = () => {
      cancelled = true;
      if (timeoutId != null) clearTimeout(timeoutId);
      if (mutationObserver) mutationObserver.disconnect();
      if (resizeObserver) resizeObserver.disconnect();
      if (typeof window.cancelAnimationFrame === 'function') {
        rafIds.forEach((id) => window.cancelAnimationFrame(id));
      }
      rafIds = [];
      window.removeEventListener('wheel', cleanup);
      window.removeEventListener('touchstart', cleanup);
      window.removeEventListener('keydown', cleanup);
    };

    const attempt = () => {
      if (cancelled) return;
      if (targetY > 0 && typeof window.scrollTo === 'function') {
        window.scrollTo(0, targetY);
      }
      Object.entries(innerTargets).forEach(([selector, top]) => {
        const element = document.querySelector(selector);
        if (element) {
          element.scrollTop = top;
        }
      });
      if (isWindowRestored() && remainingInnerTargets().length === 0) {
        cleanup();
      }
    };

    const scheduleAttempt = () => {
      if (cancelled) return;
      if (typeof window.requestAnimationFrame === 'function') {
        const id = window.requestAnimationFrame(() => {
          rafIds = rafIds.filter((rafId) => rafId !== id);
          attempt();
        });
        rafIds.push(id);
      } else {
        attempt();
      }
    };

    if (typeof MutationObserver !== 'undefined' && document.body) {
      mutationObserver = new MutationObserver(scheduleAttempt);
      mutationObserver.observe(document.body, { childList: true, subtree: true });
    }
    if (typeof ResizeObserver !== 'undefined' && document.body) {
      resizeObserver = new ResizeObserver(scheduleAttempt);
      resizeObserver.observe(document.body);
    }

    // Any direct user input cancels automatic restoration so we never fight
    // the user while data is still loading.
    window.addEventListener('wheel', cleanup, { passive: true });
    window.addEventListener('touchstart', cleanup, { passive: true });
    window.addEventListener('keydown', cleanup);

    scheduleAttempt();
    timeoutId = setTimeout(cleanup, RESTORE_TIMEOUT_MS);

    return cleanup;
  }, [location.key, location.pathname, navigationType, persist]);

  return null;
};

export default ScrollManager;
