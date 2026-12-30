import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import { ThemeProvider } from '../../contexts/ThemeContext';
import { ViewportProvider } from '../../contexts/ViewportContext';
import DecisionCounterpartsPreviewPage from '../DecisionCounterpartsPreviewPage';
import HomePagePreviewPage from '../HomePagePreviewPage';
import CounterpartsPreviewPage from '../CounterpartsPreviewPage';
import EntityDetailPreviewPage from '../EntityDetailPreviewPage';
import AFMEntityDetailPreviewPage from '../AFMEntityDetailPreviewPage';
import RelationshipDetailPreviewPage from '../RelationshipDetailPreviewPage';
import DecisionDetailPreviewPage from '../DecisionDetailPreviewPage';
import TimeRangePreviewPage from '../TimeRangePreviewPage';

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isSignedIn: true, isLoaded: true }),
  AuthProvider: ({ children }) => children,
}));

jest.mock('../../contexts/AuthConfigContext', () => ({
  useAuthConfig: () => ({ stealthMode: false, loading: false }),
  AuthConfigProvider: ({ children }) => children,
}));

jest.mock('react-markdown', () => ({ children }) => <div>{children}</div>);
jest.mock('remark-gfm', () => () => {});
jest.mock('../../components/LogoGlyph', () => () => (
  <span role="img" aria-label="Crati logo" />
));

class MockIntersectionObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
global.IntersectionObserver = MockIntersectionObserver;

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
});

const Providers = ({ children }) => (
  <MemoryRouter initialEntries={['/dev']}>
    <ThemeProvider>
      <TranslationProvider>
        <ViewportProvider>{children}</ViewportProvider>
      </TranslationProvider>
    </ThemeProvider>
  </MemoryRouter>
);

const renderPreview = (ui) => render(<Providers>{ui}</Providers>);

describe('dev preview pages', () => {
  test('DecisionCounterpartsPreviewPage renders fixtures and click feedback', async () => {
    renderPreview(<DecisionCounterpartsPreviewPage />);

    expect(
      await screen.findByText('Όμιλος Πράσινης Ανάπτυξης')
    ).toBeInTheDocument();
    expect(screen.queryByText('Πολιτιστικός Σύλλογος')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /all 8 counterparts/i }));
    expect(screen.getByText('Πολιτιστικός Σύλλογος')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Όμιλος Πράσινης Ανάπτυξης/ }));
    expect(screen.getByRole('status')).toHaveTextContent('111000111');

    fireEvent.click(screen.getByRole('button', { name: 'Main recipient only' }));
    expect(screen.queryByText('Όμιλος Πράσινης Ανάπτυξης')).not.toBeInTheDocument();
    expect(screen.getByText('Τεχνική Εταιρεία Α.Ε.')).toBeInTheDocument();
  });

  test('HomePagePreviewPage renders dashboard sections from mock data', async () => {
    renderPreview(<HomePagePreviewPage />);

    expect(
      (await screen.findAllByText('Δήμος Παραδείγματος')).length
    ).toBeGreaterThan(0);

    fireEvent.click(
      screen.getByRole('button', { name: /Notable Recent Decisions/i })
    );
    expect(
      (await screen.findAllByText('Προμήθεια εξοπλισμού για το δίκτυο τηλεθέρμανσης')).length
    ).toBeGreaterThan(0);
    expect(screen.getAllByText('Δήμος Παραδείγματος').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Περιφέρεια Αττικής').length).toBeGreaterThan(0);
  });

  test('CounterpartsPreviewPage renders pairs and switches component', async () => {
    renderPreview(<CounterpartsPreviewPage />);

    expect(
      (await screen.findAllByText('Δήμος Παραδείγματος')).length
    ).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: 'Top organizations (entity)' }));
    expect(await screen.findByText('Top Organizations')).toBeInTheDocument();
    expect(
      (await screen.findAllByText('Περιφέρεια Αττικής')).length
    ).toBeGreaterThan(0);
  });

  test('EntityDetailPreviewPage renders organization and signer scenarios', async () => {
    const { container } = renderPreview(<EntityDetailPreviewPage />);

    await waitFor(() =>
      expect(container.querySelector('.entity-detail-page')).toBeInTheDocument()
    );
    expect(
      (await screen.findAllByText('Δήμος Παραδείγματος')).length
    ).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: 'Signer' }));
    await waitFor(() =>
      expect(container.querySelector('.signer-organizations-section')).toBeInTheDocument()
    );
    expect(screen.getByText(/Διευθύντρια Οικονομικών Υπηρεσιών/)).toBeInTheDocument();
  });

  test('AFMEntityDetailPreviewPage renders company profile and no-record state', async () => {
    const { container } = renderPreview(<AFMEntityDetailPreviewPage />);

    await waitFor(() =>
      expect(container.querySelector('.afm-entity-detail-page')).toBeInTheDocument()
    );
    expect(screen.getByText('AFM: 094123456')).toBeInTheDocument();
    expect(screen.getByText('ΓΕΜΗ Αθηνών')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'No GEMI record' }));
    await waitFor(() =>
      expect(container.querySelector('.gemi-fetch-button')).toBeInTheDocument()
    );

    fireEvent.click(container.querySelector('.gemi-fetch-button'));
    expect(
      await screen.findByText('Request received! Data will appear here once fetched.')
    ).toBeInTheDocument();
  });

  test('RelationshipDetailPreviewPage renders desktop and mobile headers', async () => {
    const { container } = renderPreview(<RelationshipDetailPreviewPage />);

    await waitFor(() =>
      expect(container.querySelector('.relationship-detail-page')).toBeInTheDocument()
    );
    expect(screen.getAllByText('Δήμος Παραδείγματος').length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: 'Mobile' }));
    await waitFor(() =>
      expect(container.querySelector('.relationship-entities-inline')).toBeInTheDocument()
    );
  });

  test('DecisionDetailPreviewPage renders page and standalone components', async () => {
    renderPreview(<DecisionDetailPreviewPage />);

    expect(
      await screen.findByText('Προμήθεια εξοπλισμού για το δίκτυο τηλεθέρμανσης')
    ).toBeInTheDocument();
    expect((await screen.findAllByText('Δήμος Παραδείγματος')).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: 'AnnotatedText' }));
    expect(await screen.findByText('Ποσά')).toBeInTheDocument();
    expect(screen.getByText('ΑΦΜ')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'AIAnalysesCard' }));
    expect(await screen.findAllByText('preview/fast')).not.toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: 'OneLinerAttemptsCard' }));
    expect(
      await screen.findByText('Προμήθεια εξοπλισμού αξίας €125.000 από τον Δήμο Παραδείγματος.')
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'CollapsibleCard' }));
    expect(await screen.findByText('Sample section')).toBeInTheDocument();
  });

  test('TimeRangePreviewPage renders time range scenarios', async () => {
    renderPreview(<TimeRangePreviewPage />);

    expect(
      await screen.findByText(/available: 2026-01-01 to 2026-11-30 \(333 days\)/)
    ).toBeInTheDocument();
    expect(screen.queryByText('Time Range')).not.toBeInTheDocument();
    expect(
      document.querySelector('section.time-range-container')
    ).toHaveAttribute('aria-label', 'Time Range');
    expect(
      document.querySelector('section.time-range-container .card__body')
    ).toBeInTheDocument();
    expect(
      document.querySelector('.collapsible-card__summary')
    ).not.toBeInTheDocument();
    expect(
      document.querySelector('.slider-summary')
    ).toHaveTextContent('1 Aug \u2013 30 Nov 2026');

    fireEvent.click(screen.getByRole('button', { name: 'Short range (6 days)' }));
    expect(
      document.querySelector('.slider-summary')
    ).toHaveTextContent('24 \u2013 30 Dec 2026');
    expect(screen.queryByRole('button', { name: 'Focus selection' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Multi-year (10 years)' }));
    expect(
      document.querySelector('.slider-summary')
    ).toHaveTextContent('1 Jan 2024 \u2013 30 Nov 2026');
    expect(screen.getByRole('button', { name: 'Focus selection' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show all' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'No date range metadata' }));
    expect(screen.queryByText(/available:/)).not.toBeInTheDocument();
  });
});
