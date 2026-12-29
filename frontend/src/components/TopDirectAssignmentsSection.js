import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import { useDateRange } from '../contexts/DateRangeContext';
import { OrganizationIcon, EntityIcon } from './Icons';
import DashboardListSection from './DashboardListSection';
import DashboardItemCard from './DashboardItemCard';
import useInfiniteSection from '../hooks/useInfiniteSection';
import { formatCompactAmount } from '../utils/format';

const PAGE_SIZE = 5;
const getResults = (data) => data.results || [];
const getTotalCount = (data) => data.pagination?.total_count ?? 0;
const getHasMore = (data) => data.pagination?.has_next ?? false;

/**
 * TopDirectAssignmentsSection — Highest-amount direct-assignment decisions.
 *
 * Infinite-scroll ranked list. Fetches from /decisions/top-direct-assignments/
 * with limit/offset pagination and appends pages as the user scrolls.
 */
const TopDirectAssignmentsSection = ({
  onSeeAll,
  collapsible = false,
  defaultCollapsed = false,
  className = '',
}) => {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { dateRange } = useDateRange();
  const [open, setOpen] = useState(!defaultCollapsed);

  const {
    results: decisions,
    totalCount,
    hasMore,
    loading,
    loadingMore,
    error,
    loadMore,
    sentinelRef,
  } = useInfiniteSection({
    dateRange,
    endpoint: '/decisions/top-direct-assignments/',
    pageSize: PAGE_SIZE,
    getResults,
    getTotalCount,
    getHasMore,
    errorLabel: 'Failed to load top direct assignments:',
    active: !collapsible || open,
  });

  return (
    <DashboardListSection
      title={t('homepage.highestDirectAssignments')}
      countText={`${totalCount} ${t('homepage.decisions')}`}
      loading={loading}
      loadingMessage={t('homepage.loading')}
      loadingMore={loadingMore}
      loadingMoreMessage={t('homepage.loading')}
      error={error}
      isEmpty={decisions.length === 0}
      emptyMessage={t('exploration.noResults')}
      hasMore={hasMore}
      loadMore={loadMore}
      loadMoreLabel={t('exploration.loadMore')}
      sentinelRef={sentinelRef}
      collapsible={collapsible}
      defaultCollapsed={defaultCollapsed}
      open={open}
      onToggle={setOpen}
      onSeeAll={onSeeAll}
      className={className}
    >
      {decisions.map((decision, index) => (
        <DashboardItemCard
          key={decision.ada}
          onClick={() => navigate(`/decision/${decision.id}`)}
          rank={index + 1}
          top={{ icon: OrganizationIcon, text: decision.organization?.label }}
          title={decision.subject}
          amount={formatCompactAmount(decision.amount)}
          bottom={
            decision.main_recipient?.name
              ? {
                  icon: EntityIcon,
                  text: decision.main_recipient.name,
                  meta: decision.main_recipient.afm
                    ? `${t('relationships.afmLabel')}: ${decision.main_recipient.afm}`
                    : null,
                }
              : null
          }
        />
      ))}
    </DashboardListSection>
  );
};

export default TopDirectAssignmentsSection;
