import { waitFor } from '@testing-library/react';
import apiClient, { setTokenGetter } from '../client';

const captureConfig = async () => {
  let captured;
  await apiClient.get('/capture/', {
    adapter: (config) => {
      captured = config;
      return Promise.resolve({
        data: {},
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
        request: {},
      });
    },
  });
  return captured;
};

describe('apiClient auth mode header', () => {
  it('marks SPA requests as token-authenticated so stale session cookies are ignored', async () => {
    const config = await captureConfig();
    expect(config.headers['X-Auth-Mode']).toBe('token');
  });
});

describe('apiClient defer-on-miss handling', () => {
  it('reports a warming state and stops waiting when the request is aborted', async () => {
    const controller = new AbortController();
    const onDeferStateChange = jest.fn();

    const request = apiClient.get('/warming/', {
      signal: controller.signal,
      onDeferStateChange,
      adapter: (config) => Promise.resolve({
        data: { status: 'warming', retry_after: 30 },
        status: 202,
        statusText: 'Accepted',
        headers: { 'retry-after': '30' },
        config,
        request: {},
      }),
    });

    await waitFor(() => expect(onDeferStateChange).toHaveBeenCalledWith(true));

    controller.abort();

    await expect(request).rejects.toMatchObject({ code: 'ERR_CANCELED' });
    expect(onDeferStateChange).toHaveBeenLastCalledWith(false);
  });
});

describe('apiClient 401 handling', () => {
  afterEach(() => {
    setTokenGetter(null, false);
    localStorage.clear();
  });

  const rejectUnauthorized = () => Promise.reject(
    Object.assign(new Error('Unauthorized'), {
      response: { status: 401, data: {}, headers: {} },
    })
  );

  it('clears the Django token and emits djangoAuthExpired', async () => {
    localStorage.setItem('django_auth_token', 'tok');
    setTokenGetter(async () => 'tok', false);
    const onExpired = jest.fn();
    window.addEventListener('djangoAuthExpired', onExpired);

    await expect(
      apiClient.get('/protected/', { adapter: rejectUnauthorized })
    ).rejects.toThrow('Unauthorized');

    expect(localStorage.getItem('django_auth_token')).toBeNull();
    expect(onExpired).toHaveBeenCalledTimes(1);
    window.removeEventListener('djangoAuthExpired', onExpired);
  });

  it('keeps the Django token when Clerk auth is active', async () => {
    localStorage.setItem('django_auth_token', 'tok');
    setTokenGetter(async () => 'clerk-jwt', true);
    const onExpired = jest.fn();
    window.addEventListener('djangoAuthExpired', onExpired);

    await expect(
      apiClient.get('/protected/', { adapter: rejectUnauthorized })
    ).rejects.toThrow('Unauthorized');

    expect(localStorage.getItem('django_auth_token')).toBe('tok');
    expect(onExpired).not.toHaveBeenCalled();
    window.removeEventListener('djangoAuthExpired', onExpired);
  });
});
