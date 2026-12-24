import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import AISettingsPage from '../AISettingsPage';

jest.mock('../../api/aiApi', () => ({
  getAISettings: jest.fn(),
  updateAISettings: jest.fn(),
  testAIKey: jest.fn(),
  getAIModels: jest.fn(),
  createAISettingsRow: jest.fn(),
  updateAISettingsRow: jest.fn(),
  deleteAISettingsRow: jest.fn(),
  getModelPreference: jest.fn(),
  updateModelPreference: jest.fn(),
}));

jest.mock('../../components/ModelDropdown', () => () => (
  <div data-testid="model-dropdown" />
));

const {
  getAISettings,
  getAIModels,
  getModelPreference,
  updateModelPreference,
} = require('../../api/aiApi');

const SETTINGS = {
  rows: [],
  ai_enabled: true,
  ai_system_key_accepted: true,
  key_mode: 'SYSTEM',
  system_key_budget_usd: '0.20',
  system_key_spent_usd: '0.07',
  system_key_remaining_usd: '0.13',
  system_key_exhausted: false,
  system_key_configured: true,
};

const renderPage = () =>
  render(
    <MemoryRouter>
      <TranslationProvider>
        <AISettingsPage />
      </TranslationProvider>
    </MemoryRouter>
  );

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
  getAISettings.mockResolvedValue(SETTINGS);
  getAIModels.mockResolvedValue({ models: [] });
  getModelPreference.mockResolvedValue({
    preferred_model: null,
    max_tokens: null,
    skip_ai_confirmation: false,
  });
  updateModelPreference.mockResolvedValue({});
});

test('shows system key allowance, spend and remaining amount', async () => {
  renderPage();

  expect(await screen.findByText('Monthly allowance: $0.20')).toBeInTheDocument();
  expect(screen.getByText('Spent this month: $0.07')).toBeInTheDocument();
  expect(screen.getByText('Remaining this month: $0.13')).toBeInTheDocument();
  expect(
    screen.getByText('Resets on the 1st of each month.')
  ).toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: /use system key/i })
  ).not.toBeInTheDocument();
});

test('shows the exhausted warning', async () => {
  getAISettings.mockResolvedValue({
    ...SETTINGS,
    system_key_spent_usd: '0.20',
    system_key_remaining_usd: '0.00',
    system_key_exhausted: true,
  });
  renderPage();

  expect(
    await screen.findByText(/used this month's system-key AI allowance/i)
  ).toBeInTheDocument();
});

test('shows the missing system key warning', async () => {
  getAISettings.mockResolvedValue({
    ...SETTINGS,
    system_key_configured: false,
  });
  renderPage();

  expect(
    await screen.findByText(/system AI key is not configured/i)
  ).toBeInTheDocument();
});

test('saves the skip-confirmation preference', async () => {
  renderPage();

  const toggle = await screen.findByRole('checkbox', {
    name: 'Skip confirmation before AI actions',
  });
  fireEvent.click(toggle);

  await waitFor(() =>
    expect(updateModelPreference).toHaveBeenCalledWith(null, undefined, true)
  );
});
