export const TOURS = {
  home: {
    id: 'home',
    path: '/',
    version: 1,
    getSteps: (t) => [
      {
        target: '[data-tour="home-hero"]',
        title: t('tour.home.hero.title'),
        body: t('tour.home.hero.body'),
      },
      {
        target: '[data-tour="home-date-range"]',
        title: t('tour.home.period.title'),
        body: t('tour.home.period.body'),
      },
      {
        target: '[data-tour="top-controls"]',
        title: t('tour.home.controls.title'),
        body: t('tour.home.controls.body'),
      },
      {
        target: '[data-tour="home-featured"]',
        title: t('tour.home.featured.title'),
        body: t('tour.home.featured.body'),
      },
    ],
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

export const findTourForPath = (pathname) =>
  Object.values(TOURS).find((tour) => tour.path === pathname) || null;
