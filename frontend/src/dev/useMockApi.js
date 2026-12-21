import { useEffect, useRef, useState } from 'react';
import apiClient from '../api/client';

const normalizePath = (pathname) => {
  if (!pathname) return '/';
  const withLeadingSlash = pathname.startsWith('/') ? pathname : `/${pathname}`;
  return withLeadingSlash.length > 1 && withLeadingSlash.endsWith('/')
    ? withLeadingSlash.slice(0, -1)
    : withLeadingSlash;
};

export const matchPath = (pattern, pathname) => {
  const patternParts = normalizePath(pattern).split('/').filter(Boolean);
  const pathParts = normalizePath(pathname).split('/').filter(Boolean);

  if (patternParts.length !== pathParts.length) return null;

  const params = {};
  for (let index = 0; index < patternParts.length; index += 1) {
    const patternPart = patternParts[index];
    if (patternPart.startsWith(':')) {
      params[patternPart.slice(1)] = decodeURIComponent(pathParts[index]);
    } else if (patternPart !== pathParts[index]) {
      return null;
    }
  }
  return params;
};

const parseRequestUrl = (config) => {
  const rawUrl = config.url || '';
  const [rawPath, rawQuery = ''] = rawUrl.split('?');
  const query = new URLSearchParams(rawQuery);

  if (config.params) {
    Object.entries(config.params).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        query.set(key, String(value));
      }
    });
  }

  return { pathname: normalizePath(rawPath), query };
};

const buildError = (status, data, config) => {
  const error = new Error(
    data?.error || data?.detail || `Mock request failed with status ${status}`
  );
  error.config = config;
  error.response = {
    status,
    data: data ?? {},
    headers: {},
    config,
  };
  return error;
};

const createMockAdapter = (handlerRef, fallbackRef) => async (config) => {
  const { pathname, query } = parseRequestUrl(config);
  const method = (config.method || 'get').toUpperCase();
  const result = await handlerRef.current({ method, pathname, query, config });

  let response;
  if (result === undefined || result === null) {
    const fallback = fallbackRef.current;
    response =
      typeof fallback === 'function'
        ? fallback({ method, pathname, query, config })
        : fallback;
  } else {
    response = result;
  }

  if (response?.pending) {
    return new Promise(() => {});
  }

  const status = response?.status ?? 200;
  const data = response && 'data' in response ? response.data : {};

  if (status >= 400) {
    throw buildError(status, data, config);
  }

  return {
    data,
    status,
    statusText: 'OK',
    headers: response?.headers ?? {},
    config,
    request: {},
  };
};

const DEFAULT_AUTH_CONFIG = {
  authentication: { required: false, allowlist_enabled: false },
  password_requirements: { min_length: 8 },
  auth_methods: ['django'],
  clerk_publishable_key: null,
  search: { debounce_ms: 300, document_search_enabled: true },
};

const defaultFallback = ({ pathname }) => {
  if (pathname === '/system/config/auth') {
    return { data: DEFAULT_AUTH_CONFIG };
  }
  if (pathname === '/notifications/batches/unread-count') {
    return { data: { unread_count: 0 } };
  }
  if (pathname === '/search/suggestions') {
    return {
      data: {
        query: '',
        results: {
          organizations: [],
          signers: [],
          units: [],
          companies: [],
          company_persons: [],
          documents: [],
        },
        total_count: 0,
      },
    };
  }
  if (pathname === '/search/history/recently-visited') {
    return { data: { visited: [], count: 0 } };
  }
  return { data: {} };
};

/**
 * Installs an axios adapter that answers apiClient requests for the lifetime
 * of the calling dev preview page. Children must not mount until `ready` is
 * true so their initial effects always hit the mock adapter.
 */
export const useMockApi = (handler, fallback = defaultFallback) => {
  const handlerRef = useRef(handler);
  handlerRef.current = handler;

  const fallbackRef = useRef(fallback);
  fallbackRef.current = fallback;

  const [ready, setReady] = useState(false);

  useEffect(() => {
    const previousAdapter = apiClient.defaults.adapter;
    apiClient.defaults.adapter = createMockAdapter(handlerRef, fallbackRef);
    setReady(true);

    return () => {
      apiClient.defaults.adapter = previousAdapter;
    };
  }, []);

  return ready;
};

export default useMockApi;
