import React from 'react';
import { render, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import RelationshipPairs from '../TopRelationshipPairs';

jest.mock('../../api/client', () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));
const apiClient = require('../../api/client').default;

const RANGE = { start_date: '2026-01-01', end_date: '2026-01-31' };

const PAYLOAD = {
  results: [
    {
      organization: { uid: '100', label: 'Org' },
      entity: { afm: '123', name: 'Entity', entity_type: 'company' },
      total_amount: '1000',
      decision_count: 2,
    },
  ],
};

beforeEach(() => {
  apiClient.get.mockReset();
  apiClient.get.mockResolvedValue({ data: PAYLOAD });
});

const renderPairs = (dateRange) => render(
  <MemoryRouter>
    <TranslationProvider>
      <RelationshipPairs dateRange={dateRange} limit={10} />
    </TranslationProvider>
  </MemoryRouter>
);

test('does not refetch when a parent re-renders with an equal inline dateRange object', async () => {
  const { rerender } = renderPairs({ ...RANGE });

  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));

  rerender(
    <MemoryRouter>
      <TranslationProvider>
        <RelationshipPairs dateRange={{ ...RANGE }} limit={10} />
      </TranslationProvider>
    </MemoryRouter>
  );

  await act(async () => {
    await Promise.resolve();
  });

  expect(apiClient.get).toHaveBeenCalledTimes(1);
});

test('renders inside the shared collapsible card shell', async () => {
  const { container } = renderPairs({ ...RANGE });

  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));

  expect(container.querySelector('.collapsible-card')).toBeInTheDocument();
  expect(container.querySelector('.top-counterparts-section')).toBeInTheDocument();
  expect(container.querySelector('.data-section')).not.toBeInTheDocument();
});

test('does not fetch while collapsed until opened', async () => {
  const { container } = render(
    <MemoryRouter>
      <TranslationProvider>
        <RelationshipPairs dateRange={{ ...RANGE }} limit={10} collapsible defaultCollapsed />
      </TranslationProvider>
    </MemoryRouter>
  );

  expect(apiClient.get).not.toHaveBeenCalled();

  fireEvent.click(container.querySelector('.collapsible-card__summary'));

  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));
});

test('toggling the direct-assignments switch refetches', async () => {
  const { container } = renderPairs({ ...RANGE });

  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));
  expect(apiClient.get.mock.calls[0][0]).toContain('/direct-assignments/top-pairs/');

  const checkbox = container.querySelector('.toggle-switch input');
  fireEvent.click(checkbox);

  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  expect(apiClient.get.mock.calls[1][0]).toContain('/explore/temporal/top-relationships/');
});
