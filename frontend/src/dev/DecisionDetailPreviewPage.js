import React, { useState } from 'react';
import DecisionDetailPage from '../pages/DecisionDetailPage';
import AnnotatedText from '../components/AnnotatedText';
import AIAnalysesCard from '../components/AIAnalysesCard';
import OneLinerAttemptsCard from '../components/OneLinerAttemptsCard';
import CollapsibleCard from '../components/CollapsibleCard';
import PreviewCanvas from './PreviewCanvas';
import PreviewRoute from './PreviewRoute';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import { useMockApi, matchPath } from './useMockApi';
import {
  PREVIEW_DECISION_DETAIL,
  PREVIEW_DECISION_RELATIONSHIPS,
  PREVIEW_RELATED_DECISIONS,
  PREVIEW_DOCUMENT_CONTENT,
  PREVIEW_PROCESSES,
  PREVIEW_AI_MODELS,
} from './previewData';
import './DecisionDetailPreviewPage.css';

const VIEWS = [
  { id: 'page', label: 'DecisionDetailPage' },
  { id: 'annotated', label: 'AnnotatedText' },
  { id: 'ai', label: 'AIAnalysesCard' },
  { id: 'oneliner', label: 'OneLinerAttemptsCard' },
  { id: 'collapsible', label: 'CollapsibleCard' },
];

const SCENARIOS_BY_VIEW = {
  page: [
    { id: 'full', label: 'Full' },
    { id: 'no-document', label: 'No document' },
    { id: 'error', label: 'Error' },
    { id: 'loading', label: 'Loading' },
  ],
  annotated: [
    { id: 'all', label: 'All highlights' },
    { id: 'none', label: 'No highlights' },
  ],
  ai: [
    { id: 'completed', label: 'Completed' },
    { id: 'mixed', label: 'Running and failed' },
    { id: 'empty', label: 'Empty' },
  ],
  oneliner: [
    { id: 'completed', label: 'Completed' },
    { id: 'running', label: 'Running' },
    { id: 'empty', label: 'Empty' },
  ],
  collapsible: [
    { id: 'open', label: 'Open' },
    { id: 'closed', label: 'Closed' },
  ],
};

const ACTIVE_ALL = new Set(['amounts', 'afms']);
const ACTIVE_NONE = new Set();

const AI_ANALYSES_COMPLETED = [
  {
    id: 1,
    status: 'COMPLETED',
    model_used: 'preview/fast',
    cost_usd: 0.0021,
    completed_at: '2026-11-18T12:10:00Z',
    summary: 'Preview AI summary for visual inspection of the expanded state.',
  },
  {
    id: 2,
    status: 'COMPLETED',
    model_used: 'preview/deep',
    cost_usd: 0.0095,
    completed_at: '2026-11-18T12:30:00Z',
    summary: 'Second preview summary from a deeper model configuration.',
  },
];

const AI_ANALYSES_MIXED = [
  ...AI_ANALYSES_COMPLETED.slice(0, 1),
  { id: 3, status: 'RUNNING', model_used: 'preview/deep' },
  {
    id: 4,
    status: 'FAILED',
    model_used: 'preview/fast',
    error_message: 'Preview failure message.',
  },
];

const createDecisionHandler = (scenario) => ({ method, pathname, query }) => {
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

  const pending = () => ({ pending: true });
  const failure = () => ({
    status: 500,
    data: { error: 'Preview data unavailable' },
  });

  if (method !== 'GET') {
    if (pathname === '/ai/models' && method === 'POST') {
      return { data: { status: 'synced' } };
    }
    return { data: { status: 'queued' } };
  }

  if (pathname === '/processes') {
    return { data: { processes: PREVIEW_PROCESSES } };
  }
  if (pathname === '/ai/models') {
    return { data: { models: PREVIEW_AI_MODELS, default_model: 'preview/fast' } };
  }
  if (pathname === '/ai/model-preference') {
    return { data: { preferred_model: 'preview/fast', max_tokens: null } };
  }
  if (matchPath('/ai/decisions/:id/one-liner/estimate', pathname)) {
    return {
      data: {
        decision_id: PREVIEW_DECISION_DETAIL.id,
        model: query.get('model') || 'preview/fast',
        input_tokens: 1200,
        system_tokens: 85,
        output_tokens: 64,
        input_cost_usd: '0.000240',
        system_cost_usd: '0.000017',
        output_cost_usd: '0.000063',
        estimated_cost_usd: '0.000320',
        pricing_available: true,
        input_basis: 'extraction',
      },
    };
  }

  if (matchPath('/ai/decisions/:id/status', pathname)) {
    const oneLiners = (PREVIEW_DECISION_DETAIL.one_liners || []).map(
      ({ id, attempt, status }) => ({ id, attempt, status })
    );
    return {
      data: {
        decision_id: PREVIEW_DECISION_DETAIL.id,
        one_liners: oneLiners,
        default_one_liner_id: PREVIEW_DECISION_DETAIL.default_one_liner?.id ?? null,
        one_liner_in_flight: oneLiners.some(
          (a) => a.status === 'RUNNING' || a.status === 'PENDING'
        ),
      },
    };
  }

  if (matchPath('/decisions/:id/content', pathname)) {
    if (scenario === 'loading') return pending();
    if (scenario === 'no-document') return { data: { status: 'NOT_FOUND' } };
    return { data: PREVIEW_DOCUMENT_CONTENT };
  }

  const decisionMatch = matchPath('/decisions/:id', pathname);
  if (decisionMatch) {
    if (scenario === 'loading') return pending();
    if (scenario === 'error') return failure();
    return { data: PREVIEW_DECISION_DETAIL };
  }

  if (matchPath('/decisions/:id/entities', pathname)) {
    return { data: { relationships: PREVIEW_DECISION_RELATIONSHIPS } };
  }

  if (matchPath('/decisions/:id/related', pathname)) {
    return { data: { results: PREVIEW_RELATED_DECISIONS } };
  }

  return undefined;
};

const DecisionDetailPreviewPage = () => {
  const [viewId, setViewId] = useState('page');
  const [scenario, setScenario] = useState('full');
  const [width, setWidth] = useState('wide');
  const [feedback, setFeedback] = useState(null);
  const [selectedModel, setSelectedModel] = useState('');
  const ready = useMockApi(createDecisionHandler(scenario));

  const scenarioOptions = SCENARIOS_BY_VIEW[viewId];

  const handleViewChange = (nextView) => {
    setViewId(nextView);
    setScenario(SCENARIOS_BY_VIEW[nextView][0].id);
    setFeedback(null);
  };

  const handleScenarioChange = (nextScenario) => {
    setScenario(nextScenario);
    setFeedback(null);
  };

  const renderPreview = () => {
    if (viewId === 'page') {
      return (
        <PreviewRoute
          path="/decision/:ada"
          element={<DecisionDetailPage />}
        />
      );
    }

    if (viewId === 'annotated') {
      return (
        <div className="decision-detail-preview__component">
          <AnnotatedText
            rawText={PREVIEW_DOCUMENT_CONTENT.raw_text}
            runs={scenario === 'all' ? PREVIEW_DOCUMENT_CONTENT.runs : []}
            activeProcesses={scenario === 'all' ? ACTIVE_ALL : ACTIVE_NONE}
            processList={PREVIEW_PROCESSES}
            onSpanClick={(region) => {
              setFeedback(`Span selected: ${region.from}-${region.to} (${[...region.processes].join(', ')})`);
            }}
          />
          <p className="decision-detail-preview__feedback" role="status">
            {feedback || 'Click a highlighted span to see its region feedback.'}
          </p>
        </div>
      );
    }

    if (viewId === 'ai') {
      const analyses = scenario === 'completed'
        ? AI_ANALYSES_COMPLETED
        : scenario === 'mixed'
          ? AI_ANALYSES_MIXED
          : [];
      return (
        <div className="decision-detail-preview__component">
          <AIAnalysesCard
            variant="summary"
            analyses={analyses}
            models={PREVIEW_AI_MODELS}
            selectedModel={selectedModel}
            onSelectModel={setSelectedModel}
            onRequestSummary={(model) => {
              setFeedback(`Summary requested with model: ${model || 'pipeline default'}`);
            }}
            requesting={false}
          />
          <AIAnalysesCard
            variant="history"
            analyses={analyses}
            models={PREVIEW_AI_MODELS}
            selectedModel={selectedModel}
            onSelectModel={setSelectedModel}
            onRequestSummary={() => {}}
            requesting={false}
          />
          <p className="decision-detail-preview__feedback" role="status">
            {feedback || 'Request a new summary; past analyses render below.'}
          </p>
        </div>
      );
    }

    if (viewId === 'oneliner') {
      const baseAttempts = PREVIEW_DECISION_DETAIL.one_liners;
      const attempts = scenario === 'completed'
        ? baseAttempts
        : scenario === 'running'
          ? [
              ...baseAttempts,
              { id: 503, attempt: 3, status: 'RUNNING', model: 'preview/fast' },
            ]
          : [];
      return (
        <div className="decision-detail-preview__component">
          <OneLinerAttemptsCard
            variant="summary"
            attempts={attempts}
            defaultOneLinerId={501}
            onRegenerate={() => setFeedback('One-liner regeneration requested.')}
            requesting={false}
            decisionRef={PREVIEW_DECISION_DETAIL.id}
          />
          <OneLinerAttemptsCard
            variant="history"
            attempts={attempts}
            defaultOneLinerId={501}
            onRegenerate={() => {}}
            requesting={false}
          />
          <p className="decision-detail-preview__feedback" role="status">
            {feedback || 'Request regeneration; earlier attempts render below.'}
          </p>
        </div>
      );
    }

    return (
      <div className="decision-detail-preview__component">
        <CollapsibleCard
          key={scenario}
          title="Sample section"
          subtitle="(3 items)"
          badge={<span className="decision-detail-preview__badge">Preview</span>}
          defaultOpen={scenario === 'open'}
        >
          <div className="decision-detail-preview__card-body">
            <p>Section body content rendered inside the canonical CollapsibleCard shell.</p>
          </div>
        </CollapsibleCard>
      </div>
    );
  };

  return (
    <PreviewShell
      title="Decision details"
      description="DecisionDetailPage plus standalone fixtures for AnnotatedText, AIAnalysesCard, OneLinerAttemptsCard, and CollapsibleCard."
      width={width}
      onWidthChange={setWidth}
      controls={
        <>
          <PreviewOptions
            legend="View"
            options={VIEWS}
            value={viewId}
            onChange={handleViewChange}
          />
          <PreviewOptions
            legend="Scenario"
            options={scenarioOptions}
            value={scenario}
            onChange={handleScenarioChange}
          />
        </>
      }
    >
      {ready ? (
        <PreviewCanvas
          key={`${viewId}-${scenario}`}
          entry={viewId === 'page' ? '/decision/ΑΔΑ-PREVIEW-101' : '/'}
        >
          {renderPreview()}
        </PreviewCanvas>
      ) : null}
    </PreviewShell>
  );
};

export default DecisionDetailPreviewPage;
