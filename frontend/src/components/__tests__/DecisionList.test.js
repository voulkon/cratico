import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import { useAuth } from '../../contexts/AuthContext';
import DecisionList from '../DecisionList';

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

jest.mock('../../api/client', () => ({
  __esModule: true,
  default: { get: jest.fn(), post: jest.fn() },
}));
const apiClient = require('../../api/client').default;

jest.mock('../../api/aiApi', () => ({
  __esModule: true,
  getDecisionAIStatus: jest.fn(),
  getAIModels: jest.fn(),
  getModelPreference: jest.fn(),
  getOneLinerEstimate: jest.fn(),
  getOneLinerEstimates: jest.fn(),
  requestOneLinersBulk: jest.fn(),
  getOneLinersBulkStatus: jest.fn(),
}));
const {
  getDecisionAIStatus,
  getAIModels,
  getModelPreference,
  getOneLinerEstimates,
  requestOneLinersBulk,
  getOneLinersBulkStatus,
} = require('../../api/aiApi');

jest.mock('react-markdown', () => ({ children }) => <div>{children}</div>);
jest.mock('remark-gfm', () => () => {});

const makeDecision = (id, overrides = {}) => ({
  id,
  ada: `ADA${id}`,
  subject: `Decision ${id}`,
  issue_date: '2026-01-01',
  amount: 100,
  decision_type: { uid: 'Δ1', label: 'Type' },
  organization: { uid: '100', label: 'Org' },
  signers: [],
  entities: [],
  has_document_content: false,
  one_liner: null,
  one_liners: [],
  ...overrides,
});

const renderList = (props = {}) =>
  render(
    <MemoryRouter>
      <TranslationProvider>
        <DecisionList
          decisions={[makeDecision(1), makeDecision(2)]}
          loading={false}
          loadingMore={false}
          formatAmount={(value) => String(value)}
          {...props}
        />
      </TranslationProvider>
    </MemoryRouter>
  );

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
  useAuth.mockReturnValue({ isLoaded: true, isSignedIn: true });
  getDecisionAIStatus.mockResolvedValue({
    one_liners: [],
    default_one_liner_id: null,
    one_liner_in_flight: false,
  });
  apiClient.get.mockReset();
  apiClient.get.mockImplementation(() => Promise.resolve({ data: {} }));
  apiClient.post.mockReset();
  apiClient.post.mockResolvedValue({ data: {} });
  getAIModels.mockReset();
  getAIModels.mockResolvedValue({
    models: [
      {
        id: 'test/model',
        name: 'Test Model',
        context_length: 1000,
        pricing: { prompt: '0.000001', completion: '0.000002' },
      },
    ],
    default_model: 'test/model',
  });
  getModelPreference.mockReset();
  getModelPreference.mockResolvedValue({ preferred_model: 'test/model' });
  getOneLinerEstimates.mockReset();
  requestOneLinersBulk.mockReset();
  requestOneLinersBulk.mockResolvedValue({
    status: 'dispatched',
    dispatched: [
      { decision_id: 1, one_liner_id: 10 },
      { decision_id: 2, one_liner_id: 11 },
    ],
    skipped: [],
    missing: [],
  });
  getOneLinersBulkStatus.mockReset();
  getOneLinersBulkStatus.mockResolvedValue({
    decisions: [
      {
        decision_id: 1,
        one_liners: [{ id: 10, attempt: 1, status: 'COMPLETED' }],
        one_liner_in_flight: false,
      },
      {
        decision_id: 2,
        one_liners: [{ id: 11, attempt: 1, status: 'COMPLETED' }],
        one_liner_in_flight: false,
      },
    ],
    in_flight_ids: [],
    missing_ids: [],
  });
});

test('summarizes all loaded decisions through the bulk dialog and refreshes', async () => {
  const onRefresh = jest.fn();
  renderList({ onRefresh });

  fireEvent.click(screen.getByRole('button', { name: /generate one-liners for all 2 decisions/i }));

  expect(screen.getByRole('dialog')).toBeTruthy();
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());

  fireEvent.click(screen.getByRole('button', { name: /summarize 2 decisions/i }));

  await waitFor(() =>
    expect(requestOneLinersBulk).toHaveBeenCalledWith([1, 2], {
      model: 'test/model',
      force: false,
    })
  );
  await waitFor(() =>
    expect(getOneLinersBulkStatus).toHaveBeenCalledWith([1, 2])
  );
  await waitFor(() => expect(onRefresh).toHaveBeenCalled());
});

test('passes the existing count and force flag from the dialog', async () => {
  const onRefresh = jest.fn();
  renderList({
    onRefresh,
    decisions: [
      makeDecision(1, { one_liner: 'Existing.' }),
      makeDecision(2),
    ],
  });

  fireEvent.click(screen.getByRole('button', { name: /generate one-liners for all 2 decisions/i }));
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());
  expect(
    screen.getByText(/1 of 2 decisions already have a one-liner/i)
  ).toBeTruthy();

  fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: /regenerate anyway/i }));

  await waitFor(() =>
    expect(requestOneLinersBulk).toHaveBeenCalledWith([1, 2], {
      model: 'test/model',
      force: true,
    })
  );
});

test('prompts sign-in instead of opening the bulk dialog when signed out', () => {
  useAuth.mockReturnValue({ isLoaded: true, isSignedIn: false });
  const handler = jest.fn();
  window.addEventListener('authRequired', handler);
  renderList();

  fireEvent.click(screen.getByRole('button', { name: /generate one-liners for all 2 decisions/i }));

  expect(handler).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(requestOneLinersBulk).not.toHaveBeenCalled();
  window.removeEventListener('authRequired', handler);
});

test('refreshes without polling when every decision is skipped', async () => {
  const onRefresh = jest.fn();
  requestOneLinersBulk.mockResolvedValue({
    status: 'nothing_to_do',
    dispatched: [],
    skipped: [{ decision_id: 1, reason: 'completed' }],
    missing: [],
  });
  renderList({ onRefresh });

  fireEvent.click(screen.getByRole('button', { name: /generate one-liners for all 2 decisions/i }));
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());
  fireEvent.click(screen.getByRole('button', { name: /summarize 2 decisions/i }));

  await waitFor(() => expect(onRefresh).toHaveBeenCalled());
  expect(getOneLinersBulkStatus).not.toHaveBeenCalled();
});

test('renders bulk actions above list meta and the list meta directly above the list', async () => {
  const DecisionsToolbar = require('../DecisionsToolbar').default;
  const { container } = render(
    <MemoryRouter>
      <TranslationProvider>
        <DecisionsToolbar
          title="Decisions"
          totalCount={2}
          pagination={{ current_page: 1, page_size: 20, total_count: 2 }}
        >
          <DecisionList
            decisions={[makeDecision(1), makeDecision(2)]}
            loading={false}
            loadingMore={false}
            formatAmount={(value) => String(value)}
          />
        </DecisionsToolbar>
      </TranslationProvider>
    </MemoryRouter>
  );

  const button = await screen.findByRole('button', {
    name: /generate one-liners for all 2 decisions/i,
  });
  expect(button.closest('.decisions-toolbar-controls')).toBeNull();
  expect(button.closest('.decisions-list')).toBeNull();
  const actions = button.closest('.decisions-toolbar-actions');
  expect(actions).not.toBeNull();
  expect(actions.closest('.decisions-toolbar-list-section')).not.toBeNull();
  const meta = actions.nextElementSibling;
  expect(meta.className).toContain('decisions-toolbar-list-meta');
  expect(meta.querySelector('.results-summary')).not.toBeNull();
  expect(meta.querySelector('.sort-container')).not.toBeNull();
  expect(meta.nextElementSibling)
    .toContainElement(container.querySelector('.decisions-list'));
});

test('shows a removable chip for direct-only and hides empty active filters', () => {
  const DecisionsToolbar = require('../DecisionsToolbar').default;
  const onDirectOnlyChange = jest.fn();
  const { container } = render(
    <MemoryRouter>
      <TranslationProvider>
        <DecisionsToolbar
          title="Decisions"
          totalCount={2}
          directOnly
          onDirectOnlyChange={onDirectOnlyChange}
        />
      </TranslationProvider>
    </MemoryRouter>
  );

  const filters = container.querySelector('.active-filters');
  expect(filters).not.toBeNull();
  const chip = filters.querySelector('.filter-tag');
  expect(chip.textContent).toMatch(/Direct Assignments Only/i);
  fireEvent.click(chip.querySelector('button'));
  expect(onDirectOnlyChange).toHaveBeenCalledWith(false);

  const { container: clean } = render(
    <MemoryRouter>
      <TranslationProvider>
        <DecisionsToolbar
          title="Decisions"
          totalCount={2}
          directOnly={false}
          onDirectOnlyChange={jest.fn()}
        />
      </TranslationProvider>
    </MemoryRouter>
  );
  expect(clean.querySelector('.active-filters')).toBeNull();
});

test('renders extra bulk actions in the shared bulk actions slot', async () => {
  const DecisionsToolbar = require('../DecisionsToolbar').default;
  const onExport = jest.fn();
  const onRefresh = jest.fn();
  render(
    <MemoryRouter>
      <TranslationProvider>
        <DecisionsToolbar title="Decisions" totalCount={2}>
          <DecisionList
            decisions={[makeDecision(1), makeDecision(2)]}
            loading={false}
            loadingMore={false}
            formatAmount={(value) => String(value)}
            onRefresh={onRefresh}
            bulkActions={[
              { key: 'export', label: 'Export selected', onClick: onExport },
            ]}
          />
        </DecisionsToolbar>
      </TranslationProvider>
    </MemoryRouter>
  );

  const exportButton = await screen.findByRole('button', {
    name: /export selected/i,
  });
  expect(exportButton.closest('.decisions-bulk-actions')).not.toBeNull();
  expect(exportButton.closest('.decisions-toolbar-actions')).not.toBeNull();

  fireEvent.click(exportButton);
  expect(onExport).toHaveBeenCalledWith({
    decisionIds: [1, 2],
    decisions: expect.any(Array),
    refresh: onRefresh,
  });
});
