const matchesEntityDetail = (pathname) =>
  /^\/entity\/(?!afm\/)[^/]+\/[^/]+$/.test(pathname) ||
  /^\/explore\/(?:temporal|month|week)\//.test(pathname);

const matchesAfmEntity = (pathname) => /^\/entity\/afm\/[^/]+$/.test(pathname);
const matchesDecisionDetail = (pathname) => /^\/decision\/[^/]+$/.test(pathname);
const matchesPerson = (pathname) => /^\/person\/[^/]+$/.test(pathname);
const matchesRelationship = (pathname) =>
  /^\/relationship\/entity\/[^/]+\/org\/[^/]+$/.test(pathname);
const matchesNotificationBatch = (pathname) => /^\/batch\/[^/]+$/.test(pathname);
const matchesNotificationGroup = (pathname) => /^\/group\/[^/]+$/.test(pathname);
const matchesSubscriptionHistory = (pathname) =>
  /^\/notifications\/subscriptions\/[^/]+\/history$/.test(pathname);

export const TOURS = {
  home: {
    id: 'home',
    path: '/',
    version: 2,
    getSteps: (t) => {
      const steps = [
        {
          target: '[data-tour="home-search"]',
          title: t('tour.home.search.title'),
          body: t('tour.home.search.body'),
        },
        {
          target: '[data-tour="home-browse"]',
          title: t('tour.home.browse.title'),
          body: t('tour.home.browse.body'),
        },
        {
          target: '[data-tour="home-dashboard"]',
          title: t('tour.home.dashboard.title'),
          body: t('tour.home.dashboard.body'),
        },
        {
          target: '[data-tour="home-explore"]',
          title: t('tour.home.explore.title'),
          body: t('tour.home.explore.body'),
        },
      ];

      const controlsCollapsed = Boolean(
        document.querySelector('.top-controls-collapsible.collapsed')
      );
      if (controlsCollapsed) {
        steps.push({
          target: '[data-tour="controls-toggle"]',
          title: t('tour.home.controlsOpen.title'),
          body: t('tour.home.controlsOpen.body'),
          advanceOn: 'click',
          advanceDelay: 300,
          popover: {
            showButtons: ['previous', 'close'],
          },
        });
      }

      steps.push(
        {
          target: '[data-tour="user-menu"]',
          title: t('tour.home.userMenu.title'),
          body: t('tour.home.userMenu.body'),
        },
        {
          target: '[data-tour="bookmark-button"]',
          title: t('tour.home.bookmarks.title'),
          body: t('tour.home.bookmarks.body'),
        },
        {
          target: '[data-tour="notification-button"]',
          title: t('tour.home.notifications.title'),
          body: t('tour.home.notifications.body'),
        },
        {
          target: '[data-tour="font-size-control"]',
          title: t('tour.home.fontSize.title'),
          body: t('tour.home.fontSize.body'),
        },
        {
          target: '[data-tour="help-button"]',
          title: t('tour.home.help.title'),
          body: t('tour.home.help.body'),
        }
      );

      return steps;
    },
  },
  entityDetail: {
    id: 'entityDetail',
    version: 1,
    matches: matchesEntityDetail,
    getSteps: () => [],
  },
  afmEntity: {
    id: 'afmEntity',
    version: 1,
    matches: matchesAfmEntity,
    getSteps: () => [],
  },
  decisionDetail: {
    id: 'decisionDetail',
    version: 1,
    matches: matchesDecisionDetail,
    getSteps: () => [],
  },
  browse: {
    id: 'browse',
    version: 1,
    matches: (pathname) => pathname === '/browse',
    getSteps: () => [],
  },
  organizations: {
    id: 'organizations',
    version: 1,
    matches: (pathname) => pathname === '/organizations',
    getSteps: () => [],
  },
  search: {
    id: 'search',
    version: 1,
    matches: (pathname) => pathname === '/search',
    getSteps: () => [],
  },
  person: {
    id: 'person',
    version: 1,
    matches: matchesPerson,
    getSteps: () => [],
  },
  relationship: {
    id: 'relationship',
    version: 1,
    matches: matchesRelationship,
    getSteps: () => [],
  },
  libraryPage: {
    id: 'libraryPage',
    version: 1,
    matches: (pathname) => pathname === '/library',
    getSteps: () => [],
  },
  notificationsPage: {
    id: 'notificationsPage',
    version: 1,
    matches: (pathname) => pathname === '/notifications',
    getSteps: () => [],
  },
  notificationBatch: {
    id: 'notificationBatch',
    version: 1,
    matches: matchesNotificationBatch,
    getSteps: () => [],
  },
  notificationGroup: {
    id: 'notificationGroup',
    version: 1,
    matches: matchesNotificationGroup,
    getSteps: () => [],
  },
  subscriptionHistory: {
    id: 'subscriptionHistory',
    version: 1,
    matches: matchesSubscriptionHistory,
    getSteps: () => [],
  },
  aiSettings: {
    id: 'aiSettings',
    version: 1,
    matches: (pathname) => pathname === '/ai/settings',
    getSteps: () => [],
  },
  aiInteractions: {
    id: 'aiInteractions',
    version: 1,
    matches: (pathname) => pathname === '/ai/interactions',
    getSteps: () => [],
  },
  library: {
    id: 'library',
    version: 1,
    autoStart: true,
    getSteps: (t) => [
      {
        target: '[data-tour="library-tabs"]',
        title: t('tour.library.tabs.title'),
        body: t('tour.library.tabs.body'),
      },
      {
        target: '[data-tour="library-search"]',
        title: t('tour.library.search.title'),
        body: t('tour.library.search.body'),
      },
      {
        target: '[data-tour="library-folders"]',
        title: t('tour.library.folders.title'),
        body: t('tour.library.folders.body'),
      },
      {
        target: '[data-tour="library-footer"]',
        title: t('tour.library.footer.title'),
        body: t('tour.library.footer.body'),
      },
    ],
  },
  notifications: {
    id: 'notifications',
    version: 1,
    autoStart: true,
    getSteps: (t) => [
      {
        target: '[data-tour="notifications-tabs"]',
        title: t('tour.notifications.tabs.title'),
        body: t('tour.notifications.tabs.body'),
      },
      {
        target: '[data-tour="notifications-filters"]',
        title: t('tour.notifications.filters.title'),
        body: t('tour.notifications.filters.body'),
      },
      {
        target: '[data-tour="notifications-list"]',
        title: t('tour.notifications.list.title'),
        body: t('tour.notifications.list.body'),
      },
    ],
  },
  notificationSettings: {
    id: 'notificationSettings',
    path: '/settings/notifications',
    version: 1,
    autoStart: true,
    getSteps: (t) => [
      {
        target: '[data-tour="ns-email-toggle"]',
        title: t('tour.notificationSettings.email.title'),
        body: t('tour.notificationSettings.email.body'),
      },
      {
        target: '[data-tour="ns-email-mode"]',
        title: t('tour.notificationSettings.mode.title'),
        body: t('tour.notificationSettings.mode.body'),
      },
      {
        target: '[data-tour="ns-digest-times"]',
        title: t('tour.notificationSettings.times.title'),
        body: t('tour.notificationSettings.times.body'),
      },
      {
        target: '[data-tour="ns-ai-summary"]',
        title: t('tour.notificationSettings.ai.title'),
        body: t('tour.notificationSettings.ai.body'),
      },
      {
        target: '[data-tour="ns-save"]',
        title: t('tour.notificationSettings.save.title'),
        body: t('tour.notificationSettings.save.body'),
      },
    ],
  },
};

const tourMatchesPath = (tour, pathname) =>
  typeof tour.matches === 'function' ? tour.matches(pathname) : tour.path === pathname;

export const findTourForPath = (pathname, t) =>
  Object.values(TOURS).find((tour) => {
    if (!tourMatchesPath(tour, pathname)) return false;
    if (t && tour.getSteps && tour.getSteps(t).length === 0) return false;
    return true;
  }) || null;
