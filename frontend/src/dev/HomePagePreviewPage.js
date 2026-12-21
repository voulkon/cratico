import React, { useState } from 'react';
import HomePage from '../pages/HomePage';
import PreviewCanvas from './PreviewCanvas';
import PreviewRoute from './PreviewRoute';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import { useMockApi, matchPath } from './useMockApi';
import {
  PREVIEW_TOP_PAIRS,
  PREVIEW_TOP_PAIRS_GENERAL,
  PREVIEW_HOMEPAGE_DECISIONS,
  PREVIEW_ORGANIZATIONS,
  PREVIEW_BANDED_RECEIVERS,
  PREVIEW_BANDED_GIVERS,
} from './previewData';

const SCENARIOS = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'empty', label: 'Empty' },
  { id: 'error', label: 'Error' },
  { id: 'loading', label: 'Loading' },
];

const EMPTY_SEARCH_SUGGESTIONS = {
  query: '',
  results: {
    organizations: [],
    signers: [],
    units: [],
    companies: [],
    company_persons: [],
    documents: [],
  },
  total_count: 0,
};

const paginate = (items, query, totalKey = 'total_count') => {
  const offset = Number(query.get('offset') || 0);
  const limit = Number(query.get('limit') || items.length || 1);
  const page = items.slice(offset, offset + limit);
  return {
    results: page,
    pagination: {
      total_count: items.length,
      [totalKey]: items.length,
      has_next: offset + page.length < items.length,
      has_more: offset + page.length < items.length,
    },
  };
};

const createHomepageHandler = (scenario) => {
  const pending = () => ({ pending: true });
  const failure = () => ({
    status: 500,
    data: { error: 'Preview data unavailable' },
  });
  const isEmpty = scenario === 'empty';

  const decide = (buildPayload) => {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return { data: buildPayload() };
  };

  return ({ method, pathname, query }) => {
    if (method === 'GET' && pathname === '/search/suggestions') {
      return { data: EMPTY_SEARCH_SUGGESTIONS };
    }
    if (method === 'GET' && pathname === '/search/history/recently-visited') {
      return { data: { visited: [], count: 0 } };
    }
    if (method === 'GET' && pathname === '/notifications/batches/unread-count') {
      return { data: { unread_count: 0 } };
    }

    if (method === 'GET' && pathname === '/direct-assignments/top-pairs') {
      return decide(() => {
        const items = isEmpty ? [] : PREVIEW_TOP_PAIRS;
        const offset = Number(query.get('offset') || 0);
        const limit = Number(query.get('limit') || 6);
        return { results: items.slice(offset, offset + limit) };
      });
    }

    if (method === 'GET' && pathname === '/explore/temporal/top-relationships') {
      return decide(() => {
        const items = isEmpty ? [] : PREVIEW_TOP_PAIRS_GENERAL;
        const offset = Number(query.get('offset') || 0);
        const limit = Number(query.get('limit') || 20);
        return {
          results: items.slice(offset, offset + limit),
          pagination: { total_count: items.length },
        };
      });
    }

    if (
      method === 'GET' &&
      [
        '/decisions/top-payments',
        '/decisions/top-direct-assignments',
        '/decisions/top-by-amount',
      ].includes(pathname)
    ) {
      return decide(() => {
        const items = isEmpty ? [] : PREVIEW_HOMEPAGE_DECISIONS;
        return paginate(items, query);
      });
    }

    if (method === 'GET' && pathname === '/decisions/top-banded-da-receivers') {
      return decide(() => paginate(isEmpty ? [] : PREVIEW_BANDED_RECEIVERS, query));
    }

    if (method === 'GET' && pathname === '/decisions/top-banded-da-givers') {
      return decide(() => paginate(isEmpty ? [] : PREVIEW_BANDED_GIVERS, query));
    }

    if (method === 'GET' && pathname === '/explore/organizations') {
      return decide(() => ({
        organizations: isEmpty ? [] : PREVIEW_ORGANIZATIONS,
        has_more: false,
      }));
    }

    if (method === 'GET' && matchPath('/search/entities-fast', pathname)) {
      return { data: EMPTY_SEARCH_SUGGESTIONS };
    }

    return undefined;
  };
};

const HomePagePreviewPage = () => {
  const [scenario, setScenario] = useState('dashboard');
  const [width, setWidth] = useState('wide');
  const ready = useMockApi(createHomepageHandler(scenario));

  return (
    <PreviewShell
      title="Homepage"
      description="HomePage hero and DashboardGrid with all seven sections inline. The dashboard fixtures drive every section endpoint through the dev mock API."
      width={width}
      onWidthChange={setWidth}
      controls={
        <PreviewOptions
          legend="Scenario"
          options={SCENARIOS}
          value={scenario}
          onChange={setScenario}
        />
      }
    >
      {ready ? (
        <PreviewCanvas key={scenario} entry="/">
          <PreviewRoute path="/" element={<HomePage />} />
        </PreviewCanvas>
      ) : null}
    </PreviewShell>
  );
};

export default HomePagePreviewPage;
