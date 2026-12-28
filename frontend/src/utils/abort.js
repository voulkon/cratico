/**
 * True when an error came from an aborted fetch (AbortController) or axios
 * cancellation. Callers should ignore these instead of showing an error.
 */
export const isAbortError = (error) => {
  if (!error) return false;
  return (
    error.name === 'CanceledError' ||
    error.name === 'AbortError' ||
    error.code === 'ERR_CANCELED' ||
    error.message === 'canceled'
  );
};
