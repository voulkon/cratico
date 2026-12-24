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

test('runs the regenerate action immediately', () => {
  const onRegenerate = jest.fn();
  renderCard({
    onRegenerate,
    attempts: [{ id: 1, attempt: 1, status: 'COMPLETED', one_liner: 'Existing.' }],
  });

  fireEvent.click(screen.getByRole('button', { name: /regenerate one-liner/i }));

  expect(onRegenerate).toHaveBeenCalledTimes(1);
});
