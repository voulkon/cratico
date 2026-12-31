import React from 'react';
import { useTranslation } from '../contexts/TranslationContext';
import { useAuth } from '../contexts/AuthContext';
import { useAuthConfig } from '../contexts/AuthConfigContext';
import { DateRangeProvider } from '../contexts/DateRangeContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import TopBarSlot from '../components/TopBarSlot';
import HomeHero from '../components/HomeHero';
import { LockIcon } from '../components/Icons';
import TopRelationshipPairs from '../components/TopRelationshipPairs';
import DateRangeSelector from '../components/DateRangeSelector';
import DashboardGrid from '../components/DashboardGrid';
import OrganizationsSection from '../components/OrganizationsSection';
import DecisionsSection from '../components/DecisionsSection';
import TopPaymentsSection from '../components/TopPaymentsSection';
import TopDirectAssignmentsSection from '../components/TopDirectAssignmentsSection';
import TopBandedDaReceiversSection from '../components/TopBandedDaReceiversSection';
import TopBandedDaGiversSection from '../components/TopBandedDaGiversSection';
import './HomePage.css';

/**
 * Home Page Data Component — uses DateRangeContext.
 *
 * Renders a unified DashboardGrid with two columns:
 *
 *   [Featured: TopRelationshipPairs (full width)]
 *   [Highest Payments]             [Highest Direct Assignments]
 *   [Repeat €30k–€38k Recipients]  [Repeat €30k–€38k Issuers]
 *   [Most Active Organizations]    [Notable Recent Decisions]
 *
 * Each column has uniform appearance: card background, scrollable list,
 * section header with "See All" link.
 */
const DashboardData = () => {
  useDocumentTitle('Home');

  return (
    <DashboardGrid
      columns={2}
      header={
        <div data-tour="home-date-range">
          <DateRangeSelector />
        </div>
      }
    >
      {/* Featured — Top Org×Entity Relationship Pairs (spans full width) */}
      <DashboardGrid.Featured>
        <TopRelationshipPairs
          limit={6}
          showDirectAssignmentsToggle={true}
          defaultDirectAssignmentsOnly={true}
          collapsible
        />
      </DashboardGrid.Featured>

      {/* Row 2, Column 1 — Highest Payment Decisions */}
      <TopPaymentsSection
        collapsible
        defaultCollapsed
      />

      {/* Row 2, Column 2 — Highest Direct-Assignment Decisions */}
      <TopDirectAssignmentsSection
        collapsible
        defaultCollapsed
      />

      {/* Row 3, Column 1 — Repeat €30k–€38k Recipients (by frequency) */}
      <TopBandedDaReceiversSection
        collapsible
        defaultCollapsed
        directOnly
      />

      {/* Row 3, Column 2 — Repeat €30k–€38k Issuers (by frequency) */}
      <TopBandedDaGiversSection
        collapsible
        defaultCollapsed
        directOnly
      />

      {/* Last row, Column 1 — Most Active Organizations (infinite scroll) */}
      <OrganizationsSection
        collapsible
        defaultCollapsed
      />

      {/* Last row, Column 2 — Notable Recent Decisions (infinite scroll) */}
      <DecisionsSection
        collapsible
        defaultCollapsed
      />
    </DashboardGrid>
  );
};

/**
 * HomePage Component with Modular Architecture
 */
const HomePage = () => {
  const { t } = useTranslation();
  const { isSignedIn, isLoaded } = useAuth();
  const { stealthMode, loading: configLoading } = useAuthConfig();

  // Show loading state while checking config
  if (configLoading) {
    return (
      <div className="homepage">
        <div className="homepage-container">
          <div className="homepage-loading">
            <div className="loading-spinner"></div>
            <p>{t('homepage.loading')}</p>
          </div>
        </div>
      </div>
    );
  }

  // Show sign-in prompt if stealth mode is enabled and user is not signed in
  if (isLoaded && stealthMode && !isSignedIn) {
    return (
      <div className="homepage">
        <div className="homepage-container">
          <HomeHero />

          {/* Sign-in message */}
          <div style={{
            padding: '24px',
            backgroundColor: 'var(--card-bg, #ffffff)',
            borderRadius: '12px',
            textAlign: 'center',
            maxWidth: '600px',
            margin: '24px auto 0'
          }}>
            <div style={{ marginBottom: '16px', color: 'var(--palette-primary)' }}>
              <LockIcon size={48} aria-hidden="true" />
            </div>
            <h2 style={{ marginBottom: '12px' }}>
              {t('homepage.signInRequired') || 'Sign In to Explore'}
            </h2>
            <p style={{ color: 'var(--muted-text, #666666)' }}>
              {t('homepage.signInMessage') || 'Please sign in to view trending organizations, recent decisions, and more.'}
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <DateRangeProvider defaultPeriod="today">
      <div className="homepage">
        <div className="homepage-container">
          {/* Hero — moved into the fixed top-bar slot so the top band is not
              wasted. Falls back inline in standalone previews without a slot. */}
          <TopBarSlot fallbackInline>
            <HomeHero />
          </TopBarSlot>

          {/* Date Range Selector + Dashboard Data — unified card */}
          <DashboardData />
        </div>
      </div>
    </DateRangeProvider>
  );
};

export default HomePage;
