import { createAdaptivePoller } from '../adaptivePolling';

const flush = async () => {
  await Promise.resolve();
  await Promise.resolve();
};

const setHidden = (hidden) => {
  Object.defineProperty(document, 'hidden', {
    configurable: true,
    value: hidden,
  });
};

describe('createAdaptivePoller', () => {
  beforeEach(() => {
    jest.useFakeTimers('modern');
    setHidden(false);
  });

  afterEach(() => {
    jest.useRealTimers();
    setHidden(false);
  });

  test('polls immediately then applies backoff intervals', async () => {
    const poll = jest.fn().mockResolvedValue(true);
    const stop = createAdaptivePoller({
      poll,
      intervals: [2000, 5000, 10000],
      maxDurationMs: 60000,
    });

    expect(poll).toHaveBeenCalledTimes(1);
    expect(poll).toHaveBeenCalledWith(0);
    await flush();

    jest.advanceTimersByTime(1999);
    expect(poll).toHaveBeenCalledTimes(1);

    jest.advanceTimersByTime(1);
    expect(poll).toHaveBeenCalledTimes(2);
    await flush();

    jest.advanceTimersByTime(4999);
    expect(poll).toHaveBeenCalledTimes(2);

    jest.advanceTimersByTime(1);
    expect(poll).toHaveBeenCalledTimes(3);
    stop();
  });

  test('stops when poll returns false', async () => {
    const poll = jest
      .fn()
      .mockResolvedValueOnce(true)
      .mockResolvedValueOnce(false);
    const stop = createAdaptivePoller({
      poll,
      intervals: [1000],
      maxDurationMs: 60000,
    });

    expect(poll).toHaveBeenCalledTimes(1);
    await flush();
    jest.advanceTimersByTime(1000);
    expect(poll).toHaveBeenCalledTimes(2);
    await flush();

    jest.advanceTimersByTime(10000);
    expect(poll).toHaveBeenCalledTimes(2);
    stop();
  });

  test('pauses while hidden and resumes on visibilitychange', async () => {
    setHidden(true);
    const poll = jest.fn().mockResolvedValue(true);
    const stop = createAdaptivePoller({
      poll,
      intervals: [1000],
      maxDurationMs: 60000,
    });

    expect(poll).not.toHaveBeenCalled();

    setHidden(false);
    document.dispatchEvent(new Event('visibilitychange'));
    expect(poll).toHaveBeenCalledTimes(1);
    stop();
  });

  test('pauses scheduling when the tab becomes hidden', async () => {
    const poll = jest.fn().mockResolvedValue(true);
    const stop = createAdaptivePoller({
      poll,
      intervals: [1000],
      maxDurationMs: 60000,
    });

    await flush();
    setHidden(true);
    jest.advanceTimersByTime(1000);
    expect(poll).toHaveBeenCalledTimes(1);

    setHidden(false);
    document.dispatchEvent(new Event('visibilitychange'));
    expect(poll).toHaveBeenCalledTimes(2);
    stop();
  });

  test('stops scheduling after max duration', async () => {
    const poll = jest.fn().mockResolvedValue(true);
    const stop = createAdaptivePoller({
      poll,
      intervals: [1000],
      maxDurationMs: 1500,
    });

    expect(poll).toHaveBeenCalledTimes(1);
    await flush();
    jest.advanceTimersByTime(1000);
    expect(poll).toHaveBeenCalledTimes(2);
    await flush();
    jest.advanceTimersByTime(1000);
    expect(poll).toHaveBeenCalledTimes(2);
    stop();
  });
});
