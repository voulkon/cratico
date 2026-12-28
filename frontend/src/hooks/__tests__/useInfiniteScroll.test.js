import React, { useRef } from 'react';
import { render, waitFor } from '@testing-library/react';
import useInfiniteScroll from '../useInfiniteScroll';

let observerInstances = [];

class MockIntersectionObserver {
  constructor(callback, options) {
    this.callback = callback;
    this.options = options;
    this.observe = jest.fn();
    this.unobserve = jest.fn();
    this.disconnect = jest.fn();
    observerInstances.push(this);
  }
}

beforeEach(() => {
  observerInstances = [];
  global.IntersectionObserver = MockIntersectionObserver;
});

const Harness = ({ onLoadMore, show = true, rootRef }) => {
  const { sentinelRef } = useInfiniteScroll({
    hasMore: true,
    loading: false,
    loadingMore: false,
    onLoadMore,
    enabled: true,
    rootRef,
  });
  return (
    <div ref={rootRef}>
      {show && <div data-testid="sentinel" ref={sentinelRef} />}
    </div>
  );
};

test('observes the sentinel against the scroll root with a zero threshold', async () => {
  const onLoadMore = jest.fn();
  let rootRef;
  const Wrapper = () => {
    rootRef = useRef(null);
    return <Harness onLoadMore={onLoadMore} rootRef={rootRef} />;
  };

  const { unmount } = render(<Wrapper />);

  await waitFor(() => expect(observerInstances.length).toBe(1));
  const observer = observerInstances[0];

  expect(observer.options.root).toBe(rootRef.current);
  expect(observer.options.threshold).toBe(0);
  expect(observer.observe).toHaveBeenCalledTimes(1);

  observer.callback([{ isIntersecting: true }]);
  expect(onLoadMore).toHaveBeenCalledTimes(1);

  unmount();
  expect(observer.disconnect).toHaveBeenCalledTimes(1);
  expect(observer.unobserve).not.toHaveBeenCalled();
});

test('attaches when the sentinel mounts after the first render', async () => {
  const onLoadMore = jest.fn();
  const rootRef = { current: null };

  const { rerender } = render(<Harness onLoadMore={onLoadMore} show={false} rootRef={rootRef} />);
  expect(observerInstances.length).toBe(0);

  rerender(<Harness onLoadMore={onLoadMore} show rootRef={rootRef} />);

  await waitFor(() => expect(observerInstances.length).toBe(1));
  expect(observerInstances[0].observe).toHaveBeenCalledTimes(1);
});
