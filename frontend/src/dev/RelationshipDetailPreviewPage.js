import React, { useState } from 'react';
import RelationshipDetailPage from '../pages/RelationshipDetailPage';
import ViewportContext from '../contexts/ViewportContext';
import PreviewCanvas from './PreviewCanvas';
import PreviewRoute from './PreviewRoute';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import { useMockApi, matchPath } from './useMockApi';
import {
  PREVIEW_DECISIONS,
  PREVIEW_DECISION_TYPES,
  PREVIEW_RELATIONSHIP_STATISTICS,
  PREVIEW_DOCUMENT_CONTENT,
  buildDateRangePayload,
} from './previewData';

const SCENARIOS = [
  { id: 'standard', label: 'Standard' },
  { id: 'empty', label: 'No data' },
  { id: 'error', label: 'Error' },
  { id: 'loading', label: 'Loading' },
];

const DATE_RANGE_URL =
  '/relationship/entity/094123456/org/100?start_date=2026-01-01&end_date=2026-11-30';

const createRelationshipHandler = (scenario) => ({ method, pathname }) => {
  if (method !== 'GET') return undefined;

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

  if (matchPath('/relationship/entity/:afm/org/:orgUid/date-range', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    if (scenario === 'empty') {
      return {
        data: buildDateRangePayload({
          hasData: false,
          message: 'Δεν υπάρχουν αποφάσεις για αυτή τη σχέση.',
        }),
      };
    }
    return { data: buildDateRangePayload() };
  }

  if (matchPath('/relationship/entity/:afm/org/:orgUid/decision-types', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return { data: { decision_types: PREVIEW_DECISION_TYPES } };
  }

  if (matchPath('/relationship/entity/:afm/org/:orgUid/statistics', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return { data: PREVIEW_RELATIONSHIP_STATISTICS };
  }

  if (pathname === '/decisions/unified') {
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

  if (matchPath('/decisions/:id/content', pathname)) {
    return { data: PREVIEW_DOCUMENT_CONTENT };
  }

  return undefined;
};

const RelationshipDetailPreviewPage = () => {
  const [scenario, setScenario] = useState('standard');
  const [width, setWidth] = useState('wide');
  const ready = useMockApi(createRelationshipHandler(scenario));

  const element = (
    <ViewportContext.Provider value={{ isMobile: width === 'mobile' }}>
      <RelationshipDetailPage />
    </ViewportContext.Provider>
  );

  return (
    <PreviewShell
      title="Relationship details"
      description="RelationshipDetailPage between an AFM entity and an organization. Mobile viewport renders the inline entity header and sticky compact bar path instead of portalling into the top bar."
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
        <PreviewCanvas key={`${scenario}-${width}`} entry={DATE_RANGE_URL}>
          <PreviewRoute
            path="/relationship/entity/:afm/org/:orgUid"
            element={element}
          />
        </PreviewCanvas>
      ) : null}
    </PreviewShell>
  );
};

export default RelationshipDetailPreviewPage;
