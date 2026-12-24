const DEFAULT_INTERVALS_MS = [2000, 5000, 10000];

/**
 * Adaptive polling with backoff and tab-visibility pause.
 *
 * `poll` is called immediately and then after each backoff interval until it
 * returns `false`, the max duration elapses, or the returned cleanup runs.
 * While `document.hidden` is true no requests are made; polling resumes
 * immediately when the tab becomes visible again.
 */
export const createAdaptivePoller = ({
  poll,
  intervals = DEFAULT_INTERVALS_MS,
  maxDurationMs = 120000,
}) => {
  let cancelled = false;
  let timer = null;
  let inFlight = false;
  let attempt = 0;
  const startedAt = Date.now();

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const schedule = () => {
    if (cancelled || document.hidden) return;
    if (Date.now() - startedAt >= maxDurationMs) return;
    const delay = intervals[Math.min(attempt - 1, intervals.length - 1)];
    timer = setTimeout(run, delay);
  };

  const run = async () => {
    timer = null;
    if (cancelled || inFlight || document.hidden) return;
    if (Date.now() - startedAt >= maxDurationMs) return;

    inFlight = true;
    let keepGoing = true;
    try {
      keepGoing = await poll(attempt);
    } catch {
      keepGoing = true;
    }
    inFlight = false;
    attempt += 1;
    if (!cancelled && keepGoing !== false) {
      schedule();
    }
  };

  const handleVisibilityChange = () => {
    if (cancelled || inFlight || document.hidden || timer !== null) return;
    run();
  };

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', handleVisibilityChange);
  }

  run();

  return () => {
    cancelled = true;
    clearTimer();
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    }
  };
};

export default createAdaptivePoller;
