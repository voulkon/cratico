import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import OneLinerAttemptsCard from '../OneLinerAttemptsCard';

jest.mock('../../api/aiApi', () => ({
  __esModule: true,
  getOneLinerEstimate: jest.fn(),
  getAIModels: jest.fn(),
  getModelPreference: jest.fn(),
}));
const { getOneLinerEstimate, getAIModels, getModelPreference } = require('../../api/aiApi');

const renderCard = (props = {}) =>
  render(
    <TranslationProvider>
      <OneLinerAttemptsCard
        attempts={[]}
        onRegenerate={jest.fn()}
        {...props}
      />
    </TranslationProvider>
  );

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
  getOneLinerEstimate.mockReset();
  getOneLinerEstimate.mockResolvedValue({
    pricing_available: true,
    estimated_cost_usd: '0.000320',
    input_cost_usd: '0.000240',
    system_cost_usd: '0.000017',
    output_cost_usd: '0.000063',
    input_tokens: 1200,
    system_tokens: 85,
    output_tokens: 64,
    model: 'test/model',
    input_basis: 'extraction',
  });
  getAIModels.mockReset();
  getAIModels.mockResolvedValue({
    models: [
      {
        id: 'test/model',
        name: 'Test Model',
        context_length: 1000,
        pricing: { prompt: '0.000001', completion: '0.000002' },
      },
      {
        id: 'qwen/qwen3.7-flash',
        name: 'Qwen Flash',
        context_length: 1000,
        pricing: { prompt: '0.0000005', completion: '0.000001' },
      },
    ],
    default_model: 'test/model',
  });
  getModelPreference.mockReset();
  getModelPreference.mockResolvedValue({ preferred_model: 'test/model' });
});

test('runs the create action immediately without a confirmation dialog', () => {
  const onRegenerate = jest.fn();
  renderCard({ onRegenerate });

  fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

  expect(screen.queryByRole('dialog')).toBeNull();
  expect(onRegenerate).toHaveBeenCalledTimes(1);
});

test('prompts sign-in instead of running the action when auth is required', () => {
  const onRegenerate = jest.fn();
  const handler = jest.fn();
  window.addEventListener('authRequired', handler);
  renderCard({ onRegenerate, requiresAuth: true });

  fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

  expect(handler).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(onRegenerate).not.toHaveBeenCalled();
  window.removeEventListener('authRequired', handler);
});

test('asks for confirmation before regenerating an existing one-liner', async () => {
  const onRegenerate = jest.fn();
  renderCard({
    onRegenerate,
    decisionRef: 123,
    attempts: [{ id: 1, attempt: 1, status: 'COMPLETED', one_liner: 'Existing.' }],
  });

  fireEvent.click(screen.getByRole('button', { name: /regenerate one-liner/i }));

  expect(onRegenerate).not.toHaveBeenCalled();
  expect(screen.getByRole('dialog')).toBeTruthy();
  expect(getOneLinerEstimate).not.toHaveBeenCalled();
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());
  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  expect(await screen.findByText(/0\.0003/)).toBeTruthy();
  expect(getOneLinerEstimate).toHaveBeenCalledWith(123, 'test/model');
  expect(screen.getByText(/test\/model/)).toBeTruthy();
  expect(screen.getByText(/1,200/)).toBeTruthy();
  expect(screen.getByText(/85/)).toBeTruthy();
  expect(screen.getByText(/64/)).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: /regenerate anyway/i }));

  expect(onRegenerate).toHaveBeenCalledTimes(1);
  expect(onRegenerate).toHaveBeenCalledWith('test/model');
  expect(screen.queryByRole('dialog')).toBeNull();
});

test('lets the user pick a model and estimate only when asked', async () => {
  const onRegenerate = jest.fn();
  const { container } = renderCard({
    onRegenerate,
    decisionRef: 123,
    attempts: [{ id: 1, attempt: 1, status: 'COMPLETED', one_liner: 'Existing.' }],
  });

  fireEvent.click(screen.getByRole('button', { name: /regenerate one-liner/i }));
  await waitFor(() =>
    expect(screen.getByText(/Test Model/)).toBeTruthy()
  );

  fireEvent.click(container.querySelector('.ai-model-dropdown-trigger'));
  fireEvent.click(screen.getByText('Qwen Flash'));
  expect(getOneLinerEstimate).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  await waitFor(() =>
    expect(getOneLinerEstimate).toHaveBeenCalledWith(123, 'qwen/qwen3.7-flash')
  );

  fireEvent.click(screen.getByRole('button', { name: /regenerate anyway/i }));
  expect(onRegenerate).toHaveBeenCalledWith('qwen/qwen3.7-flash');
});

test('lets the user switch between multiple completed one-liners', () => {
  renderCard({
    defaultOneLinerId: 2,
    attempts: [
      {
        id: 1,
        attempt: 1,
        status: 'COMPLETED',
        one_liner: 'Older summary.',
        model: 'model/older',
      },
      {
        id: 2,
        attempt: 2,
        status: 'COMPLETED',
        one_liner: 'Newest summary.',
        model: 'model/newer',
      },
    ],
  });

  expect(screen.getByText('Newest summary.')).toBeTruthy();
  expect(screen.queryByRole('menu')).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: /model\/newer/i }));
  const olderOption = screen.getByRole('menuitemradio', { name: /#1.*model\/older/i });
  fireEvent.click(olderOption);

  expect(screen.getByText('Older summary.')).toBeTruthy();
  expect(screen.queryByRole('menu')).toBeNull();
});

test('cancel closes the regenerate confirmation without running the action', async () => {
  const onRegenerate = jest.fn();
  renderCard({
    onRegenerate,
    attempts: [{ id: 1, attempt: 1, status: 'COMPLETED', one_liner: 'Existing.' }],
  });

  fireEvent.click(screen.getByRole('button', { name: /regenerate one-liner/i }));
  await waitFor(() => expect(getModelPreference).toHaveBeenCalled());
  fireEvent.click(screen.getByRole('button', { name: /cancel/i }));

  expect(onRegenerate).not.toHaveBeenCalled();
  expect(screen.queryByRole('dialog')).toBeNull();
});
