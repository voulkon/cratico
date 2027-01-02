import React from 'react';
import { render, screen } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import AboutPage from '../AboutPage';

const renderPage = (language) => {
  localStorage.setItem('preferred-language', language);
  return render(
    <TranslationProvider>
      <AboutPage />
    </TranslationProvider>
  );
};

afterEach(() => {
  localStorage.clear();
});

describe('AboutPage', () => {
  it('renders the English headings and GitHub links', () => {
    renderPage('en');

    expect(screen.getByRole('heading', { name: 'About' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Mission' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Why open source' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Methodology' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Creator and disclaimer' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Links' })).toBeInTheDocument();

    expect(
      screen.getByRole('link', { name: 'https://github.com/voulkon/cratico/issues' })
    ).toHaveAttribute('href', 'https://github.com/voulkon/cratico/issues');
    expect(
      screen.getByRole('link', { name: 'https://github.com/voulkon/cratico/discussions' })
    ).toHaveAttribute('href', 'https://github.com/voulkon/cratico/discussions');
    const repositoryLinks = screen.getAllByRole('link', {
      name: 'https://github.com/voulkon/cratico',
    });
    expect(repositoryLinks).toHaveLength(2);
    repositoryLinks.forEach((link) => {
      expect(link).toHaveAttribute('href', 'https://github.com/voulkon/cratico');
    });
  });

  it('renders the Greek headings and GitHub links', () => {
    renderPage('el');

    expect(screen.getByRole('heading', { name: 'Σχετικά' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Αποστολή' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Γιατί ανοιχτός κώδικας' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Μεθοδολογία' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Δημιουργός και δήλωση' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Σύνδεσμοι' })).toBeInTheDocument();

    expect(
      screen.getByRole('link', { name: 'https://github.com/voulkon/cratico/issues' })
    ).toHaveAttribute('href', 'https://github.com/voulkon/cratico/issues');
    expect(
      screen.getByRole('link', { name: 'https://github.com/voulkon/cratico/discussions' })
    ).toHaveAttribute('href', 'https://github.com/voulkon/cratico/discussions');
  });
});
