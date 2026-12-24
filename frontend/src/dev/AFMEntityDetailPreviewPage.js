import React, { useState } from 'react';
import AFMEntityDetailPage from '../pages/AFMEntityDetailPage';
import PreviewCanvas from './PreviewCanvas';
import PreviewRoute from './PreviewRoute';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import { useMockApi, matchPath } from './useMockApi';
import {
  PREVIEW_AFM_ENTITY,
  PREVIEW_AFM_ENTITY_NO_GEMI,
  PREVIEW_COMPANY,
  PREVIEW_AFM_STATISTICS,
  PREVIEW_DECISIONS,
  PREVIEW_DECISION_TYPES,
  PREVIEW_TOP_ORGANIZATIONS,
  PREVIEW_DOCUMENT_CONTENT,
  buildDateRangePayload,
} from './previewData';

const SCENARIOS = [
  { id: 'full', label: 'Full profile' },
  { id: 'no-company', label: 'No GEMI record' },
  { id: 'gemi-error', label: 'GEMI request error' },
  { id: 'empty', label: 'No data' },
  { id: 'error', label: 'Error' },
  { id: 'loading', label: 'Loading' },
];

const createAfmHandler = (scenario) => ({ method, pathname, query }) => {
  const pending = () => ({ pending: true });
  const failure = () => ({
    status: 500,
    data: { error: 'Preview data unavailable' },
  });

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

  if (method === 'POST' && matchPath('/entity/afm/:afm/request-fetch', pathname)) {
    if (scenario === 'gemi-error') return failure();
    return { data: { status: 'queued' } };
  }

  if (method !== 'GET') return undefined;

  if (scenario === 'loading' && pathname === '/decisions/unified') {
    return pending();
  }

  if (matchPath('/entity/afm/:afm/gemi-status', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    const entity = scenario === 'no-company' || scenario === 'gemi-error'
      ? PREVIEW_AFM_ENTITY_NO_GEMI
      : PREVIEW_AFM_ENTITY;
    return {
      data: {
        afm: entity.afm,
        gemi_lookup_attempted: entity.gemi_lookup_attempted,
        gemi_lookup_success: entity.gemi_lookup_success,
        gemi_companies_count: entity.gemi_companies_count,
        queue_status: entity.queue_status,
      },
    };
  }

  const getEntityMatch = matchPath('/entity/afm/:afm', pathname);
  if (getEntityMatch) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    if (scenario === 'no-company' || scenario === 'gemi-error') {
      return { data: { entity: PREVIEW_AFM_ENTITY_NO_GEMI } };
    }
    return { data: { entity: PREVIEW_AFM_ENTITY } };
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
            message: 'Δεν υπάρχουν αποφάσεις για αυτό το ΑΦΜ.',
          }),
        };
      }
      return { data: buildDateRangePayload() };
    }

    if (view === 'statistics') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      return { data: PREVIEW_AFM_STATISTICS };
    }

    if (view === 'decision_types') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      return { data: { decision_types: PREVIEW_DECISION_TYPES } };
    }

    if (view === 'decisions') {
      if (scenario === 'loading') return pending();
      if (scenario === 'error') return failure();
      const results = PREVIEW_DECISIONS.slice(0, 4);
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

  if (matchPath('/companies/afm/:afm', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'full') return { data: PREVIEW_COMPANY };
    return { data: null };
  }

  if (matchPath('/entities/:afm/top-organizations', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return {
      data: {
        results: PREVIEW_TOP_ORGANIZATIONS,
        pagination: {
          total_count: PREVIEW_TOP_ORGANIZATIONS.length,
          has_more: false,
        },
      },
    };
  }

  if (matchPath('/decisions/:id/content', pathname)) {
    return { data: PREVIEW_DOCUMENT_CONTENT };
  }

  return undefined;
};

const AFMEntityDetailPreviewPage = () => {
  const [scenario, setScenario] = useState('full');
  const [width, setWidth] = useState('wide');
  const ready = useMockApi(createAfmHandler(scenario));

  return (
    <PreviewShell
      title="AFM entity details"
      description="AFMEntityDetailPage with the GEMI company profile grid, fetch-request states, and no-data/error/loading variants. Use the Load statistics and GEMI request buttons to exercise those states."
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
        <PreviewCanvas key={scenario} entry="/entity/afm/094123456">
          <PreviewRoute path="/entity/afm/:afm" element={<AFMEntityDetailPage />} />
        </PreviewCanvas>
      ) : null}
    </PreviewShell>
  );
};

export default AFMEntityDetailPreviewPage;
