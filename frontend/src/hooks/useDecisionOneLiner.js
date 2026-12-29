import { useCallback, useEffect, useRef, useState } from 'react';
import apiClient from '../api/client';
import { getDecisionAIStatus } from '../api/aiApi';
import { createAdaptivePoller } from '../utils/adaptivePolling';

export const isOneLinerInFlight = (attempts = []) =>
  attempts.some((a) => a.status === 'RUNNING' || a.status === 'PENDING');

/**
 * Shared request/polling lifecycle for a decision's AI one-liner.
 *
 * Dispatches POST /ai/decisions/<ref>/one-liner/, refreshes the caller's data
 * when an attempt starts and when it reaches a terminal state, and polls the
 * lightweight status endpoint in between. Also resumes polling when the
 * decision already has a running attempt.
 *
 * Props:
 *   decisionRef  – decision id or ADA used for status polling
 *   requestRef   – optional ref used for the POST (defaults to decisionRef)
 *   attempts     – current one-liner attempts array
 *   refresh      – async () => void; refetches the decision data
 *   errorMessage – fallback alert text when the request fails
 */
export function useDecisionOneLiner({
  decisionRef,
  requestRef = decisionRef,
  attempts = [],
  refresh,
  errorMessage,
}) {
  const [requesting, setRequesting] = useState(false);
  const [awaiting, setAwaiting] = useState(false);
  const baselineRef = useRef(null);
  const lastInFlightRef = useRef(false);
  const timeoutRef = useRef(null);
  const attemptsRef = useRef(attempts);
  const refreshRef = useRef(refresh);

  attemptsRef.current = attempts;
  refreshRef.current = refresh;

  const stopAwaiting = useCallback(() => {
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
    baselineRef.current = null;
    setAwaiting(false);
  }, []);

  useEffect(() => () => {
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
  }, []);

  const requestOneLiner = useCallback(async (force = false, model = null) => {
    const targetRef = requestRef ?? decisionRef;
    if (!targetRef) return undefined;
    try {
      setRequesting(true);
      baselineRef.current = new Set(attemptsRef.current.map((a) => a.id));
      lastInFlightRef.current = false;
      setAwaiting(true);
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      timeoutRef.current = setTimeout(stopAwaiting, 120000);

      const payload = {};
      if (force) payload.force = true;
      if (model) payload.model = model;
      const response = await apiClient.post(
        `/ai/decisions/${targetRef}/one-liner/`,
        payload
      );
      if (response?.data?.status === 'already_completed') {
        stopAwaiting();
      }
      await refreshRef.current?.();
      return response?.data;
    } catch (err) {
      stopAwaiting();
      const code = err?.response?.data?.error || null;
      const detail =
        err?.response?.data?.detail ||
        err?.response?.data?.error ||
        (typeof err === 'string' ? err : null);
      window.dispatchEvent(new CustomEvent('appAlert', {
        detail: { code, message: detail || errorMessage }
      }));
      return undefined;
    } finally {
      setRequesting(false);
    }
  }, [decisionRef, requestRef, errorMessage, stopAwaiting]);

  const shouldPoll = awaiting || isOneLinerInFlight(attempts);
  useEffect(() => {
    if (!shouldPoll || !decisionRef) return undefined;

    return createAdaptivePoller({
      intervals: [2000, 5000, 10000],
      maxDurationMs: 120000,
      poll: async () => {
        let statusData;
        try {
          statusData = await getDecisionAIStatus(decisionRef);
        } catch {
          return true;
        }

        const statusAttempts = statusData?.one_liners || [];
        const inFlight = !!statusData?.one_liner_in_flight;
        const baseline = baselineRef.current;
        const newAttempts = baseline
          ? statusAttempts.filter((a) => !baseline.has(a.id))
          : statusAttempts;
        const hasNewTerminal = newAttempts.some(
          (a) => a.status === 'COMPLETED' || a.status === 'FAILED'
        );
        const runningNow =
          inFlight ||
          newAttempts.some(
            (a) => a.status === 'RUNNING' || a.status === 'PENDING'
          );

        if (runningNow && !lastInFlightRef.current) {
          lastInFlightRef.current = true;
          await refreshRef.current?.();
        } else if (!runningNow) {
          lastInFlightRef.current = false;
        }

        if (baseline) {
          if (hasNewTerminal && !runningNow) {
            stopAwaiting();
            await refreshRef.current?.();
            return false;
          }
          return true;
        }

        if (!inFlight) {
          await refreshRef.current?.();
          return false;
        }
        return true;
      },
    });
  }, [shouldPoll, decisionRef, stopAwaiting]);

  return { requesting, awaiting, requestOneLiner, stopAwaiting };
}
