import React, { useState } from 'react';
import { useTranslation } from '../contexts/TranslationContext';
import SortControl from './SortControl';
import SearchInput from './SearchInput';
import FilterPanel from './FilterPanel';
import CollapsibleCard from './CollapsibleCard';
import DecisionsToolbarActionsContext from './DecisionsToolbarActionsContext';
import ToggleSwitch from './ToggleSwitch';
import './DecisionsToolbar.css';

/**
 * Unified toolbar for the "decisions" section of every detail page.
 *
 * Combines: title + count, optional search, optional direct-only toggle,
 * optional viewed-filter dropdown (for notification pages), sort, and a
 * collapsible filter panel (amount range + decision-type checkboxes — both
 * conditionally rendered), plus active-filter chips and "showing X–Y of Z".
 *
 * Replaces per-page inline markup in EntityDetailPage,
 * RelationshipDetailPage, AFMEntityDetailPage, NotificationBatchDetailPage,
 * and SubscriptionHistoryPage.
 *
 * Collapsible: the entire toolbar collapses into a single summary row.
 *
 * Open/closed state: the toolbar leans on the native <details>/<summary>
 * element for open/close behavior. To avoid a feedback loop (mirrored state
 * fighting the browser's own toggle), we do NOT keep a parallel `isOpen`
 * state that drives the `open` attribute. Instead:
 *   - Uncontrolled (default): <details> manages itself; we only track
 *     `open` for the chevron rotation via the `onToggle` event.
 *   - Controlled: caller passes `open` + `onToggle`; we forward `onToggle`
 *     and never mutate `open` ourselves.
 */
const DecisionsToolbar = ({
  // Title row
  title,
  totalCount,
  // Search
  searchQuery,
  onSearchChange,
  searchPlaceholder,
  // Direct-only toggle
  directOnly,
  onDirectOnlyChange,
  // Viewed filter (notification pages — null=all, true=viewed, false=unviewed)
  viewedFilter,
  onViewedFilterChange,
  // Sort
  sortBy,
  onSortChange,
  sortVariant = 'simple', // 'simple' (2 options, default) | 'full' (4 options) | array
  // Filter panel
  activeFiltersCount,
  onClearAll,
  filterLabel,
  // Amount filters (rendered only when onAmountChange is provided)
  amountFilters,
  onAmountChange,
  // Decision-type filters (rendered only when onTypeToggle + decisionTypes are provided)
  decisionTypes,
  selectedTypes,
  onTypeToggle,
  onApplyFilters,   // batch setter — called by FilterPanel "Apply" with
                    // { amountFilters?: {minAmount,maxAmount}, selectedTypes?: string[] }
  typesLoading,
  // Results info
  pagination,
  // Optional extra content inside the filter panel (e.g. org filters)
  extraFilters,
  // Optional children rendered inside the collapsible body — typically <DecisionList>
  children,
  // Collapsible state
  open: controlledOpen,
  onToggle,
  defaultOpen = true,
}) => {
  const { t } = useTranslation();
  const [actionsSlot, setActionsSlot] = useState(null);

  const total = totalCount ?? pagination?.total_count ?? pagination?.total_items ?? 0;

  // Resolve "showing X–Y of Z" range from pagination
  const showingStart = pagination
    ? ((pagination.current_page - 1) * pagination.page_size) + 1
    : 0;
  const showingEnd = pagination
    ? Math.min(pagination.current_page * pagination.page_size, total)
    : 0;

  // ── Effective filter count (includes the viewed-filter and search query) ──
  const hasViewedFilter = viewedFilter !== null && viewedFilter !== undefined;
  const showSearch = typeof onSearchChange === 'function';
  const showDirectOnly = typeof onDirectOnlyChange === 'function';
  const showAmountFilters = typeof onAmountChange === 'function';
  const showDecisionTypes = typeof onApplyFilters === 'function' && decisionTypes != null;
  const hasFilterPanel = showAmountFilters || showDecisionTypes || extraFilters;
  const hasSearchQuery = !!(searchQuery && searchQuery.trim());
  const hasDirectOnly = showDirectOnly && !!directOnly;
  const hasActiveChips = !!(
    (hasSearchQuery && showSearch)
    || hasViewedFilter
    || hasDirectOnly
    || (selectedTypes && selectedTypes.length > 0)
    || amountFilters?.minAmount
    || amountFilters?.maxAmount
  );
  const effectiveFilterCount =
    (activeFiltersCount ?? 0) + (hasViewedFilter ? 1 : 0);

  // ── Resolve viewed filter label (i18n) ──
  const viewedFilterLabel = viewedFilter === true
    ? t('decisionsToolbar.viewedOnly', 'Viewed Only')
    : viewedFilter === false
      ? t('decisionsToolbar.unviewedOnly', 'Unviewed Only')
      : null;

  // ── Build subtitle (result count + labelled active filter count) ──
  const subtitle = (
    <>
      {total > 0 && <>({total.toLocaleString()})</>}
      {effectiveFilterCount > 0 && (
        <>
          {total > 0 ? ' · ' : ''}
          {t('decisionsToolbar.activeFiltersCount', { count: effectiveFilterCount })}
        </>
      )}
    </>
  );

  return (
    <DecisionsToolbarActionsContext.Provider value={actionsSlot}>
      <CollapsibleCard
        title={title}
        subtitle={subtitle}
        open={controlledOpen}
        onToggle={onToggle}
        defaultOpen={defaultOpen}
        className="decisions-toolbar"
      >
      <div className="decisions-toolbar-content">
      <div className="decisions-toolbar-header">
        <div className="decisions-toolbar-controls">
          {showSearch && (
            <SearchInput
              value={searchQuery}
              onChange={onSearchChange}
              placeholder={searchPlaceholder || t('entityDetail.searchInDecisions')}
            />
          )}

          {showDirectOnly && (
            <ToggleSwitch
              variant="chip"
              size="sm"
              checked={directOnly}
              onChange={(e) => onDirectOnlyChange(e.target.checked)}
              label={t('filters.directAssignmentsOnly', 'Direct Assignments Only')}
            />
          )}

          {/* Viewed filter — for notification batch / subscription pages */}
          {typeof onViewedFilterChange === 'function' && (
            <div className="decisions-toolbar-viewed-filter">
              <label htmlFor="toolbar-viewed-filter" className="sort-label">
                {t('decisionsToolbar.filterLabel', 'Filter:')}
              </label>
              <select
                id="toolbar-viewed-filter"
                className="sort-select"
                value={viewedFilter === null ? 'all' : String(viewedFilter)}
                onChange={(e) => {
                  const value = e.target.value;
                  onViewedFilterChange(value === 'all' ? null : value === 'true');
                }}
              >
                <option value="all">{t('decisionsToolbar.allDecisions', 'All Decisions')}</option>
                <option value="false">{t('decisionsToolbar.unviewedOnly', 'Unviewed Only')}</option>
                <option value="true">{t('decisionsToolbar.viewedOnly', 'Viewed Only')}</option>
              </select>
            </div>
          )}
        </div>
      </div>

      {hasFilterPanel && (
        <FilterPanel
          activeFiltersCount={activeFiltersCount}
          onClearAll={onClearAll}
          filterLabel={filterLabel || t('entityDetail.filters')}
          amountFilters={amountFilters}
          decisionTypes={decisionTypes}
          selectedTypes={selectedTypes}
          onApply={onApplyFilters}
          typesLoading={typesLoading}
        >
          {/* Page-specific extra filters (e.g. organization filters in temporal mode) */}
          {extraFilters}
        </FilterPanel>
      )}

      {/* Active filter chips */}
      {hasActiveChips && (
        <div className="active-filters">
          {/* Direct-only chip */}
          {hasDirectOnly && (
            <span className="filter-tag">
              {t('filters.directAssignmentsOnly', 'Direct Assignments Only')}
              <button
                type="button"
                onClick={() => onDirectOnlyChange(false)}
                aria-label={t('entityDetail.removeFilter', 'Remove filter')}
              >
                ×
              </button>
            </span>
          )}

          {/* Search-query chip */}
          {hasSearchQuery && showSearch && (
            <span className="filter-tag">
              {t('entityDetail.searchResultsFor')} "{searchQuery}"
              <button onClick={() => onSearchChange('')}>×</button>
            </span>
          )}

          {/* Viewed-filter chip */}
          {hasViewedFilter && (
            <span className="filter-tag">
              {viewedFilterLabel}
              <button onClick={() => onViewedFilterChange(null)}>×</button>
            </span>
          )}

          {selectedTypes && selectedTypes.map(typeUid => {
            const type = decisionTypes?.find(dt => dt.uid === typeUid);
            return (
              <span key={typeUid} className="filter-tag">
                {type?.label || typeUid}
                <button onClick={() => onTypeToggle(typeUid, false)}>×</button>
              </span>
            );
          })}
          {amountFilters?.minAmount && (
            <span className="filter-tag">
              {t('entityDetail.minAmountFilter', { amount: amountFilters.minAmount })}
              <button onClick={() => onAmountChange('minAmount', '')}>×</button>
            </span>
          )}
          {amountFilters?.maxAmount && (
            <span className="filter-tag">
              {t('entityDetail.maxAmountFilter', { amount: amountFilters.maxAmount })}
              <button onClick={() => onAmountChange('maxAmount', '')}>×</button>
            </span>
          )}
        </div>
      )}

      {/* List section: bulk actions, list meta, and the decision list itself.
          The divider separates list-related controls from the filter controls. */}
      <div className="decisions-toolbar-list-section">
        {/* Bulk actions slot — rendered above the list meta */}
        <div className="decisions-toolbar-actions" ref={setActionsSlot} />

        {/* List meta (sort + showing X–Y of Z) — directly above the list.
            This toolbar is the single owner of the "showing X–Y of Z" summary;
            DecisionList should be called with showPaginationInfo={false} (the
            default) when nested here, to avoid a duplicate pagination line. */}
        <div className="decisions-toolbar-list-meta">
          {pagination && total > 0 && (
            <div className="results-summary">
              {t('common.showingResults', {
                start: showingStart,
                end: showingEnd,
                total
              })}
            </div>
          )}
          <SortControl
            sortBy={sortBy}
            onSortChange={onSortChange}
            options={sortVariant}
          />
        </div>

        {/* Children (typically <DecisionList>) — inside the collapsible body */}
        {children}
      </div>
      </div>
      </CollapsibleCard>
    </DecisionsToolbarActionsContext.Provider>
  );
};

export default DecisionsToolbar;
