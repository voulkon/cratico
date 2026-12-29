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

const PAGE_SIZE = 5;
const getResults = (data) => data.results || [];
const getTotalCount = (data) => data.pagination?.total_count ?? 0;
const getHasMore = (data) => data.pagination?.has_more ?? false;

/**
 * TopBandedDaGiversSection — Organizations issuing the most €30k–€38k
 * direct assignments. Mirror of TopBandedDaReceiversSection: same banded
 * population, but grouped by the issuing (giver) organization instead of
 * the recipient entity.
 *
 * Ranked by frequency (most assignments issued first). Fetches from
 * /decisions/top-banded-da-givers/ with limit/offset pagination and
 * appends pages as the user scrolls.
 */
const TopBandedDaGiversSection = ({
  onSeeAll,
  collapsible = false,
  defaultCollapsed = false,
  className = '',
  directOnly = false,
}) => {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { dateRange } = useDateRange();
  const [open, setOpen] = useState(!defaultCollapsed);

  const {
    results: rows,
    totalCount,
    hasMore,
    loading,
    loadingMore,
    error,
    loadMore,
    sentinelRef,
  } = useInfiniteSection({
    dateRange,
    endpoint: '/decisions/top-banded-da-givers/',
    pageSize: PAGE_SIZE,
    getResults,
    getTotalCount,
    getHasMore,
    errorLabel: 'Failed to load banded direct-assignment givers:',
    active: !collapsible || open,
  });

  return (
    <DashboardListSection
      title={t('homepage.repeatBandedDaGivers')}
      countText={`${totalCount} ${t('homepage.organizations')}`}
      loading={loading}
      loadingMessage={t('homepage.loading')}
      loadingMore={loadingMore}
      loadingMoreMessage={t('homepage.loading')}
      error={error}
      isEmpty={rows.length === 0}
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
      {rows.map((row, index) => (
        <DashboardItemCard
          key={row.organization_uid}
          onClick={() => navigate(buildEntityUrl('organization', row.organization_uid, dateRange, { directOnly }))}
          rank={index + 1}
          top={{ icon: OrganizationIcon, text: row.organization_label }}
          amount={formatCompactAmount(row.banded_amount_sum)}
          meta={`${row.decision_count} ${t('homepage.assignments')}`}
        />
      ))}
    </DashboardListSection>
  );
};

export default TopBandedDaGiversSection;
