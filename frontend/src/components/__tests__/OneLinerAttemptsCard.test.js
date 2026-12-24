import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import OneLinerAttemptsCard from '../OneLinerAttemptsCard';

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
  window.confirm = jest.fn(() => false);
});

test('asks for confirmation before creating a one-liner', () => {
  const onRegenerate = jest.fn();
  renderCard({ onRegenerate });

  fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

  expect(window.confirm).toHaveBeenCalledWith(
    'Generate an AI summary for this decision? This uses AI credits.'
  );
  expect(onRegenerate).not.toHaveBeenCalled();
});

test('runs the action when confirmation is accepted', () => {
  const onRegenerate = jest.fn();
  window.confirm = jest.fn(() => true);
  renderCard({ onRegenerate });

  fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

  expect(onRegenerate).toHaveBeenCalledTimes(1);
});

test('skips confirmation when the preference is enabled', () => {
  const onRegenerate = jest.fn();
  renderCard({ onRegenerate, skipConfirmation: true });

  fireEvent.click(screen.getByRole('button', { name: /create summary/i }));

  expect(window.confirm).not.toHaveBeenCalled();
  expect(onRegenerate).toHaveBeenCalledTimes(1);
});

test('asks for confirmation before regenerating', () => {
  const onRegenerate = jest.fn();
  renderCard({
    onRegenerate,
    attempts: [{ id: 1, attempt: 1, status: 'COMPLETED', one_liner: 'Existing.' }],
  });

  fireEvent.click(screen.getByRole('button', { name: /regenerate one-liner/i }));

  expect(window.confirm).toHaveBeenCalledWith(
    'Regenerate this AI summary? This uses AI credits.'
  );
  expect(onRegenerate).not.toHaveBeenCalled();
});
