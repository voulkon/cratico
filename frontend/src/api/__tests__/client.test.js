import apiClient from '../client';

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
