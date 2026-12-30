import React, { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import DecisionCard from './DecisionCard';
import OneLinerRequestDialog from './OneLinerRequestDialog';
import DecisionsToolbarActionsContext from './DecisionsToolbarActionsContext';
import { SquareSparkles } from './Icons';
import useInfiniteScroll from '../hooks/useInfiniteScroll';
import { useAuth } from '../contexts/AuthContext';
import { useTranslation } from '../contexts/TranslationContext';
import { getOneLinersBulkStatus, requestOneLinersBulk } from '../api/aiApi';
import { createAdaptivePoller } from '../utils/adaptivePolling';
import './DecisionList.css';

const DecisionList = ({
  decisions,
  loading,
  loadingMore,
  error,
  pagination,
  hasSearchQuery,
  formatAmount,
  onViewDocumentContent,
  onLoadMore,
  emptyMessage = 'No decisions found',
  emptyFilterMessage = 'No decisions match filters',
  showPaginationInfo = false,
  getDecisionKey,
  showCount = false,
  countLabel = 'Decisions',
  hideLoadMore = false,
  infiniteScroll = false,
  scrollMaxHeight = 'calc(100vh - 200px)',
  warming = false,
  preparingMessage = 'Preparing data...',
  onRefresh,
  /**
   * Extra bulk actions shown beside the built-in one-liner action.
   * Each item: { key, label, icon?, onClick({ decisionIds, decisions, refresh }),
   *              disabled?, title?, ariaLabel?, className? }
   */
  bulkActions = [],
}) => {
  const { t } = useTranslation();
  const { isLoaded, isSignedIn } = useAuth();
  const actionsSlot = useContext(DecisionsToolbarActionsContext);
  const scrollContainerRef = useRef(null);
  const pollCleanupRef = useRef(null);
  const [bulkDialogOpen, setBulkDialogOpen] = useState(false);
  const [bulkProgress, setBulkProgress] = useState(null);
  const defaultGetKey = (decision) => decision.ada || decision.id;
  const resolveKey = getDecisionKey || defaultGetKey;

  useEffect(() => () => {
    if (pollCleanupRef.current) {
      pollCleanupRef.current();
      pollCleanupRef.current = null;
    }
  }, []);

  // ── Internal infinite scroll (when scroll container is inside this component) ──
  const { sentinelRef } = useInfiniteScroll({
    hasMore: infiniteScroll ? (pagination?.has_next ?? false) : false,
    loading,
    loadingMore,
    onLoadMore,
    rootRef: infiniteScroll ? scrollContainerRef : null,
    enabled: infiniteScroll,
  });

  const decisionIds = decisions
    .map((decision) => decision.id)
    .filter((id) => id != null);
  const existingIds = decisions
    .filter((decision) => (
      Boolean(decision.one_liner)
      || (Array.isArray(decision.one_liners)
        && decision.one_liners.some(
          (attempt) => attempt.status === 'COMPLETED' && attempt.one_liner
        ))
    ))
    .map((decision) => decision.id)
    .filter((id) => id != null);
  const existingCount = existingIds.length;

  const startBulkPolling = useCallback((ids) => {
    if (pollCleanupRef.current) {
      pollCleanupRef.current();
      pollCleanupRef.current = null;
    }
    const idSet = new Set(ids);
    pollCleanupRef.current = createAdaptivePoller({
      intervals: [2000, 5000, 10000],
      maxDurationMs: 180000,
      poll: async () => {
        let status;
        try {
          status = await getOneLinersBulkStatus(ids);
        } catch {
          return true;
        }
        const inFlight = new Set(status?.in_flight_ids || []);
        const byId = {};
        for (const row of status?.decisions || []) {
          byId[row.decision_id] = row;
        }
        let done = 0;
        let remaining = 0;
        for (const id of idSet) {
          if (inFlight.has(id)) {
            remaining += 1;
            continue;
          }
          const rows = byId[id]?.one_liners || [];
          const terminal = rows.some(
            (attempt) => attempt.status === 'COMPLETED' || attempt.status === 'FAILED'
          );
          if (terminal) done += 1;
          else remaining += 1;
        }
        setBulkProgress({ total: ids.length, done });
        if (remaining === 0) {
          pollCleanupRef.current = null;
          setBulkProgress(null);
          await onRefresh?.();
          return false;
        }
        return true;
      },
    });
  }, [onRefresh]);

  const handleBulkAction = () => {
    if (isLoaded && !isSignedIn) {
      window.dispatchEvent(new CustomEvent('authRequired', {
        detail: {
          supertitle: t('auth.signInToAi', 'AI Summary'),
          message: t('auth.aiSignInExplanation', 'Sign in to generate AI summaries. AI usage is tied to your account.'),
        },
      }));
      return;
    }
    if (!decisionIds.length || bulkProgress) return;
    setBulkDialogOpen(true);
  };

  const submitBulk = async ({ model, force }) => {
    setBulkDialogOpen(false);
    const ids = decisionIds;
    if (!ids.length) return;
    try {
      const result = await requestOneLinersBulk(ids, { model, force });
      const dispatchedIds = (result?.dispatched || []).map(
        (item) => item.decision_id
      );
      if (!dispatchedIds.length) {
        await onRefresh?.();
        return;
      }
      setBulkProgress({ total: dispatchedIds.length, done: 0 });
      startBulkPolling(dispatchedIds);
    } catch (err) {
      const code = err?.response?.data?.error || null;
      const detail =
        err?.response?.data?.detail || err?.response?.data?.error || null;
      window.dispatchEvent(new CustomEvent('appAlert', {
        detail: {
          code,
          message: detail || t('decisionDetail.oneLinerFailed', 'One-liner generation failed'),
        },
      }));
    }
  };

  if (loading && decisions.length === 0) {
    return (
      <div className="decision-list-loading">
        {warming && <span className="decision-list-preparing">{preparingMessage}</span>}
      </div>
    );
  }

  if (error) {
    return (
      <div className="decision-list-error">
        <span>{error}</span>
      </div>
    );
  }

  if (decisions.length === 0) {
    return (
      <div className="no-decisions-message">
        {hasSearchQuery ? emptyFilterMessage : emptyMessage}
      </div>
    );
  }

  const bulkAction = bulkProgress ? (
    <span className="decisions-bulk-progress" role="status">
      {t('decisionDetail.bulkOneLinerProgress', {
        done: bulkProgress.done,
        total: bulkProgress.total,
      })}
    </span>
  ) : (
    <button
      type="button"
      className="ai-action-btn ai-action-btn--bulk decisions-bulk-button"
      onClick={handleBulkAction}
      disabled={loading || loadingMore}
      title={t('decisionDetail.bulkOneLinerAction', 'Summarize all')}
      aria-label={t('decisionDetail.bulkOneLinerActionLabel', {
        count: decisionIds.length,
      })}
    >
      <SquareSparkles size={18} className="decisions-bulk-button-icon" />
      <span className="decisions-bulk-button-label">
        {t('decisionDetail.bulkOneLinerAction', 'Summarize all')}
      </span>
    </button>
  );

  const bulkActionsContent = (
    <div className="decisions-bulk-actions">
      {bulkAction}
      {bulkActions.map((action) => (
        <button
          key={action.key || action.label}
          type="button"
          className={`ai-action-btn ai-action-btn--bulk decisions-bulk-button${action.className ? ` ${action.className}` : ''}`}
          onClick={() => action.onClick?.({
            decisionIds,
            decisions,
            refresh: onRefresh,
          })}
          disabled={loading || loadingMore || action.disabled}
          title={action.title}
          aria-label={action.ariaLabel || action.label}
        >
          {action.icon && (
            <span className="decisions-bulk-button-icon" aria-hidden="true">
              {action.icon}
            </span>
          )}
          <span className="decisions-bulk-button-label">{action.label}</span>
        </button>
      ))}
    </div>
  );

  const listContent = (
    <>
      {!actionsSlot && (
        <div className="decisions-bulk-bar">{bulkActionsContent}</div>
      )}

      {showCount && (
        <div className="decisions-header">
          <h3 className="decisions-title">
            {countLabel}{' '}
            <span className="count-badge">
              {(pagination?.total_count ?? decisions.length).toLocaleString()}
            </span>
          </h3>
        </div>
      )}

      {decisions.map((decision, index) => (
        <DecisionCard
          key={resolveKey(decision)}
          decision={decision}
          formatAmount={formatAmount}
          index={index}
          isLastItem={index === decisions.length - 1}
          onViewDocumentContent={onViewDocumentContent}
        />
      ))}

      {loadingMore && (
        <div className="loading-more-container">
          <div className="loading-more-text">
            {warming ? preparingMessage : ''}
          </div>
        </div>
      )}

      {showPaginationInfo && pagination && (
        <div className="pagination-info">
          {decisions.length} / {pagination.total_count ?? pagination.total_items}
        </div>
      )}

      {/* Sentinel for internal infinite scroll */}
      {infiniteScroll && <div ref={sentinelRef} className="scroll-sentinel" />}

      {/* Manual "Load more" button (only when NOT using infinite scroll) */}
      {!infiniteScroll && !hideLoadMore && pagination?.has_next && (
        <div className="load-more-container">
          <button
            onClick={onLoadMore}
            disabled={loadingMore}
            className={`load-more-button${loadingMore ? ' loading' : ''}`}
          >
            {loadingMore ? '…' : `Load more (${(pagination.total_count ?? pagination.total_items) - decisions.length} remaining)`}
          </button>
        </div>
      )}
    </>
  );

  const bulkDialog = (
    <OneLinerRequestDialog
      open={bulkDialogOpen}
      decisionRefs={decisionIds}
      existingCount={existingCount}
      existingIds={existingIds}
      onClose={() => setBulkDialogOpen(false)}
      onConfirm={submitBulk}
    />
  );

  // ── Wrap in a scrollable container when infiniteScroll is active ──
  if (infiniteScroll) {
    return (
      <>
        <div
          ref={scrollContainerRef}
          className="decisions-list decisions-list--scrollable"
          style={{ maxHeight: scrollMaxHeight, overflowY: 'auto' }}
        >
          {listContent}
        </div>
        {actionsSlot && createPortal(bulkActionsContent, actionsSlot)}
        {bulkDialog}
      </>
    );
  }

  return (
    <>
      <div className="decisions-list">{listContent}</div>
      {actionsSlot && createPortal(bulkActionsContent, actionsSlot)}
      {bulkDialog}
    </>
  );
};

export default DecisionList;
