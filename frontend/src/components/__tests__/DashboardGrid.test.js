import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { TranslationProvider } from '../../contexts/TranslationContext';
import DashboardGrid, { CollapsibleSection } from '../DashboardGrid';

const renderGrid = (children) => render(
  <TranslationProvider>
    <DashboardGrid header={<div>Header</div>}>
      {children}
    </DashboardGrid>
  </TranslationProvider>
);

beforeEach(() => {
  localStorage.setItem('preferred-language', 'en');
});

afterEach(() => {
  localStorage.removeItem('preferred-language');
});

test('expands and collapses every collapsible section', () => {
  const { container } = renderGrid(
    <>
      <CollapsibleSection title="First" collapsible defaultCollapsed>
        <p>First content</p>
      </CollapsibleSection>
      <CollapsibleSection title="Second" collapsible defaultCollapsed>
        <p>Second content</p>
      </CollapsibleSection>
    </>
  );

  const contents = () => container.querySelectorAll('.collapsible-card__content');
  expect(Array.from(contents()).every((el) => el.hasAttribute('hidden'))).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: 'Expand all' }));
  expect(Array.from(contents()).every((el) => !el.hasAttribute('hidden'))).toBe(true);
  expect(screen.getByRole('button', { name: 'Collapse all' })).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Collapse all' }));
  expect(Array.from(contents()).every((el) => el.hasAttribute('hidden'))).toBe(true);
  expect(screen.getByRole('button', { name: 'Expand all' })).toBeInTheDocument();
});

test('shows Collapse all when a section starts open', () => {
  renderGrid(
    <CollapsibleSection title="First" collapsible>
      <p>First content</p>
    </CollapsibleSection>
  );

  expect(screen.getByRole('button', { name: 'Collapse all' })).toBeInTheDocument();
});
