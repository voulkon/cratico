import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import AlertModal from '../AlertModal';

const renderModal = () =>
  render(
    <TranslationProvider>
      <AlertModal />
    </TranslationProvider>
  );

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
});

test('shows a generic alert message and closes', () => {
  renderModal();

  act(() => {
    window.dispatchEvent(new CustomEvent('appAlert', {
      detail: { message: 'Something went wrong' },
    }));
  });

  expect(screen.getByRole('dialog')).toHaveTextContent('Something went wrong');
  fireEvent.click(screen.getByRole('button', { name: /close/i }));
  expect(screen.queryByRole('dialog')).toBeNull();
});

test('maps email verification errors to an explanation', () => {
  renderModal();

  act(() => {
    window.dispatchEvent(new CustomEvent('appAlert', {
      detail: {
        code: 'email_verification_required',
        message: 'Email verification is required to use the system AI key',
      },
    }));
  });

  expect(screen.getByRole('dialog')).toHaveTextContent('Verify your email');
  expect(screen.getByRole('dialog')).toHaveTextContent(
    'Verify your email address to use AI features with the shared AI key.'
  );
});
