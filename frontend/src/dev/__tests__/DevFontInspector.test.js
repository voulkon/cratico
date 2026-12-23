import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DevFontInspector, {
  hashStack,
  primaryFamily,
  toCssFamilyValue,
} from '../DevFontInspector';

const renderInspector = () =>
  render(
    <MemoryRouter initialEntries={['/dev']}>
      <div className="dev-preview__stage">
        <p style={{ fontFamily: '"DM Serif Display", Georgia, serif' }}>
          Preview heading
        </p>
        <span style={{ fontFamily: 'monospace' }}>Preview code</span>
      </div>
      <DevFontInspector />
    </MemoryRouter>
  );

describe('DevFontInspector helpers', () => {
  test('primaryFamily returns the first family without quotes', () => {
    expect(primaryFamily('"DM Serif Display", Georgia, serif')).toBe(
      'DM Serif Display'
    );
    expect(primaryFamily('monospace')).toBe('monospace');
  });

  test('toCssFamilyValue quotes named fonts and keeps generics', () => {
    expect(toCssFamilyValue('Source Serif 4')).toBe('"Source Serif 4"');
    expect(toCssFamilyValue('monospace')).toBe('monospace');
    expect(toCssFamilyValue('  ')).toBe('');
  });

  test('hashStack is stable and selector-safe', () => {
    const id = hashStack('"DM Sans", sans-serif');
    expect(id).toMatch(/^[a-z0-9]+$/);
    expect(hashStack('"DM Sans", sans-serif')).toBe(id);
  });
});

describe('DevFontInspector', () => {
  test('detects rendered fonts and applies an override to the preview stage', async () => {
    const { unmount } = renderInspector();

    await waitFor(() =>
      expect(screen.getByRole('button', { name: /fonts \(2\)/i })).toBeInTheDocument()
    );

    fireEvent.click(screen.getByRole('button', { name: /fonts \(2\)/i }));

    expect(
      await screen.findByRole('combobox', { name: /DM Serif Display/i })
    ).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /monospace/i })).toBeInTheDocument();
    expect(screen.getAllByText('1 element')).toHaveLength(2);

    const select = screen.getByRole('combobox', { name: /DM Serif Display/i });
    fireEvent.change(select, { target: { value: 'lora' } });

    const overrideStyle = document.head.querySelector(
      'style[data-dev-font-overrides]'
    );
    await waitFor(() =>
      expect(overrideStyle.textContent).toContain("font-family: 'Lora'")
    );
    expect(document.getElementById('dev-font-link-lora')).toBeInTheDocument();
    expect(screen.getByText('Now using Lora')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
    await waitFor(() => expect(overrideStyle.textContent).toBe(''));

    fireEvent.click(screen.getByRole('button', { name: 'Close fonts' }));
    expect(screen.queryByText('Fonts in this preview')).not.toBeInTheDocument();

    unmount();
    expect(
      document.head.querySelector('style[data-dev-font-overrides]')
    ).not.toBeInTheDocument();
  });

  test('supports a custom font family', async () => {
    renderInspector();

    fireEvent.click(
      await screen.findByRole('button', { name: /fonts \(2\)/i })
    );
    const select = await screen.findByRole('combobox', { name: /monospace/i });
    fireEvent.change(select, { target: { value: 'custom' } });

    const input = screen.getByLabelText('Custom font family for monospace');
    fireEvent.change(input, { target: { value: 'Courier Prime' } });

    const overrideStyle = document.head.querySelector(
      'style[data-dev-font-overrides]'
    );
    await waitFor(() =>
      expect(overrideStyle.textContent).toContain('font-family: "Courier Prime"')
    );
    expect(screen.getByText('Now using Courier Prime')).toBeInTheDocument();
  });
});
