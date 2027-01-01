import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import Footer from '../Footer';

jest.mock('../../api/client', () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));
const apiClient = require('../../api/client').default;

const EXPECTED_HREFS = [
  '/about',
  '/legal/tos',
  '/legal/privacy',
  '/legal/cookies',
  'https://github.com/voulkon/cratico',
];

const renderFooter = () =>
  render(
    <TranslationProvider>
      <Footer />
    </TranslationProvider>
  );

const getHrefs = (container) =>
  Array.from(container.querySelectorAll('a')).map((link) =>
    link.getAttribute('href')
  );

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
  apiClient.get.mockReset();
});

test('renders the five fixed links when the legal API fails', async () => {
  apiClient.get.mockRejectedValue(new Error('network error'));
  const { container } = renderFooter();

  await waitFor(() => expect(apiClient.get).toHaveBeenCalled());

  expect(getHrefs(container)).toEqual(EXPECTED_HREFS);
  expect(screen.getByText('Terms of Service')).toHaveAttribute(
    'href',
    '/legal/tos'
  );
  expect(screen.getByText('Privacy Policy')).toHaveAttribute(
    'href',
    '/legal/privacy'
  );
  expect(screen.getByText('Cookie Policy')).toHaveAttribute(
    'href',
    '/legal/cookies'
  );
});

test('appends legal documents not in the fixed list', async () => {
  apiClient.get.mockResolvedValue({
    data: [
      { type: 'tos', title: 'Terms of Service' },
      { type: 'imprint', title: 'Imprint' },
    ],
  });
  const { container } = renderFooter();

  await waitFor(() =>
    expect(screen.getByText('Imprint')).toHaveAttribute(
      'href',
      '/legal/imprint'
    )
  );

  expect(getHrefs(container)).toEqual([
    '/about',
    '/legal/tos',
    '/legal/privacy',
    '/legal/cookies',
    '/legal/imprint',
    'https://github.com/voulkon/cratico',
  ]);
});
