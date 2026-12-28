import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import CollapsibleCard from '../CollapsibleCard';

const renderCard = (props = {}) => {
  const utils = render(
    <CollapsibleCard title="Dashboard Section" tag="div" {...props}>
      <div>Card body</div>
    </CollapsibleCard>
  );
  return {
    ...utils,
    getContent: () => utils.container.querySelector('.collapsible-card__content'),
    getSummary: () => utils.container.querySelector('.collapsible-card__summary'),
  };
};

test('toggles when clicking the title text child', () => {
  const { getContent } = renderCard();

  expect(getContent()).not.toHaveAttribute('hidden');

  fireEvent.click(screen.getByText('Dashboard Section'));
  expect(getContent()).toHaveAttribute('hidden');

  fireEvent.click(screen.getByText('Dashboard Section'));
  expect(getContent()).not.toHaveAttribute('hidden');
});

test('toggles when clicking the summary padding area', () => {
  const { getContent, getSummary } = renderCard();

  fireEvent.click(getSummary());
  expect(getContent()).toHaveAttribute('hidden');

  fireEvent.click(getSummary());
  expect(getContent()).not.toHaveAttribute('hidden');
});

test('does not toggle when clicking an interactive badge child', () => {
  const onBadgeClick = jest.fn();
  const { getContent } = renderCard({
    badge: (
      <button type="button" onClick={onBadgeClick}>
        <span>See All</span>
      </button>
    ),
  });

  fireEvent.click(screen.getByText('See All'));

  expect(onBadgeClick).toHaveBeenCalledTimes(1);
  expect(getContent()).not.toHaveAttribute('hidden');
});

test('toggles with Enter and Space on the summary', () => {
  const { getContent, getSummary } = renderCard();
  const summary = getSummary();

  fireEvent.keyDown(summary, { key: 'Enter' });
  expect(getContent()).toHaveAttribute('hidden');

  fireEvent.keyDown(summary, { key: ' ' });
  expect(getContent()).not.toHaveAttribute('hidden');
});

test('reports the next state when controlled', () => {
  const onToggle = jest.fn();
  const { getContent } = renderCard({ open: true, onToggle });

  fireEvent.click(screen.getByText('Dashboard Section'));

  expect(onToggle).toHaveBeenCalledWith(false);
  expect(getContent()).not.toHaveAttribute('hidden');
});
