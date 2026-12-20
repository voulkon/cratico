import React, { useCallback, useMemo, useRef, useState } from 'react';
import {
  UNSAFE_LocationContext as LocationContext,
  UNSAFE_NavigationContext as NavigationContext,
  UNSAFE_RouteContext as RouteContext,
} from 'react-router-dom';

const createKey = () => `preview-${Math.random().toString(36).slice(2, 10)}`;

const parseEntry = (entry) => {
  const url = new URL(entry, 'http://preview.local');
  return {
    pathname: url.pathname,
    search: url.search,
    hash: url.hash,
    state: null,
    key: createKey(),
  };
};

/**
 * A lightweight in-memory router built from React Router's context providers.
 * It overrides the surrounding BrowserRouter for the preview subtree without
 * nesting a second <Router>, so preview pages get their own path, params, and
 * navigation history while the dev route stays mounted.
 */
const PreviewRouter = ({ entry, children }) => {
  const [location, setLocation] = useState(() => parseEntry(entry));
  const locationRef = useRef(location);
  locationRef.current = location;

  const historyRef = useRef(null);
  if (!historyRef.current) {
    historyRef.current = { entries: [location], index: 0 };
  }

  const commit = useCallback((nextLocation) => {
    locationRef.current = nextLocation;
    setLocation(nextLocation);
  }, []);

  const resolveTarget = useCallback((to) => {
    const current = locationRef.current;
    if (typeof to === 'string') {
      const url = new URL(
        to,
        `http://preview.local${current.pathname}${current.search}${current.hash}`
      );
      return { pathname: url.pathname, search: url.search, hash: url.hash };
    }
    const pathname = to.pathname !== undefined ? to.pathname : current.pathname;
    let search = to.search !== undefined ? to.search : current.search;
    if (search && !search.startsWith('?')) search = `?${search}`;
    let hash = to.hash !== undefined ? to.hash : current.hash;
    if (hash && !hash.startsWith('#')) hash = `#${hash}`;
    return { pathname, search, hash };
  }, []);

  const navigator = useMemo(() => {
    const navigateTo = (to, state, replace) => {
      const target = resolveTarget(to);
      const history = historyRef.current;
      const nextLocation = {
        ...target,
        state: state ?? null,
        key: createKey(),
      };

      if (replace) {
        history.entries[history.index] = nextLocation;
      } else {
        history.entries = history.entries.slice(0, history.index + 1);
        history.entries.push(nextLocation);
        history.index = history.entries.length - 1;
      }
      commit(nextLocation);
    };

    const go = (delta) => {
      const history = historyRef.current;
      const nextIndex = Math.max(
        0,
        Math.min(history.entries.length - 1, history.index + delta)
      );
      if (nextIndex === history.index) return;
      history.index = nextIndex;
      commit(history.entries[nextIndex]);
    };

    return {
      createHref: (to) => {
        if (typeof to === 'string') return to;
        return `${to.pathname || ''}${to.search || ''}${to.hash || ''}`;
      },
      encodeLocation: (to) => {
        if (typeof to === 'string') {
          const url = new URL(to, 'http://preview.local');
          return { pathname: url.pathname, search: url.search, hash: url.hash };
        }
        return {
          pathname: to.pathname || '',
          search: to.search || '',
          hash: to.hash || '',
        };
      },
      go,
      push: (to, state) => navigateTo(to, state, false),
      replace: (to, state) => navigateTo(to, state, true),
    };
  }, [commit, resolveTarget]);

  const navigationContext = useMemo(
    () => ({
      basename: '/',
      navigator,
      static: false,
      future: {},
    }),
    [navigator]
  );

  const locationContext = useMemo(
    () => ({
      location,
      navigationType: 'POP',
    }),
    [location]
  );

  const routeContext = useMemo(
    () => ({
      outlet: null,
      matches: [],
      isDataRoute: false,
    }),
    []
  );

  return (
    <NavigationContext.Provider value={navigationContext}>
      <LocationContext.Provider value={locationContext}>
        <RouteContext.Provider value={routeContext}>
          {children}
        </RouteContext.Provider>
      </LocationContext.Provider>
    </NavigationContext.Provider>
  );
};

const PreviewCanvas = ({ entry = '/', children }) => (
  <PreviewRouter entry={entry}>{children}</PreviewRouter>
);

export default PreviewCanvas;
