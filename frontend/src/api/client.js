import axios from 'axios';
import { t } from '../utils/i18n';

// Create a global token getter that will be set by the app
let getAuthToken = null;
let isClerkAuth = false;

export const setTokenGetter = (getter, clerkMode = false) => {
  getAuthToken = getter;
  isClerkAuth = clerkMode;
};

const apiClient = axios.create({
  baseURL: process.env.REACT_APP_API_URL || '/api',
  timeout: 10000,
  headers: {
    'Content-Type': 'application/json',
    // The SPA authenticates with a DRF token, never with the Django session
    // cookie (which may belong to a Django admin login in the same browser).
    'X-Auth-Mode': 'token'
  }
});

// Add interceptors for auth, etc.
apiClient.interceptors.request.use(async config => {
  // Get auth token if available
  if (getAuthToken) {
    try {
      const token = await getAuthToken();
      if (token) {
        // Use Bearer for Clerk JWT, Token for Django token auth
        config.headers.Authorization = isClerkAuth ? `Bearer ${token}` : `Token ${token}`;
      }
    } catch (error) {
      console.error('Error getting auth token:', error);
    }
  }
  return config;
},
  (error) => Promise.reject(error)
);

const DEFER_MAX_RETRIES = 8;

const createCanceledError = () => {
  const error = new Error('canceled');
  error.name = 'CanceledError';
  error.code = 'ERR_CANCELED';
  return error;
};

const notifyDeferState = (config, warming) => {
  if (!config || typeof config.onDeferStateChange !== 'function') return;
  if (config.__deferWarmingNotified === warming) return;
  config.__deferWarmingNotified = warming;
  try {
    config.onDeferStateChange(warming);
  } catch (error) {
    console.error('Error in onDeferStateChange handler:', error);
  }
};

const waitWithSignal = (ms, signal) => new Promise((resolve, reject) => {
  if (signal?.aborted) {
    reject(createCanceledError());
    return;
  }

  const onAbort = () => {
    clearTimeout(timer);
    signal?.removeEventListener('abort', onAbort);
    reject(createCanceledError());
  };

  const timer = setTimeout(() => {
    signal?.removeEventListener('abort', onAbort);
    resolve();
  }, ms);
  signal?.addEventListener('abort', onAbort, { once: true });
});

// Add response interceptor to handle rate limiting and defer-on-miss (202)
apiClient.interceptors.response.use(
  async (response) => {
    // ── Handle defer_on_miss: 202 Accepted → wait and retry ────────
    if (response.status === 202 && response.data?.status === 'warming') {
      const config = response.config;
      notifyDeferState(config, true);

      // Track retry count on the request config
      config.__deferRetryCount = config.__deferRetryCount || 0;

      if (config.__deferRetryCount >= DEFER_MAX_RETRIES) {
        notifyDeferState(config, false);
        return Promise.reject(
          new Error(t('errors.dataTakingTooLong'))
        );
      }
      config.__deferRetryCount++;

      const retryAfter = parseInt(response.headers['retry-after'], 10)
        || response.data?.retry_after
        || 30;

      console.log(
        `[Defer] Data warming in progress (attempt ${config.__deferRetryCount}/${DEFER_MAX_RETRIES}), `
        + `retrying in ${retryAfter}s...`
      );

      try {
        await waitWithSignal(retryAfter * 1000, config.signal);
      } catch (error) {
        notifyDeferState(config, false);
        return Promise.reject(error);
      }

      if (config.signal?.aborted) {
        notifyDeferState(config, false);
        return Promise.reject(createCanceledError());
      }

      return apiClient.request(config);
    }

    notifyDeferState(response.config, false);

    // Store rate limit info for display
    if (response.headers['x-ratelimit-limit']) {
      const rateLimitInfo = {
        limit: parseInt(response.headers['x-ratelimit-limit']),
        remaining: parseInt(response.headers['x-ratelimit-remaining']),
        reset: parseInt(response.headers['x-ratelimit-reset']),
        // Stamped here so consumers can tell fresh data from a stale
        // localStorage entry left over from a previous session.
        updatedAt: Date.now()
      };

      // Store in localStorage or context for UI display
      localStorage.setItem('rateLimitInfo', JSON.stringify(rateLimitInfo));

      // Dispatch event for components to listen to
      window.dispatchEvent(new CustomEvent('rateLimitUpdate', { detail: rateLimitInfo }));
    }

    return response;
  },
  (error) => {
    notifyDeferState(error.config, false);

    if (error.response?.status === 429) {
      // Rate limit exceeded
      const resetTime = error.response.headers['x-ratelimit-reset'];
      const resetDate = new Date(resetTime * 1000);

      // Create enhanced error with rate limit info
      const rateLimitError = new Error('Rate limit exceeded');
      rateLimitError.isRateLimit = true;
      rateLimitError.resetTime = resetDate;
      rateLimitError.message = error.response.data.error || error.response.data || 'Rate limit exceeded';

      // Dispatch event for global handling
      window.dispatchEvent(new CustomEvent('rateLimitExceeded', {
        detail: {
          resetTime: resetDate,
          message: rateLimitError.message
        }
      }));

      return Promise.reject(rateLimitError);
    }

    if (error.response?.status === 401) {
      // An expired/revoked Django token must not stay in storage or state.
      if (!isClerkAuth && localStorage.getItem('django_auth_token')) {
        localStorage.removeItem('django_auth_token');
        window.dispatchEvent(new CustomEvent('djangoAuthExpired'));
      }

      // Dispatch event for global handling
      window.dispatchEvent(new CustomEvent('authRequired', {
        detail: {
          message: 'Please sign in to access this feature'
        }
      }));

      return Promise.reject(error);
    }

    return Promise.reject(error);
  }
);

export default apiClient;
