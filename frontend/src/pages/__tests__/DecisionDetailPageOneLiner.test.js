import React from 'react';
import { fireEvent, render, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import { ThemeProvider } from '../../contexts/ThemeContext';
import { AuthProvider } from '../../contexts/AuthContext';
import { AuthConfigProvider } from '../../contexts/AuthConfigContext';
import { ViewportProvider } from '../../contexts/ViewportContext';
import DecisionDetailPage from '../DecisionDetailPage';
import { PREVIEW_DECISION_DETAIL } from '../../dev/previewData';

jest.mock('../../contexts/AuthContext', () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ isLoaded: true, isSignedIn: true }),
}));

jest.mock('../../api/client', () => ({
  __esModule: true,
  default: { get: jest.fn(), post: jest.fn() },
}));
jest.mock('react-markdown', () => ({ children }) => <div>{children}</div>);
jest.mock('remark-gfm', () => () => {});
const apiClient = require('../../api/client').default;

const EMPTY_DECISION = {
  ...PREVIEW_DECISION_DETAIL,
  one_liners: [],
  default_one_liner: null,
  ai_analyses: [],
};

const COMPLETED_ONE_LINER = {
  id: 9001,
  attempt: 1,
  status: 'COMPLETED',
  model: 'preview/fast',
  one_liner: 'Νέα σύνοψη από τον έλεγχο.',
  prompt_kind: 'batch_one_liner',
  extraction_provider: 'PYMUPDF',
  cost_usd: 0.001,
  completed_at: '2026-11-18T12:00:00Z',
};

const COMPLETED_DECISION = {
  ...EMPTY_DECISION,
  one_liners: [COMPLETED_ONE_LINER],
  default_one_liner: COMPLETED_ONE_LINER,
};

const AUTH_CONFIG = {
  authentication: { required: false, allowlist_enabled: false },
  password_requirements: { min_length: 8 },
  auth_methods: ['django'],
  clerk_publishable_key: null,
  search: { debounce_ms: 300 },
};

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/decision/ADA-PREVIEW-101']}>
      <AuthConfigProvider>
        <TranslationProvider>
          <ThemeProvider>
            <AuthProvider>
              <ViewportProvider>
                <Routes>
                  <Route
                    path="/decision/:ada"
                    element={<DecisionDetailPage />}
                  />
                </Routes>
              </ViewportProvider>
            </AuthProvider>
          </ThemeProvider>
        </TranslationProvider>
      </AuthConfigProvider>
    </MemoryRouter>
  );

describe('DecisionDetailPage one-liner status polling', () => {
  beforeEach(() => {
    window.confirm = jest.fn(() => true);
  });

  test('shows the completed one-liner after a requested generation finishes', async () => {
    let phase = 'empty';

    apiClient.get.mockReset();
    apiClient.post.mockReset();
    apiClient.post.mockImplementation((url) => {
      if (url.includes('/one-liner/')) {
        phase = 'queued';
        return Promise.resolve({
          data: { status: 'dispatched', one_liner_id: COMPLETED_ONE_LINER.id },
        });
      }
      return Promise.resolve({ data: {} });
    });
    apiClient.get.mockImplementation((url) => {
      if (url.includes('/system/config/auth/')) {
        return Promise.resolve({ data: AUTH_CONFIG });
      }
      if (url.includes('/ai/model-preference/')) {
        return Promise.resolve({
          data: { preferred_model: null },
        });
      }
      if (url.includes('/ai/decisions/') && url.includes('/status/')) {
        if (phase === 'queued') phase = 'completed';
        return Promise.resolve({
          data: {
            decision_id: EMPTY_DECISION.id,
            one_liners:
              phase === 'completed'
                ? [
                    {
                      id: COMPLETED_ONE_LINER.id,
                      attempt: COMPLETED_ONE_LINER.attempt,
                      status: COMPLETED_ONE_LINER.status,
                    },
                  ]
                : [],
            default_one_liner_id:
              phase === 'completed' ? COMPLETED_ONE_LINER.id : null,
            one_liner_in_flight: false,
          },
        });
      }
      if (/\/decisions\/[^/]+\/content\//.test(url)) {
        return Promise.resolve({ data: { status: 'NOT_FOUND' } });
      }
      if (/\/decisions\/[^/]+\/entities\/$/.test(url)) {
        return Promise.resolve({ data: { relationships: [] } });
      }
      if (/\/decisions\/[^/]+\/related\/$/.test(url)) {
        return Promise.resolve({ data: { results: [] } });
      }
      if (url === '/processes/') {
        return Promise.resolve({ data: { processes: [] } });
      }
      if (/\/decisions\/[^/]+\/$/.test(url)) {
        return Promise.resolve({
          data: phase === 'completed' ? COMPLETED_DECISION : EMPTY_DECISION,
        });
      }
      return Promise.resolve({ data: { results: [] } });
    });

    const { container } = renderPage();

    await waitFor(() =>
      expect(container.querySelector('.ai-one-liner-empty button')).not.toBeNull()
    );
    fireEvent.click(container.querySelector('.ai-one-liner-empty button'));

    await waitFor(() =>
      expect(container.querySelector('.ai-one-liner-current')?.textContent).toContain(
        'Νέα σύνοψη από τον έλεγχο.'
      )
    );
    expect(apiClient.post).toHaveBeenCalledWith(
      `/ai/decisions/${EMPTY_DECISION.id}/one-liner/`,
      { force: true }
    );
    expect(
      apiClient.get.mock.calls.some(([url]) =>
        url.includes('/ai/decisions/ADA-PREVIEW-101/status/')
      )
    ).toBe(true);
  });
});
