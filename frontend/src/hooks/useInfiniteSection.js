import { useState, useEffect, useCallback, useRef } from 'react';
import apiClient from '../api/client';
import useInfiniteScroll from './useInfiniteScroll';

const defaultGetResults = (data) => data.results || [];
const defaultGetTotalCount = (data) => data.pagination?.total_count ?? 0;
const defaultGetHasMore = (data) => data.pagination?.has_next ?? false;

/**
 * Shared paginated data loader for dashboard sections.
 *
 * Handles offset-based fetching, append pagination, reset on date-range
 * changes, stale-response guards, and the infinite-scroll sentinel. Callers
 * only provide the endpoint and how to read results/totals from the payload.
 */
const useInfiniteSection = ({
  dateRange,
  endpoint,
  pageSize,
  getResults = defaultGetResults,
  getTotalCount = defaultGetTotalCount,
  getHasMore = defaultGetHasMore,
  errorLabel = 'Error fetching section',
  active = true,
}) => {
  const [results, setResults] = useState([]);
  const [totalCount, setTotalCount] = useState(0);
  const [hasMore, setHasMore] = useState(true);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState(null);

  const offsetRef = useRef(0);
  const requestIdRef = useRef(0);
  const loadedKeyRef = useRef(null);

  const startDate = dateRange?.start_date ?? '';
  const endDate = dateRange?.end_date ?? '';
  const rangeKey = `${startDate}|${endDate}`;

  useEffect(() => () => {
    requestIdRef.current += 1;
  }, []);

  const fetchPage = useCallback(async (offset, append = false) => {
    const requestId = requestIdRef.current + 1;
    requestIdRef.current = requestId;
    const isCurrent = () => requestIdRef.current === requestId;

    try {
      if (append) {
        setLoadingMore(true);
      } else {
        setLoading(true);
        setLoadingMore(false);
        setError(null);
      }

      const response = await apiClient.get(
        `${endpoint}?start_date=${startDate}&end_date=${endDate}&limit=${pageSize}&offset=${offset}`
      );
      if (!isCurrent()) return;

      const data = response.data || {};
      const pageItems = getResults(data) || [];

      if (append) {
        setResults(prev => [...prev, ...pageItems]);
      } else {
        setResults(pageItems);
      }
      offsetRef.current = offset;

      setTotalCount(getTotalCount(data, pageItems));
      setHasMore(getHasMore(data, offset, pageItems, pageSize));
    } catch (err) {
      if (!isCurrent()) return;
      console.error(errorLabel, err);
      if (!append) setError(err.response?.data?.error || err.message);
    } finally {
      if (isCurrent()) {
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }, [startDate, endDate, endpoint, pageSize, getResults, getTotalCount, getHasMore, errorLabel]);

  useEffect(() => {
    offsetRef.current = 0;
    requestIdRef.current += 1;
    loadedKeyRef.current = null;
    setResults([]);
    setTotalCount(0);
    setHasMore(true);
    setError(null);
    setLoadingMore(false);

    if (!startDate || !endDate) {
      setLoading(false);
      return undefined;
    }

    setLoading(true);

    return () => {
      requestIdRef.current += 1;
    };
    // eslint-disable-next-line no-restricted-syntax
  }, [startDate, endDate]);

  useEffect(() => {
    if (!active || !startDate || !endDate) return undefined;
    if (loadedKeyRef.current === rangeKey) return undefined;
    loadedKeyRef.current = rangeKey;
    fetchPage(0, false);
    return undefined;
    // eslint-disable-next-line no-restricted-syntax
  }, [active, rangeKey, startDate, endDate, fetchPage]);

  const loadMore = useCallback(() => {
    if (active && hasMore && !loadingMore && !loading) {
      fetchPage(offsetRef.current + pageSize, true);
    }
  }, [active, hasMore, loadingMore, loading, pageSize, fetchPage]);

  const { sentinelRef } = useInfiniteScroll({
    hasMore,
    loading,
    loadingMore,
    onLoadMore: loadMore,
  });

  return {
    results,
    totalCount,
    hasMore,
    loading,
    loadingMore,
    error,
    loadMore,
    sentinelRef,
  };
};

export default useInfiniteSection;
