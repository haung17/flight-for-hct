const { test, expect } = require('@playwright/test');
const fs = require('node:fs');

// Also verify the exact real-data build that the workflow will publish.
test('production export loads without script errors and has both airport options', async ({ page }, info) => {
  test.skip(!fs.existsSync('public-dist/index.html'), 'No production build supplied for this local run');
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/live.html');
  await expect(page.getByRole('heading', { name: '下一趟旅行，先看價格' })).toBeVisible();
  await expect(page.getByRole('combobox', { name: '出發機場', exact: true }).locator('option')).toHaveText(['全部出發機場', '桃園 TPE', '台中 RMQ']);
  const mobile = info.project.name.includes('mobile');
  for (const view of ['目的地總覽', '各地三組日期', '歷史最低紀錄']) {
    await page.getByRole('button', { name: view, exact: true }).click();
    const rows = page.locator(mobile ? '#cards .fare-card' : '#rows > tr');
    expect(await rows.count()).toBeGreaterThan(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    if (mobile) {
      expect(await rows.evaluateAll(items => items.every(el => el.scrollWidth <= el.clientWidth))).toBe(true);
    }
  }
  expect(errors).toEqual([]);
});
