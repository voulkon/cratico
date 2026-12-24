import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { ThemeProvider, useTheme } from '../ThemeContext';

const Harness = () => {
  const { font, fonts, changeFont, currentFontName } = useTheme();
  return (
    <div>
      <span data-testid="font">{font}</span>
      <span data-testid="font-name">{currentFontName}</span>
      {fonts.map((option) => (
        <button key={option.id} onClick={() => changeFont(option.id)}>
          {option.name}
        </button>
      ))}
    </div>
  );
};

const renderProvider = () =>
  render(
    <ThemeProvider>
      <Harness />
    </ThemeProvider>
  );

const fontLinks = () =>
  Array.from(document.querySelectorAll('link[data-app-font-link]'));

beforeEach(() => {
  localStorage.clear();
  document.documentElement.removeAttribute('data-font');
  fontLinks().forEach((link) => link.remove());
});

describe('ThemeContext font presets', () => {
  it('defaults to the minimal preset and loads its font link', () => {
    renderProvider();
    expect(screen.getByTestId('font')).toHaveTextContent('minimal');
    expect(screen.getByTestId('font-name')).toHaveTextContent('Minimal');
    expect(document.documentElement.getAttribute('data-font')).toBe('minimal');
    expect(document.getElementById('app-font-link-minimal')).not.toBeNull();
  });

  it('changes font, persists it, and loads its Google Fonts stylesheet', () => {
    renderProvider();
    fireEvent.click(screen.getByRole('button', { name: 'Modern' }));

    expect(screen.getByTestId('font')).toHaveTextContent('modern');
    expect(screen.getByTestId('font-name')).toHaveTextContent('Modern');
    expect(localStorage.getItem('font-preset')).toBe('modern');
    expect(document.documentElement.getAttribute('data-font')).toBe('modern');
    const link = document.getElementById('app-font-link-modern');
    expect(link).not.toBeNull();
    expect(link.getAttribute('href')).toContain('family=Inter');
    expect(link.getAttribute('href')).toContain('JetBrains+Mono');
  });

  it('restores a stored preset and falls back on invalid values', () => {
    localStorage.setItem('font-preset', 'classic');
    const { unmount } = renderProvider();
    expect(screen.getByTestId('font')).toHaveTextContent('classic');
    expect(fontLinks()).toHaveLength(0);
    unmount();

    localStorage.setItem('font-preset', 'not-a-font');
    renderProvider();
    expect(screen.getByTestId('font')).toHaveTextContent('minimal');
    expect(localStorage.getItem('font-preset')).toBeNull();
  });
});
