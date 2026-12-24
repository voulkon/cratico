import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import { useAuth } from '../../contexts/AuthContext';
import DecisionCard from '../DecisionCard';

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
}));
const { getDecisionAIStatus } = require('../../api/aiApi');

// react-markdown / remark-gfm are pure ESM and jest 27 can't resolve them.
jest.mock('react-markdown', () => ({ children }) => <div>{children}</div>);
jest.mock('remark-gfm', () => () => {});

const BASE_DECISION = {
  id: 123,
  ada: 'ADA123',
  subject: 'Test decision',
  issue_date: '2026-01-01',
  amount: 100,
  decision_type: { uid: 'Δ1', label: 'Type' },
  organization: { uid: '100', label: 'Org' },
  signers: [],
  has_document_content: true,
  one_liner: null,
};

const makeDecision = (overrides = {}) => ({ ...BASE_DECISION, ...overrides });

const renderCard = (decision = makeDecision()) =>
  render(
    <MemoryRouter>
      <TranslationProvider>
        <DecisionCard
          decision={decision}
          formatAmount={(value) => String(value)}
          index={0}
          isLastItem
        />
      </TranslationProvider>
    </MemoryRouter>
  );

const openSection = (container, selector) => {
  const el = container.querySelector(selector);
  expect(el).not.toBeNull();
  el.open = true;
  fireEvent(el, new Event('toggle'));
};

const calledWith = (url) =>
  apiClient.get.mock.calls.some(([requested]) => requested === url);

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
  useAuth.mockReturnValue({ isLoaded: true, isSignedIn: true });
  getDecisionAIStatus.mockResolvedValue({
    one_liners: [],
    default_one_liner_id: null,
    one_liner_in_flight: false,
  });
  apiClient.post.mockReset();
  apiClient.post.mockResolvedValue({ data: {} });
  apiClient.get.mockReset();
  apiClient.get.mockImplementation((url) => {
    if (url === '/decisions/123/content/') {
      return Promise.resolve({
        data: {
          status: 'COMPLETED',
          raw_text: 'Extracted body.',
          character_count: 15,
          page_count: 1,
          extraction_provider: 'PYMUPDF',
          processing_time_ms: 12,
        },
      });
    }
    if (url === '/decisions/123/') {
      return Promise.resolve({
        data: {
          one_liners: [],
          default_one_liner: null,
        },
      });
    }
    return Promise.resolve({ data: {} });
  });
});

describe('DecisionCard lazy detail loading', () => {
  test('collapsed cards make no detail or content request on mount', () => {
    renderCard();

    expect(calledWith('/decisions/123/')).toBe(false);
    expect(calledWith('/decisions/123/content/')).toBe(false);
  });

  test('prompts sign-in instead of running the one-liner when signed out', () => {
    useAuth.mockReturnValue({ isLoaded: true, isSignedIn: false });
    const handler = jest.fn();
    window.addEventListener('authRequired', handler);
    renderCard();

    fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

    expect(handler).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(apiClient.post).not.toHaveBeenCalled();
    window.removeEventListener('authRequired', handler);
  });

  test('renders the list one-liner without fetching detail', () => {
    renderCard(makeDecision({ one_liner: 'Seeded one-liner.' }));

    expect(screen.getByText('Seeded one-liner.')).toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  test('expanding the document section fetches content on demand', async () => {
    const { container } = renderCard();

    expect(calledWith('/decisions/123/content/')).toBe(false);

    openSection(container, 'details.dc-content-collapsible');

    await waitFor(() =>
      expect(calledWith('/decisions/123/content/')).toBe(true)
    );
    await waitFor(() =>
      expect(screen.getByText('Extracted body.')).toBeInTheDocument()
    );
  });

  test('does not fetch content when the row has none', () => {
    const { container } = renderCard(
      makeDecision({ has_document_content: false })
    );

    openSection(container, 'details.dc-content-collapsible');

    expect(calledWith('/decisions/123/content/')).toBe(false);
  });

  test('requests a one-liner immediately without a confirmation dialog', async () => {
    apiClient.post.mockResolvedValueOnce({
      data: { status: 'already_completed' },
    });
    renderCard();

    fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        '/ai/decisions/123/one-liner/',
        {}
      )
    );
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  test('surfaces AI request errors through the app alert event', async () => {
    apiClient.post.mockRejectedValueOnce({
      response: {
        status: 403,
        data: {
          error: 'email_verification_required',
          detail: 'Email verification is required to use the system AI key',
        },
      },
    });
    const handler = jest.fn();
    window.addEventListener('appAlert', handler);
    renderCard();

    fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

    await waitFor(() => expect(handler).toHaveBeenCalledTimes(1));
    expect(handler.mock.calls[0][0].detail).toEqual({
      code: 'email_verification_required',
      message: 'Email verification is required to use the system AI key',
    });
    window.removeEventListener('appAlert', handler);
  });
});

describe('DecisionCard dual amounts and all counterparts', () => {
  const entities = [
    { role: 'grantee', entity: { afm: '1', name: 'Vendor One' }, total_amount: 10, occurrences: 1, parent_key_paths: ['a'] },
    { role: 'sponsorAFMName', entity: { afm: '1', name: 'Vendor One' }, total_amount: 5, occurrences: 2, parent_key_paths: ['b', 'c'] },
    ...Array.from({ length: 6 }, (_, i) => ({
      role: 'grantee',
      entity: { afm: String(i + 2), name: `Vendor ${i + 2}` },
      total_amount: 1,
      occurrences: 1,
      parent_key_paths: ['x'],
    })),
    { role: 'org', entity: { afm: '900', name: 'Org Row' }, total_amount: 0, occurrences: 1, parent_key_paths: [] },
  ];

  const dualDecision = makeDecision({
    decision_total_amount: 1000000,
    counterpart_amount: 15,
    counterpart_afm: '1',
    entity_count: 7,
    entities,
  });

  test('shows the total aligned with the counterpart rows, without an amount label', () => {
    const { container } = renderCard(dualDecision);

    expect(container.querySelector('.amount-label')).toBeNull();
    expect(container.querySelector('.counterpart-total-amount')).toHaveTextContent('1000000');
    expect(container.querySelector('.counterpart-amount-display')).toHaveTextContent('15');
    expect(screen.getAllByText('Vendor One').length).toBeGreaterThan(0);
  });

  test('renders occurrences and never renders org rows', () => {
    renderCard(dualDecision);

    expect(screen.getAllByText(/Vendor One/).length).toBeGreaterThan(0);
    expect(screen.queryByText('Org Row')).not.toBeInTheDocument();
    expect(screen.getByText(/×3/)).toBeInTheDocument();
  });

  test('expands to all counterparts', () => {
    const { container } = renderCard(dualDecision);

    expect(screen.queryByText('Vendor 7')).not.toBeInTheDocument();
    fireEvent.click(container.querySelector('.counterpart-entities-toggle'));
    expect(screen.getByText('Vendor 7')).toBeInTheDocument();
  });
});
