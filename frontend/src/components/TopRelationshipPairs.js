import React, { useState, useEffect, useRef, useCallback, useContext, createContext } from 'react';
import { useNavigate } from 'react-router-dom';
import apiClient from '../api/client';
import { useTranslation } from '../contexts/TranslationContext';
import { isAbortError } from '../utils/abort';
import { OrganizationIcon, EntityIcon } from './Icons';
import CounterpartStats from './CounterpartStats';
import CollapsibleCard from './CollapsibleCard';
import useInfiniteScroll from '../hooks/useInfiniteScroll';
import './TopCounterparts.css'; // Reuse the same styles

// Import DateRangeContext if available; fall back to a dummy context
// so useContext is always called unconditionally (rules-of-hooks).
let DateRangeContext;
try {
  DateRangeContext = require('../contexts/DateRangeContext').DateRangeContext;
} catch (e) {
  DateRangeContext = createContext(); // dummy — useContext will return undefined
}

/**
 * Component to display top Org×Entity relationship pairs
 * Supports both general relationships and direct assignments
 * Can work standalone or with DateRangeContext
 */
const TopRelationshipPairs = ({
  dateRange: propDateRange, // Optional: override context date range
  limit = 20, // Items per page
  showDirectAssignmentsToggle = true,
  defaultDirectAssignmentsOnly = true,
  enableInfiniteScroll = true, // Enable/disable infinite scrolling
  className = '', // Optional: additional class for grid integration
  collapsible = false, // If true, section header acts as a collapse toggle
  defaultCollapsed = false, // Initial collapsed state (only when collapsible)
}) => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  // useContext always called unconditionally; returns undefined when provider is absent
  const contextDateRange = useContext(DateRangeContext)?.dateRange;

  // Use prop dateRange if provided, otherwise fall back to context
  const dateRange = propDateRange || contextDateRange;
  // Use scalar keys so a referentially-new inline object does not refetch.
  const startDate = dateRange?.start_date ?? '';
  const endDate = dateRange?.end_date ?? '';

  const [results, setResults] = useState([]);
  const [totalCount, setTotalCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [warming, setWarming] = useState(false);
  const [error, setError] = useState(null);
  const [directAssignmentsOnly, setDirectAssignmentsOnly] = useState(defaultDirectAssignmentsOnly);
  const [hasMore, setHasMore] = useState(true);
  const [sectionCollapsed, setSectionCollapsed] = useState(defaultCollapsed);

  const offsetRef = useRef(0);
  const abortRef = useRef(null);
  const scrollContainerRef = useRef(null);

  // Fetch function that can be called for initial load and pagination
  const fetchTopPairs = useCallback(async (currentOffset, isLoadingMore = false) => {
    if (!startDate || !endDate) {
      setLoading(false);
      setLoadingMore(false);
      setWarming(false);
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const isCurrent = () => abortRef.current === controller && !controller.signal.aborted;

    try {
      if (isLoadingMore) {
        setLoadingMore(true);
      } else {
        setLoading(true);
        setWarming(false);
      }
      setError(null);

      const requestConfig = {
        signal: controller.signal,
        onDeferStateChange: (isWarming) => {
          if (isCurrent()) setWarming(isWarming);
        },
      };

      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
        limit: limit.toString(),
        offset: currentOffset.toString(),
      });

      let response;

      if (directAssignmentsOnly) {
        // Use direct assignments endpoint
        response = await apiClient.get(`/direct-assignments/top-pairs/?${params}`, requestConfig);
        if (!isCurrent()) return;

        const newResults = (response.data.results || []).map(item => ({
          'decision__organization__uid': item.organization.uid,
          'decision__organization__label': item.organization.label,
          'entity__afm': item.entity.afm,
          'entity__name': item.entity.name,
          'entity__entity_type': item.entity.entity_type,
          'total_amount': parseFloat(item.total_amount),
          'decision_count': item.decision_count
        }));

        // The direct-assignments endpoint does not return a total count, so
        // infer hasMore from whether the page was full.
        const receivedCount = newResults.length;
        setHasMore(receivedCount === limit);

        if (isLoadingMore) {
          setResults(prev => [...prev, ...newResults]);
        } else {
          setResults(newResults);
          setTotalCount(receivedCount); // Update as we go
        }
      } else {
        // Use general relationships endpoint
        response = await apiClient.get(`/explore/temporal/top-relationships/?${params}`, requestConfig);
        if (!isCurrent()) return;

        // Map general-endpoint keys to the same shape the render code expects
        const newResults = (response.data.results || []).map(item => ({
          'decision__organization__uid': item.organization_uid,
          'decision__organization__label': item.organization_label,
          'entity__afm': item.entity_afm,
          'entity__name': item.entity_name,
          'entity__entity_type': item.entity_type,
          'total_amount': parseFloat(item.total_amount),
          'decision_count': item.decision_count
        }));
        const total = response.data.pagination?.total_count ?? 0;

        setTotalCount(total);
        setHasMore(currentOffset + newResults.length < total);

        if (isLoadingMore) {
          setResults(prev => [...prev, ...newResults]);
        } else {
          setResults(newResults);
        }
      }
    } catch (err) {
      if (isAbortError(err) || !isCurrent()) return;
      console.error('Error fetching top relationship pairs:', err);
      setError(err.message);
    } finally {
      if (isCurrent()) {
        setLoading(false);
        setLoadingMore(false);
        setWarming(false);
      }
    }
  }, [startDate, endDate, limit, directAssignmentsOnly]);

  // Reset state and fetch when filters or date range change
  useEffect(() => {
    offsetRef.current = 0;
    abortRef.current?.abort();
    setResults([]);
    setTotalCount(0);
    setHasMore(true);
    setError(null);
    setWarming(false);

    if (!startDate || !endDate) {
      setLoading(false);
      setLoadingMore(false);
      return undefined;
    }

    fetchTopPairs(0, false);

    return () => {
      abortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startDate, endDate, limit, directAssignmentsOnly]);

  // Load more function
  const loadMore = useCallback(() => {
    if (!loadingMore && hasMore && !loading) {
      const newOffset = offsetRef.current + limit;
      offsetRef.current = newOffset;
      fetchTopPairs(newOffset, true);
    }
  }, [loadingMore, hasMore, loading, limit, fetchTopPairs]);

  const { sentinelRef } = useInfiniteScroll({
    hasMore,
    loading,
    loadingMore,
    onLoadMore: loadMore,
    enabled: enableInfiniteScroll,
    rootRef: enableInfiniteScroll ? scrollContainerRef : null,
  });

  const handlePairClick = (pair) => {
    // Navigate to relationship page
    const orgUid = pair['decision__organization__uid'];
    const entityAfm = pair['entity__afm'];
    navigate(
      `/relationship/entity/${entityAfm}/org/${orgUid}?start_date=${startDate}&end_date=${endDate}`
    );
  };

  const rootClass = ['top-counterparts-section', className].filter(Boolean).join(' ');
  const preparingMessage = t('common.preparingData');
  const loadingMessage = warming
    ? preparingMessage
    : `${t('common.loading')}...`;

  const toggleControl = showDirectAssignmentsToggle ? (
    <div className="top-pairs-toolbar">
      <label className="toggle-switch">
        <input
          type="checkbox"
          checked={directAssignmentsOnly}
          onChange={(e) => setDirectAssignmentsOnly(e.target.checked)}
        />
        <span className="toggle-slider"></span>
        <span className="toggle-label">
          {t('filters.directAssignmentsOnly') || 'Direct Assignments Only'}
        </span>
      </label>
    </div>
  ) : null;

  const renderBody = () => {
    if (loading) {
      return <div className="counterparts-loading">{loadingMessage}</div>;
    }

    if (error || !results || results.length === 0) {
      return (
        <div className="counterparts-loading">
          {error
            ? `${t('common.error') || 'Error'}: ${error}`
            : t('common.noResults') || 'No results found for this filter.'}
        </div>
      );
    }

    return (
      <>
        <div className="counterparts-info">
          <span className="info-text">
            {directAssignmentsOnly || !totalCount
              ? `${results.length} ${t('relationships.pairs') || 'pairs'}`
              : `${results.length} ${t('common.of')} ${totalCount}`
            }
          </span>
        </div>

        <div ref={scrollContainerRef} className="counterparts-scroll-container">
          {results.map((pair, index) => {
            const orgUid = pair['decision__organization__uid'];
            const orgLabel = pair['decision__organization__label'];
            const entityAfm = pair['entity__afm'];
            const entityName = pair['entity__name'];

            return (
              <button
                key={`${orgUid}-${entityAfm}-${index}`}
                className="counterpart-card relationship-pair-card"
                onClick={() => handlePairClick(pair)}
              >
                <div className="counterpart-header">
                  <span className="counterpart-rank">#{index + 1}</span>
                  <div className="pair-names">
                    <div className="pair-org">
                      <span className="pair-label">
                        <OrganizationIcon size={16} className="pair-icon" />
                        <span className="pair-label-text" title={orgLabel}>{orgLabel}</span>
                      </span>
                    </div>
                    <div className="pair-connector">⇄</div>
                    <div className="pair-entity">
                      <span className="pair-label">
                        <EntityIcon size={16} className="pair-icon" />
                        <span className="pair-label-text" title={entityName}>{entityName}</span>
                      </span>
                      <div className="pair-entity-details">
                        <span className="pair-id">{t('relationships.afmLabel')}: {entityAfm}</span>
                        {pair['entity__entity_type'] && (
                          <span className="pair-entity-type">{pair['entity__entity_type']}</span>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
                <CounterpartStats
                  totalAmount={pair.total_amount}
                  decisionCount={pair.decision_count}
                />
              </button>
            );
          })}

          {/* Loading indicator for pagination */}
          {loadingMore && (
            <div className="counterparts-loading-more">
              <div className="spinner-small"></div>
              <span>
                {warming ? preparingMessage : (t('common.loadingMore') || 'Loading more...')}
              </span>
            </div>
          )}

          {/* Infinite scroll trigger */}
          {enableInfiniteScroll && hasMore && !loadingMore && (
            <div ref={sentinelRef} className="scroll-sentinel" />
          )}

          {/* Manual load more button when infinite scroll is disabled */}
          {hasMore && !enableInfiniteScroll && (
            <button
              className="load-more-button"
              onClick={loadMore}
              disabled={loadingMore}
            >
              {loadingMore ? t('common.loading') : t('common.loadMore') || 'Load More'}
            </button>
          )}
        </div>
      </>
    );
  };

  return (
    <CollapsibleCard
      title={t('relationships.topPairs')}
      open={collapsible ? !sectionCollapsed : true}
      onToggle={collapsible ? (nextOpen) => setSectionCollapsed(!nextOpen) : undefined}
      defaultOpen={!defaultCollapsed}
      className={rootClass}
      tag="div"
    >
      <div className="top-counterparts-content">
        {toggleControl}
        {renderBody()}
      </div>
    </CollapsibleCard>
  );
};

export default TopRelationshipPairs;
