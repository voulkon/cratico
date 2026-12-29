import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import OneLinerRequestDialog from '../OneLinerRequestDialog';

jest.mock('../../api/aiApi', () => ({
  __esModule: true,
  getOneLinerEstimate: jest.fn(),
  getOneLinerEstimates: jest.fn(),
  getAIModels: jest.fn(),
  getModelPreference: jest.fn(),
}));
const {
  getOneLinerEstimate,
  getOneLinerEstimates,
  getAIModels,
  getModelPreference,
} = require('../../api/aiApi');

const MODELS = {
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
};

const BULK_ESTIMATE = {
  decision_count: 3,
  pricing_available: true,
  estimated_cost_usd: '0.000960',
  input_cost_usd: '0.000720',
  system_cost_usd: '0.000051',
  output_cost_usd: '0.000189',
  input_tokens: 3600,
  system_tokens: 255,
  output_tokens: 192,
  model: 'test/model',
  subject_basis_count: 1,
  items: [],
};

const renderDialog = (props = {}) =>
  render(
    <TranslationProvider>
      <OneLinerRequestDialog
        open
        decisionRefs={[1, 2, 3]}
        existingCount={1}
        onClose={jest.fn()}
        onConfirm={jest.fn()}
        {...props}
      />
    </TranslationProvider>
  );

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
  getOneLinerEstimate.mockReset();
  getOneLinerEstimates.mockReset();
  getOneLinerEstimates.mockResolvedValue(BULK_ESTIMATE);
  getAIModels.mockReset();
  getAIModels.mockResolvedValue(MODELS);
  getModelPreference.mockReset();
  getModelPreference.mockResolvedValue({ preferred_model: 'test/model' });
});

test('estimates the total cost for all decisions and passes the model on confirm', async () => {
  const onConfirm = jest.fn();
  renderDialog({ onConfirm });

  expect(screen.getByText(/generate one-liner summaries for 3 decisions/i)).toBeTruthy();
  expect(screen.getByText(/1 of 3 decisions already have a one-liner/i)).toBeTruthy();
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());
  expect(getOneLinerEstimate).not.toHaveBeenCalled();
  expect(getOneLinerEstimates).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));

  expect(await screen.findByText(/0\.001/)).toBeTruthy();
  expect(getOneLinerEstimates).toHaveBeenCalledWith([1, 2, 3], 'test/model');
  expect(screen.getByText(/3,600/)).toBeTruthy();
  expect(screen.getByText(/1 decisions are not extracted/i)).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: /summarize 3 decisions/i }));

  expect(onConfirm).toHaveBeenCalledWith({
    model: 'test/model',
    force: false,
  });
});

test('regenerate toggle sets force and changes the confirm label', async () => {
  const onConfirm = jest.fn();
  renderDialog({ onConfirm });
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());

  fireEvent.click(screen.getByRole('checkbox'));

  const confirm = screen.getByRole('button', { name: /regenerate anyway/i });
  fireEvent.click(confirm);

  expect(onConfirm).toHaveBeenCalledWith({
    model: 'test/model',
    force: true,
  });
});

test('changing the model clears the estimate and uses the new model', async () => {
  const onConfirm = jest.fn();
  const { container } = renderDialog({ onConfirm });
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());

  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  await screen.findByText(/0\.001/);

  fireEvent.click(container.querySelector('.ai-model-dropdown-trigger'));
  fireEvent.click(screen.getByText('Qwen Flash'));

  expect(screen.queryByText(/0\.001/)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  await waitFor(() =>
    expect(getOneLinerEstimates).toHaveBeenCalledWith([1, 2, 3], 'qwen/qwen3.7-flash')
  );

  fireEvent.click(screen.getByRole('button', { name: /summarize 3 decisions/i }));
  expect(onConfirm).toHaveBeenCalledWith({
    model: 'qwen/qwen3.7-flash',
    force: false,
  });
});

test('uses the single endpoint when one decision ref is supplied', async () => {
  getOneLinerEstimate.mockResolvedValue({
    ...BULK_ESTIMATE,
    decision_count: 1,
    estimated_cost_usd: '0.000320',
    input_basis: 'extraction',
  });
  renderDialog({ decisionRefs: [123], existingCount: 1 });
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());

  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  await waitFor(() => expect(getOneLinerEstimate).toHaveBeenCalledWith(123, 'test/model'));
  expect(getOneLinerEstimates).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: /regenerate anyway/i })).toBeTruthy();
});

test('estimates only the decisions that will be processed unless regenerate is on', async () => {
  getOneLinerEstimates.mockResolvedValue({
    ...BULK_ESTIMATE,
    decision_count: 2,
  });
  renderDialog({ decisionRefs: [1, 2, 3], existingIds: [2] });
  await waitFor(() => expect(screen.getByText(/Test Model/)).toBeTruthy());

  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  await waitFor(() =>
    expect(getOneLinerEstimates).toHaveBeenCalledWith([1, 3], 'test/model')
  );

  fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: /estimate cost/i }));
  await waitFor(() =>
    expect(getOneLinerEstimates).toHaveBeenLastCalledWith([1, 2, 3], 'test/model')
  );
});
