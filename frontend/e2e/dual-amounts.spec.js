/**
 * A decision card shows the decision total and the viewed counterpart amount
 * as separate values. The fixture seeds a €1,000 decision total and a €10
 * counterpart total, so a regression to a single grain is visible.
 */
const { test, expect } = require('@playwright/test');
const { createHash } = require('crypto');
const { wireLifecycle } = require('./lifecycle');
const { isStealth, registerUser, loginViaApi, seedDjangoSession } = require('./helpers');

const lifecycle = wireLifecycle('dual-amounts');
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

test.describe('dual amount display', () => {
  test.beforeEach(async ({ page, request }) => {
    if (await isStealth(request)) {
      await registerUser(request);
      const token = await loginViaApi(request);
      await seedDjangoSession(page, token);
    }
  });

  test('shows decision total and counterpart amount distinctly', async ({ page }) => {
    const { start, end } = dateRange();
    await page.goto(
      `/relationship/entity/${afm(0)}/org/${ORG_UID}?start_date=${start}&end_date=${end}`
    );

    const card = page.locator('.decision-card').first();
    await expect(card).toBeVisible({ timeout: 30000 });

    const mainInfo = card.locator('.decision-main-info');
    await expect(mainInfo.locator('.amount-label')).toBeVisible();
    await expect(mainInfo.locator('.amount-display')).toContainText(
      /1[.,\u00A0 ]?000/
    );
    await expect(mainInfo.locator('.counterpart-amount-display')).toContainText(
      /10/
    );
    await expect(mainInfo.locator('.counterpart-amount-display')).toContainText(
      `E2E counterpart ${lifecycle.runId} 0`
    );
  });
});
