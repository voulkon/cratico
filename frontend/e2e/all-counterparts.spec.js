/**
 * Every non-org counterpart is rendered on a decision card.
 *
 * The counterpart_display fixture seeds ten counterparts on one decision.
 * Entity 1 is linked on two parent paths, so it must merge into one row with
 * an x2 badge; the card starts collapsed at five rows and expands to ten.
 */
const { test, expect } = require('@playwright/test');
const { createHash } = require('crypto');
const { wireLifecycle } = require('./lifecycle');
const { isStealth, registerUser, loginViaApi, seedDjangoSession } = require('./helpers');

const lifecycle = wireLifecycle('all-counterparts');
test.beforeAll(() => lifecycle.setup());
test.afterAll(() => lifecycle.teardown());

function afm(index) {
  const digest = createHash('md5').update(lifecycle.runId).digest('hex');
  const offset = parseInt(digest.slice(0, 8), 16) % 90000000;
  return String(100000000 + offset + index).padStart(9, '0');
}

function dateRange() {
  const end = new Date();
  const start = new Date(end.getTime() - 30 * 24 * 60 * 60 * 1000);
  return {
    start: start.toISOString().slice(0, 10),
    end: end.toISOString().slice(0, 10),
  };
}

const ORG_UID = `e2e-${lifecycle.runId}-org-0`;

test.describe('all counterparts', () => {
  test.beforeEach(async ({ page, request }) => {
    if (await isStealth(request)) {
      await registerUser(request);
      const token = await loginViaApi(request);
      await seedDjangoSession(page, token);
    }
  });

  test('renders ten counterparts and expands past the first five', async ({ page }) => {
    const { start, end } = dateRange();
    await page.goto(
      `/relationship/entity/${afm(0)}/org/${ORG_UID}?start_date=${start}&end_date=${end}`
    );

    const card = page.locator('.decision-card').first();
    await expect(card).toBeVisible({ timeout: 30000 });
    await expect(card.locator('.counterpart-entities-title')).toContainText('(10)');

    const rows = card.locator('.counterpart-entity-item');
    await expect(rows).toHaveCount(5);
    await expect(card.locator('.counterpart-occurrences').first()).toContainText(/×2|x2/);

    await card.locator('.counterpart-entities-toggle').click();
    await expect(rows).toHaveCount(10);
  });
});
