import { useCallback, useEffect, useState } from 'react';

const useInfiniteScroll = ({
  hasMore,
  loading,
  loadingMore,
  onLoadMore,
  threshold = 0,
  rootMargin = '0px 0px 200px 0px',
  enabled = true,
  rootRef = null,
}) => {
  const [sentinel, setSentinel] = useState(null);
  const sentinelRef = useCallback((node) => {
    setSentinel(node);
  }, []);

  useEffect(() => {
    if (!enabled || !sentinel) return undefined;
    if (typeof IntersectionObserver === 'undefined') return undefined;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting && hasMore && !loadingMore && !loading) {
          onLoadMore();
        }
      },
      { threshold, root: rootRef?.current ?? null, rootMargin }
    );

    observer.observe(sentinel);

    return () => {
      observer.disconnect();
    };
  }, [
    enabled,
    sentinel,
    rootRef,
    hasMore,
    loadingMore,
    loading,
    onLoadMore,
    threshold,
    rootMargin,
  ]);

  return { sentinelRef };
};

export default useInfiniteScroll;
