import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import { useDateRange } from '../contexts/DateRangeContext';
import { OrganizationIcon } from './Icons';
import DashboardListSection from './DashboardListSection';
import DashboardItemCard from './DashboardItemCard';
import useInfiniteSection from '../hooks/useInfiniteSection';
import { formatCompactAmount } from '../utils/format';
import { buildEntityUrl } from '../utils/entityLinks';

const PAGE_SIZE = 6;
const getResults = (data) => data.organizations || [];
const getTotalCount = () => 0;
const getHasMore = (data) => data.has_more ?? false;

/**
 * OrganizationsSection — Infinite-scroll list of most active organizations.
 *
 * Fetches from /explore/organizations/ with offset-based pagination.
 * Uses useInfiniteScroll to auto-load more as the user scrolls.
 */
const OrganizationsSection = ({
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
    results: organizations,
    hasMore,
    loading,
    loadingMore,
    error,
    loadMore,
    sentinelRef,
  } = useInfiniteSection({
    dateRange,
    endpoint: '/explore/organizations/',
    pageSize: PAGE_SIZE,
    getResults,
    getTotalCount,
    getHasMore,
    errorLabel: 'Failed to load organizations:',
    active: !collapsible || open,
  });

  return (
    <DashboardListSection
      title={t('homepage.mostActiveOrganizations')}
      countText={`${organizations.length} ${t('homepage.organizations')}`}
      loading={loading}
      loadingMessage={t('homepage.loading')}
      loadingMore={loadingMore}
      loadingMoreMessage={t('homepage.loading')}
      error={error}
      isEmpty={organizations.length === 0}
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
      {organizations.map((org, index) => (
        <DashboardItemCard
          key={org.uid}
          onClick={() => navigate(buildEntityUrl('organization', org.uid, dateRange))}
          rank={index + 1}
          top={{ icon: OrganizationIcon, text: org.label }}
          amount={formatCompactAmount(org.total_amount)}
          meta={`${org.count} ${t('homepage.decisions')}`}
        />
      ))}
    </DashboardListSection>
  );
};

export default OrganizationsSection;
