import React, { useState } from 'react';
import EntityDetailPage from '../pages/EntityDetailPage';
import PreviewCanvas from './PreviewCanvas';
import PreviewRoute from './PreviewRoute';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import { useMockApi, matchPath } from './useMockApi';
import {
  PREVIEW_ORGANIZATION,
  PREVIEW_SIGNER_ENTITY,
  PREVIEW_STATISTICS,
  PREVIEW_SIGNER_STATISTICS,
  PREVIEW_TEMPORAL_STATISTICS,
  PREVIEW_DECISIONS,
  PREVIEW_DECISION_TYPES,
  PREVIEW_TOP_ENTITIES,
  PREVIEW_TOP_PAIRS,
  PREVIEW_DOCUMENT_CONTENT,
  buildDateRangePayload,
} from './previewData';

const SCENARIOS = [
  { id: 'organization', label: 'Organization' },
  { id: 'signer', label: 'Signer' },
  { id: 'temporal', label: 'Temporal exploration' },
  { id: 'empty', label: 'No data' },
  { id: 'error', label: 'Error' },
  { id: 'loading', label: 'Loading' },
];

const ROUTES = {
  organization: { path: '/entity/:entityType/:entityId', entry: '/entity/organization/100' },
  signer: { path: '/entity/:entityType/:entityId', entry: '/entity/signer/signer-1' },
  temporal: { path: '/explore/temporal/:date', entry: '/explore/temporal/2026-11-18' },
  empty: { path: '/entity/:entityType/:entityId', entry: '/entity/organization/100' },
  error: { path: '/entity/:entityType/:entityId', entry: '/entity/organization/100' },
  loading: { path: '/entity/:entityType/:entityId', entry: '/entity/organization/100' },
};

const createEntityHandler = (scenario) => ({ method, pathname, query }) => {
  if (method !== 'GET') return undefined;

  const pending = () => ({ pending: true });
  const failure = () => ({
    status: 500,
    data: { error: 'Preview data unavailable' },
  });

  if (scenario === 'loading' && pathname.startsWith('/decisions/unified')) {
    return pending();
  }

  if (pathname === '/search/suggestions') {
    return {
      data: {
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
      },
    };
  }
  if (pathname === '/notifications/batches/unread-count') {
    return { data: { unread_count: 0 } };
  }

  if (pathname === '/decisions/unified') {
    const view = query.get('view');

    if (view === 'date_range') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      if (scenario === 'empty') {
        return {
          data: buildDateRangePayload({
            hasData: false,
            message: 'Δεν υπάρχουν αποφάσεις για αυτόν τον οργανισμό.',
          }),
        };
      }
      if (scenario === 'signer') {
        return { data: buildDateRangePayload({ entity: PREVIEW_SIGNER_ENTITY }) };
      }
      return { data: buildDateRangePayload({ entity: PREVIEW_ORGANIZATION }) };
    }

    if (view === 'decision_types') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      return { data: { decision_types: PREVIEW_DECISION_TYPES } };
    }

    if (view === 'statistics') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      return { data: PREVIEW_TEMPORAL_STATISTICS };
    }

    if (view === 'decisions') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      const results = scenario === 'temporal'
        ? PREVIEW_DECISIONS.slice(0, 3)
        : PREVIEW_DECISIONS.slice(0, 4);
      return {
        data: {
          results,
          pagination: {
            current_page: 1,
            page_size: 20,
            total_count: results.length,
            total_items: results.length,
            has_next: false,
          },
        },
      };
    }
  }

  const statisticsMatch = matchPath('/entity/:entityType/:entityId/statistics', pathname);
  if (statisticsMatch) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return {
      data: statisticsMatch.entityType === 'signer'
        ? PREVIEW_SIGNER_STATISTICS
        : PREVIEW_STATISTICS,
    };
  }

  if (matchPath('/organizations/:orgUid/top-counterparts', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return {
      data: {
        results: PREVIEW_TOP_ENTITIES,
        pagination: { total_count: PREVIEW_TOP_ENTITIES.length, has_more: false },
      },
    };
  }

  if (pathname === '/direct-assignments/top-pairs') {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    const offset = Number(query.get('offset') || 0);
    const limit = Number(query.get('limit') || 20);
    return { data: { results: PREVIEW_TOP_PAIRS.slice(offset, offset + limit) } };
  }

  if (matchPath('/decisions/:id/content', pathname)) {
    return { data: PREVIEW_DOCUMENT_CONTENT };
  }

  return undefined;
};

const EntityDetailPreviewPage = () => {
  const [scenario, setScenario] = useState('organization');
  const [width, setWidth] = useState('wide');
  const ready = useMockApi(createEntityHandler(scenario));
  const route = ROUTES[scenario];

  return (
    <PreviewShell
      title="Entity details"
      description="EntityDetailPage in organization, signer, and temporal exploration modes, plus the no-data, error, and loading states."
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
        <PreviewCanvas key={scenario} entry={route.entry}>
          <PreviewRoute path={route.path} element={<EntityDetailPage />} />
        </PreviewCanvas>
      ) : null}
    </PreviewShell>
  );
};

export default EntityDetailPreviewPage;
