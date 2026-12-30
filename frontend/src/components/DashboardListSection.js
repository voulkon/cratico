import React from 'react';
import { CollapsibleSection } from './DashboardGrid';

/**
 * Shared shell for dashboard sections: collapsible header with icon, count
 * toolbar, clearly bounded scroll area, empty/error/loading states, and the
 * infinite-scroll sentinel plus manual "load more" fallback.
 */
const DashboardListSection = ({
  title,
  countText,
  loading = false,
  loadingMessage = 'Loading...',
  error = null,
  isEmpty = false,
  emptyMessage = 'No results',
  collapsible = false,
  defaultCollapsed = false,
  open,
  onToggle,
  onSeeAll,
  className = '',
  hasMore = false,
  loadingMore = false,
  loadingMoreMessage,
  loadMoreLabel = 'Load more',
  loadMore,
  sentinelRef,
  children,
}) => (
  <CollapsibleSection
    title={title}
    onSeeAll={!loading && !error && !isEmpty ? onSeeAll : undefined}
    collapsible={collapsible}
    defaultCollapsed={defaultCollapsed}
    open={open}
    onToggle={onToggle}
    className={className}
  >
    {!loading && !error && countText && (
      <div className="dashboard-section-toolbar">
        <div className="dashboard-section-info">
          <span>{countText}</span>
        </div>
      </div>
    )}

    <div className="dashboard-section-scroll">
      {loading ? (
        <div className="dashboard-section-loading">
          <div className="loading-spinner" />
          <p>{loadingMessage}</p>
        </div>
      ) : error ? (
        <p className="dashboard-empty dashboard-empty--error">{error}</p>
      ) : isEmpty ? (
        <p className="dashboard-empty">{emptyMessage}</p>
      ) : (
        <>
          <div className="dashboard-item-list">{children}</div>

          {hasMore && (
            <div ref={sentinelRef} className="dashboard-scroll-sentinel">
              {loadingMore && (
                <div className="dashboard-loading-more">
                  <div className="spinner-small" />
                  <span>{loadingMoreMessage || loadingMessage}</span>
                </div>
              )}
            </div>
          )}

          {hasMore && !loadingMore && loadMore && (
            <button type="button" className="dashboard-load-more" onClick={loadMore}>
              {loadMoreLabel}
            </button>
          )}
        </>
      )}
    </div>
  </CollapsibleSection>
);

export default DashboardListSection;
