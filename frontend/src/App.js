import React, { useEffect, useState } from "react";
import { BrowserRouter as Router, Routes, Route, useLocation } from "react-router-dom";
import BrowsePage from "./pages/BrowsePage";
import HomePage from "./pages/HomePage";
import OrganizationsPage from "./pages/OrganizationsPage";
import EntityDetailPage from "./pages/EntityDetailPage";
import DecisionDetailPage from "./pages/DecisionDetailPage";
import AFMEntityDetailPage from "./pages/AFMEntityDetailPage";
import RelationshipDetailPage from "./pages/RelationshipDetailPage";
import NotificationBatchDetailPage from "./pages/NotificationBatchDetailPage";
import NotificationGroupDetailPage from "./pages/NotificationGroupDetailPage";
import NotificationsPage from "./pages/NotificationsPage";
import NotificationSettingsPage from "./pages/NotificationSettingsPage";
import SubscriptionHistoryPage from "./pages/SubscriptionHistoryPage";
import AISettingsPage from "./pages/AISettingsPage";
import AIInteractionsPage from "./pages/AIInteractionsPage";
import SearchResults from "./pages/SearchResults";
import SuperSearchExample from "./pages/SuperSearchExample";
import LibraryPage from "./pages/LibraryPage";
import SharedBookmarkPage from "./pages/SharedBookmarkPage";
import SharedFolderPage from "./pages/SharedFolderPage";
import VerifyEmailPage from "./pages/VerifyEmailPage";
import LoginPage from "./pages/LoginPage";
import PersonPage from "./pages/PersonPage";
import Clock from "./components/Clock";
import AccessDenied from "./components/AccessDenied";
import LibrarySidebar from "./components/LibrarySidebar";
import NotificationSidebar from "./components/NotificationSidebar";
import { ThemeProvider } from './contexts/ThemeContext';
import { AuthProvider } from './contexts/AuthContext';
import { useAuthConfig } from './contexts/AuthConfigContext';
import { TranslationProvider } from './contexts/TranslationContext';
import { useAllowlistCheck } from './hooks/useAllowlistCheck';
import { MOBILE_QUERY } from './hooks/useIsMobile';
import { ViewportProvider } from './contexts/ViewportContext';
import './App.css';
import TopControls from './components/TopControls';
import Footer from './components/Footer';
import ScrollManager from './components/ScrollManager';
import LegalPage from './pages/LegalPage';
import AboutPage from './pages/AboutPage';
import './index.css';
import RateLimitModal from './components/RateLimitModal';
import AuthPromptModal from './components/AuthPromptModal';
import AlertModal from './components/AlertModal';
import GuideBinder from './components/GuideBinder';
import { setTokenGetter } from './api/client';
import { useTranslation } from './contexts/TranslationContext';
import { useAuth } from './contexts/AuthContext';
import PasswordResetPage from './pages/PasswordResetPage';
import { TourProvider } from './tour/TourContext';

let DevRoutes = null;
if (process.env.NODE_ENV !== 'production') {
  // eslint-disable-next-line global-require
  DevRoutes = require('./dev/DevRoutes').default;
}

// Separate component to access auth context
function AuthenticatedApp({ controlsLayout }) {
  const { getToken, isClerkAuth } = useAuth();
  const { t } = useTranslation(); // OK here - this component is inside TranslationProvider
  const location = useLocation(); // Get current route
  const { stealthAllowlist } = useAuthConfig();
  const { isAllowed, isChecking } = useAllowlistCheck();

  // Check if we're on the homepage
  const isHomePage = location.pathname === '/';

  // Check if we're on special auth pages (hide UI chrome)
  const isAuthPage = location.pathname === '/verify-email' || location.pathname === '/reset-password';

  // Library sidebar state
  const [isLibraryOpen, setIsLibraryOpen] = React.useState(false);
  const [bookmarkCount, setBookmarkCount] = React.useState(0);

  // Notification sidebar state
  const [isNotificationSidebarOpen, setIsNotificationSidebarOpen] = React.useState(false);

  // User menu state
  const [isUserMenuOpen, setIsUserMenuOpen] = React.useState(false);

  // Controls column collapse state — starts collapsed on mobile
  const [isCollapsed, setIsCollapsed] = useState(
    () => window.matchMedia(MOBILE_QUERY).matches
  );

  // Keep collapse state in sync with viewport resizes
  useEffect(() => {
    const mql = window.matchMedia(MOBILE_QUERY);
    const onChange = (e) => setIsCollapsed(e.matches);
    mql.addEventListener('change', onChange);
    return () => mql.removeEventListener('change', onChange);
  }, []);

  // Collapse the controls column when entering the full library page
  useEffect(() => {
    if (location.pathname === '/library') {
      setIsCollapsed(true);
    }
  }, [location.pathname, location.key]);

  const handleToggleCollapse = () => {
    setIsCollapsed(prev => !prev);
    // Close any open menus when collapsing
    if (!isCollapsed) {
      if (isUserMenuOpen) handleUserMenuToggle();
      if (isLibraryOpen) handleLibraryToggle();
      if (isNotificationSidebarOpen) handleNotificationToggle();
    }
  };

  // Toggle handlers with mutual exclusivity - only one can be open at a time
  const handleLibraryToggle = () => {
    setIsLibraryOpen(!isLibraryOpen);
    if (!isLibraryOpen) {
      // Opening library, close others
      setIsNotificationSidebarOpen(false);
      setIsUserMenuOpen(false);
    }
  };

  const handleNotificationToggle = () => {
    setIsNotificationSidebarOpen(!isNotificationSidebarOpen);
    if (!isNotificationSidebarOpen) {
      // Opening notifications, close others
      setIsLibraryOpen(false);
      setIsUserMenuOpen(false);
    }
  };

  const handleUserMenuToggle = () => {
    setIsUserMenuOpen(!isUserMenuOpen);
    if (!isUserMenuOpen) {
      // Opening user menu, close others
      setIsLibraryOpen(false);
      setIsNotificationSidebarOpen(false);
    }
  };

  // Handler for closing any open component when overlay is clicked
  const handleOverlayClick = () => {
    setIsLibraryOpen(false);
    setIsNotificationSidebarOpen(false);
    setIsUserMenuOpen(false);
  };

  // Check if any component is open
  const isAnyOpen = isLibraryOpen || isNotificationSidebarOpen || isUserMenuOpen;

  // Set up the token getter for API client
  useEffect(() => {
    setTokenGetter(getToken, isClerkAuth);
    // eslint-disable-next-line
  }, [getToken, isClerkAuth]);

  // If allowlist is enabled, check if user is allowed
  if (stealthAllowlist) {
    if (isChecking) {
      return (
        <div style={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          minHeight: '100vh',
          backgroundColor: 'var(--bg-color)'
        }}>
          <div>{t('library.checkingAccess')}</div>
        </div>
      );
    }

    if (isAllowed === false) {
      return <AccessDenied />;
    }
  }

  return (
    <>
      <ScrollManager />

      {/* Unified overlay for all split buttons - shows when any is open */}
      {isAnyOpen && !isAuthPage && (
        <div
          className="unified-overlay"
          onClick={handleOverlayClick}
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.4)',
            zIndex: 1002,
            animation: 'fadeIn 0.2s ease-out'
          }}
        />
      )}

      {/* Full-width background strip behind the logo area — prevents scrolled content bleed-through. */}
      {!isAuthPage && <div className="top-controls-backdrop" />}

      {/* Fixed controls — always top-right, hidden on auth pages */}
      {!isAuthPage && (
        <TopControls
          layout={controlsLayout}
          onLibraryToggle={handleLibraryToggle}
          isLibraryOpen={isLibraryOpen}
          bookmarkCount={bookmarkCount}
          onNotificationSidebarToggle={handleNotificationToggle}
          isNotificationSidebarOpen={isNotificationSidebarOpen}
          onUserMenuToggle={handleUserMenuToggle}
          isUserMenuOpen={isUserMenuOpen}
          hideLogo={isHomePage}
          isCollapsed={isCollapsed}
          onToggleCollapse={handleToggleCollapse}
        />
      )}

      {/* Main content — right padding reserves space so content never slides under controls */}
      <div
        className={`main-area layout-${controlsLayout}${isCollapsed ? ' controls-collapsed' : ''}`}
        style={{ display: 'flex', flexDirection: 'column', minHeight: '100vh' }}
      >
        {/* Top spacer clears the fixed logo on non-home pages */}
        {!isHomePage && !isAuthPage && <div style={{ height: 'var(--top-controls-offset)', flexShrink: 0 }} />}

        <main style={{ flex: 1 }}>
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/verify-email" element={<VerifyEmailPage />} />
            <Route path="/library" element={<LibraryPage />} />
            <Route path="/share/bookmark/:slug" element={<SharedBookmarkPage />} />
            <Route path="/share/folder/:slug" element={<SharedFolderPage />} />
            <Route path="/browse" element={<BrowsePage />} />
            <Route path="/organizations" element={<OrganizationsPage />} />
            {DevRoutes && <Route path="/dev/*" element={<DevRoutes />} />}
            <Route path="/search" element={<SearchResults />} />
            <Route path="/search-example" element={<SuperSearchExample />} />
            <Route path="/entity/:entityType/:entityId" element={<EntityDetailPage />} />
            <Route path="/explore/temporal/:startDate/:endDate" element={<EntityDetailPage />} />
            <Route path="/explore/temporal/:date" element={<EntityDetailPage />} />
            <Route path="/explore/month/:year/:month" element={<EntityDetailPage />} />
            <Route path="/explore/week/:year/:week" element={<EntityDetailPage />} />
            <Route path="/decision/:ada" element={<DecisionDetailPage />} />
            <Route path="/health" element={<Clock />} />
            <Route path="/entity/afm/:afm" element={<AFMEntityDetailPage />} />
            <Route path="/person/:personName" element={<PersonPage />} />
            <Route path="/relationship/entity/:afm/org/:orgUid" element={<RelationshipDetailPage />} />
            <Route path="/notifications" element={<NotificationsPage />} />
            <Route
              path="/settings/notifications"
              element={<NotificationSettingsPage />}
            />
            <Route path="/batch/:batchId" element={<NotificationBatchDetailPage />} />
            <Route path="/group/:groupId" element={<NotificationGroupDetailPage />} />
            <Route path="/notifications/subscriptions/:subscriptionId/history" element={<SubscriptionHistoryPage />} />
            <Route path="/ai/settings" element={<AISettingsPage />} />
            <Route path="/ai/interactions" element={<AIInteractionsPage />} />            
            <Route path="/reset-password" element={<PasswordResetPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route path="/legal/:type" element={<LegalPage />} />
          </Routes>
        </main>

        {!isAuthPage && <Footer />}
      </div>

      {/* Library Sidebar */}
      {!isAuthPage && (
        <LibrarySidebar
          isOpen={isLibraryOpen}
          onClose={() => setIsLibraryOpen(false)}
          onBookmarkCountChange={setBookmarkCount}
        />
      )}

      {/* Notification Sidebar */}
      {!isAuthPage && (
        <NotificationSidebar
          isOpen={isNotificationSidebarOpen}
          onClose={() => setIsNotificationSidebarOpen(false)}
        />
      )}

      {!isAuthPage && <GuideBinder />}

      {/* The rate-limit quota lives in the user-menu dropdown
          (components/RateLimitIndicator.js), fed by api/client.js events. */}
      <RateLimitModal />
      <AuthPromptModal />
      <AlertModal />
    </>
  );
}

// Main App component
// AuthConfigProvider + ClerkProvider live in index.js (outermost), so both
// useAuthConfig and useAuth are available anywhere below.
function App({ controlsLayout = 'vertical-right' }) {
  // NOTE: Cannot use useTranslation here - this component creates the TranslationProvider
  return (
    <TranslationProvider>
      <ThemeProvider>
        <AuthProvider>
          <ViewportProvider>
            <AppContent controlsLayout={controlsLayout} />
          </ViewportProvider>
        </AuthProvider>
      </ThemeProvider>
    </TranslationProvider>
  );
}

// Separate component to access auth context
function AppContent({ controlsLayout }) {
  const { isLoaded, isSignedIn } = useAuth();
  const { stealthMode, loading: configLoading } = useAuthConfig();

  // Show loading state while checking authentication or fetching config
  if (!isLoaded || configLoading) {
    return (
      <div style={{
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        minHeight: '100vh',
        backgroundColor: 'var(--bg-color)',
        color: 'var(--text-color)'
      }}>
        <div style={{ textAlign: 'center' }}>
          <div style={{ fontSize: '24px', marginBottom: '16px' }}>Loading...</div>
        </div>
      </div>
    );
  }

  return (
    <Router>
      <TourProvider>
        <div className="App" style={{
          backgroundColor: 'var(--bg-color)',
          color: 'var(--text-color)',
          minHeight: '100vh',
          transition: 'background-color 0.3s ease, color 0.3s ease'
        }}>
          {stealthMode ? (
            // Stealth mode ON - require authentication. Plain conditional
            // rendering against the combined auth state: LoginPage offers every
            // active method (Clerk and/or Django). Clerk's
            // SignedIn/SignedOut/RedirectToSignIn wrappers only make sense in a
            // Clerk-only app and block dual-mode rendering, so they're gone.
            isSignedIn ? (
              <AuthenticatedApp controlsLayout={controlsLayout} />
            ) : (
              <LoginPage />
            )
          ) : (
            // Stealth mode OFF - public access
            <AuthenticatedApp controlsLayout={controlsLayout} />
          )}
        </div>
      </TourProvider>
    </Router>
  );
}

export default App;
