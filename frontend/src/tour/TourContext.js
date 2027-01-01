import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { driver } from 'driver.js';
import 'driver.js/dist/driver.css';
import './Tour.css';
import { useTranslation } from '../contexts/TranslationContext';
import { TOURS, findTourForPath } from './tours';

const noop = () => false;

const TourContext = createContext({
  activeTourId: null,
  startTour: noop,
  startTourForPath: noop,
  replayTour: noop,
  stopTour: () => {},
  isTourCompleted: () => false,
});

export const useTour = () => useContext(TourContext);

const storageKey = (tour) => `crat.tour.${tour.id}.v${tour.version}`;

export const isTourCompleted = (tour) => {
  try {
    return localStorage.getItem(storageKey(tour)) === '1';
  } catch (error) {
    return false;
  }
};

const markTourCompleted = (tour) => {
  try {
    localStorage.setItem(storageKey(tour), '1');
  } catch (error) {
    // Storage can be blocked by the browser. The tour still works.
  }
};

const clearTourCompleted = (tour) => {
  try {
    localStorage.removeItem(storageKey(tour));
  } catch (error) {
    // Storage can be blocked by the browser.
  }
};

export const TourProvider = ({ children }) => {
  const { t } = useTranslation();
  const driverRef = useRef(null);
  const [activeTourId, setActiveTourId] = useState(null);

  const stopTour = useCallback(() => {
    const current = driverRef.current;
    driverRef.current = null;
    setActiveTourId(null);
    if (current) {
      current.destroy();
    }
  }, []);

  useEffect(
    () => () => {
      driverRef.current?.destroy();
      driverRef.current = null;
    },
    []
  );

  const startTour = useCallback(
    (tourId) => {
      const tour = TOURS[tourId];
      if (!tour) return false;

      if (driverRef.current) {
        driverRef.current.destroy();
        driverRef.current = null;
      }

      const steps = (tour.getSteps ? tour.getSteps(t) : [])
        .filter((step) => document.querySelector(step.target))
        .map((step) => ({
          element: step.target,
          ...(step.advanceOn !== undefined ? { advanceOn: step.advanceOn } : {}),
          ...(step.advanceDelay !== undefined ? { advanceDelay: step.advanceDelay } : {}),
          ...(step.waitForElement !== undefined ? { waitForElement: step.waitForElement } : {}),
          popover: {
            title: step.title,
            description: step.body,
            ...(step.popover || {}),
          },
        }));

      if (steps.length === 0) {
        setActiveTourId(null);
        return false;
      }

      const driverObj = driver({
        steps,
        popoverClass: 'crat-tour',
        overlayColor: 'var(--overlay-backdrop)',
        overlayOpacity: 1,
        stagePadding: 6,
        stageRadius: 8,
        smoothScroll: true,
        skipMissingElement: true,
        showProgress: steps.length > 1,
        progressText: '{{current}} / {{total}}',
        nextBtnText: t('tour.next'),
        prevBtnText: t('tour.back'),
        doneBtnText: t('tour.done'),
        onDestroyed: () => {
          if (driverRef.current === driverObj) {
            driverRef.current = null;
            setActiveTourId(null);
          }
          markTourCompleted(tour);
        },
      });

      driverRef.current = driverObj;
      setActiveTourId(tourId);
      markTourCompleted(tour);
      driverObj.drive();
      return true;
    },
    [t]
  );

  const startTourForPath = useCallback(
    (pathname) => {
      const tour = findTourForPath(pathname, t);
      return tour ? startTour(tour.id) : false;
    },
    [startTour, t]
  );

  const replayTour = useCallback(
    (tourId) => {
      const tour = TOURS[tourId];
      if (!tour) return false;
      clearTourCompleted(tour);
      return startTour(tourId);
    },
    [startTour]
  );

  const value = useMemo(
    () => ({
      activeTourId,
      startTour,
      startTourForPath,
      replayTour,
      stopTour,
      isTourCompleted: (tourId) => {
        const tour = TOURS[tourId];
        return tour ? isTourCompleted(tour) : false;
      },
    }),
    [activeTourId, startTour, startTourForPath, replayTour, stopTour]
  );

  return <TourContext.Provider value={value}>{children}</TourContext.Provider>;
};

export const useAutoTour = (tourId, enabled) => {
  const { startTour } = useTour();
  const startedRef = useRef(false);

  useEffect(() => {
    if (!enabled || startedRef.current) return undefined;
    const tour = TOURS[tourId];
    if (!tour || tour.autoStart === false || isTourCompleted(tour)) return undefined;

    startedRef.current = true;
    const frame = requestAnimationFrame(() => {
      startTour(tourId);
    });
    return () => cancelAnimationFrame(frame);
  }, [enabled, tourId, startTour]);
};
