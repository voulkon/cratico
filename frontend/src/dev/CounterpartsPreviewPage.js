import React, { useState } from 'react';
import TopRelationshipPairs from '../components/TopRelationshipPairs';
import TopCounterparts from '../components/TopCounterparts';
import { useMockApi, matchPath } from './useMockApi';
import PreviewCanvas from './PreviewCanvas';
import PreviewRoute from './PreviewRoute';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import {
  PREVIEW_TOP_PAIRS,
  PREVIEW_TOP_PAIRS_GENERAL,
  PREVIEW_TOP_ORGANIZATIONS,
  PREVIEW_TOP_ENTITIES,
} from './previewData';
import './CounterpartsPreviewPage.css';

const DATE_RANGE = { start_date: '2026-01-01', end_date: '2026-11-30' };

const COMPONENTS = [
  { id: 'pairs', label: 'Top relationship pairs' },
  { id: 'entity', label: 'Top organizations (entity)' },
  { id: 'organization', label: 'Top entities (organization)' },
];

const SCENARIOS = [
  { id: 'populated', label: 'Populated' },
  { id: 'empty', label: 'Empty' },
  { id: 'error', label: 'Error' },
  { id: 'loading', label: 'Loading' },
];

const filterBySearch = (items, query, labelKey) => {
  const search = (query.get('q') || '').trim().toLowerCase();
  if (!search) return items;
  return items.filter((item) => (item[labelKey] || '').toLowerCase().includes(search));
};

const createHandler = (scenario) => ({ method, pathname, query }) => {
  if (method !== 'GET') return undefined;

  const pending = () => ({ pending: true });
  const failure = () => ({
    status: 500,
    data: { error: 'Preview data unavailable' },
  });

  const matchPairs = pathname === '/direct-assignments/top-pairs';
  const matchGeneralPairs = pathname === '/explore/temporal/top-relationships';
  const orgCounterpartsMatch = matchPath('/organizations/:orgUid/top-counterparts', pathname);
  const entityOrganizationsMatch = matchPath('/entities/:afm/top-organizations', pathname);

  if (matchPairs || matchGeneralPairs) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();

    const items = scenario === 'empty'
      ? []
      : matchPairs
        ? PREVIEW_TOP_PAIRS
        : PREVIEW_TOP_PAIRS_GENERAL;

    const offset = Number(query.get('offset') || 0);
    const limit = Number(query.get('limit') || 20);
    const page = items.slice(offset, offset + limit);

    if (matchPairs) {
      return { data: { results: page } };
    }
    return {
      data: {
        results: page,
        pagination: { total_count: items.length },
      },
    };
  }

  if (orgCounterpartsMatch || entityOrganizationsMatch) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();

    const items = scenario === 'empty'
      ? []
      : orgCounterpartsMatch
        ? PREVIEW_TOP_ENTITIES
        : PREVIEW_TOP_ORGANIZATIONS;

    const filtered = filterBySearch(
      items,
      query,
      orgCounterpartsMatch ? 'entity_name' : 'organization_label'
    );
    const offset = Number(query.get('offset') || 0);
    const limit = Number(query.get('limit') || 10);
    const page = filtered.slice(offset, offset + limit);

    return {
      data: {
        results: page,
        pagination: {
          total_count: filtered.length,
          has_more: offset + page.length < filtered.length,
        },
      },
    };
  }

  return undefined;
};

const CounterpartsPreviewPage = () => {
  const [componentId, setComponentId] = useState(COMPONENTS[0].id);
  const [scenario, setScenario] = useState('populated');
  const [width, setWidth] = useState('wide');
  const ready = useMockApi(createHandler(scenario));

  const renderComponent = () => {
    if (componentId === 'pairs') {
      return (
        <TopRelationshipPairs
          dateRange={DATE_RANGE}
          limit={6}
          showDirectAssignmentsToggle
          defaultDirectAssignmentsOnly
          enableInfiniteScroll={false}
        />
      );
    }

    if (componentId === 'entity') {
      return (
        <TopCounterparts
          type="entity"
          id="094123456"
          dateRange={DATE_RANGE}
          limit={5}
        />
      );
    }

    return (
      <TopCounterparts
        type="organization"
        id="100"
        dateRange={DATE_RANGE}
        limit={5}
      />
    );
  };

  const showEmptyNote =
    componentId !== 'pairs' && (scenario === 'empty' || scenario === 'error');

  const preview = (
    <div className="counterparts-preview">
      {renderComponent()}
      {showEmptyNote && (
        <p className="counterparts-preview__note">
          TopCounterparts returns null when the response is empty or fails, so the
          section disappears from the page.
        </p>
      )}
    </div>
  );

  return (
    <PreviewShell
      title="Counterpart relations"
      description="TopRelationshipPairs and TopCounterparts standalone, with direct-assignment filtering, search, pagination, and empty/error/loading states."
      width={width}
      onWidthChange={setWidth}
      controls={
        <>
          <PreviewOptions
            legend="Component"
            options={COMPONENTS}
            value={componentId}
            onChange={setComponentId}
          />
          <PreviewOptions
            legend="Scenario"
            options={SCENARIOS}
            value={scenario}
            onChange={setScenario}
          />
        </>
      }
    >
      {ready ? (
        <PreviewCanvas
          key={`${componentId}-${scenario}`}
          entry="/dev/counterparts"
        >
          <PreviewRoute path="/dev/counterparts" element={preview} />
        </PreviewCanvas>
      ) : null}
    </PreviewShell>
  );
};

export default CounterpartsPreviewPage;
