import { useEffect, useState } from 'react';
import { getModelPreference } from '../api/aiApi';

/**
 * Returns the user's "skip AI confirmation" preference.
 * Disabled while the caller has no authenticated session yet.
 */
export function useSkipAiConfirmation(enabled = true) {
  const [skip, setSkip] = useState(false);

  useEffect(() => {
    if (!enabled) return undefined;
    let cancelled = false;
    getModelPreference()
      .then((pref) => {
        if (!cancelled && pref?.skip_ai_confirmation) setSkip(true);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return skip;
}
