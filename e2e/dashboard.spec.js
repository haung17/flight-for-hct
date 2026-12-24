const { test, expect } = require('@playwright/test');

const isMobile = testInfo => testInfo.project.name.includes('mobile');
function results(page, testInfo) {
  return isMobile(testInfo) ? page.locator('#cards .fare-card') : page.locator('#rows > tr');
}
async function noOverflow(page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}

test.beforeEach(async ({ page }) => {
  // Keep stale-data assertions deterministic, independent of the test run date.
  await page.clock.install({ time: new Date('2026-10-28T20:00:00+08:00') });
  await page.goto('/?view=overview');
});

test.describe('HAPPY PATH', () => {
  test('all airport options work, including the formerly missing TPE option', async ({ page }, info) => {
    const origin = page.getByRole('combobox', { name: '出發機場', exact: true });
    await expect(origin.locator('option')).toHaveText(['全部出發機場', '桃園 TPE', '台中 RMQ']);
    await expect(results(page, info)).toHaveCount(4);
    await origin.selectOption('TPE');
    await expect(results(page, info)).toHaveCount(3);
    for (const row of await results(page, info).all()) { await expect(row).toContainText('TPE →'); await expect(row).not.toContainText('RMQ →'); }
    await origin.selectOption('RMQ');
    await expect(results(page, info)).toHaveCount(1);
    await expect(results(page, info).first()).toContainText('NT$7,500');
    await expect(results(page, info).first()).toContainText('RMQ → TYO');
  });

  test('search and airport selection persist across dates and history', async ({ page }, info) => {
    await page.getByRole('searchbox').fill(' 東京 ');
    await page.getByRole('combobox', { name: '出發機場', exact: true }).selectOption('TPE');
    await expect(results(page, info)).toHaveCount(1);
    await page.getByRole('button', { name: '各地三組日期', exact: true }).click();
    await expect(results(page, info)).toHaveCount(2);
    await expect(results(page, info).first()).toContainText('2026-12-01 10:30');
    await page.getByRole('button', { name: '歷史最低紀錄', exact: true }).click();
    await expect(results(page, info)).toHaveCount(1);
    await results(page, info).getByText('展開 2 個觀測日', { exact: true }).click();
    await expect(results(page, info)).toContainText('2026-10-27');
    await expect(results(page, info)).toContainText('NT$6,000');
    await expect(results(page, info)).toContainText('NT$5,000');
  });

  test('every comparison option and price sorting returns the correct routes', async ({ page }, info) => {
    const status = page.getByRole('combobox', { name: '歷史比較', exact: true });
    await expect(status.locator('option')).toHaveCount(5);
    for (const [value, route] of [['new-low','TPE → TYO'],['higher','RMQ → TYO'],['equal','TPE → HKG'],['first','TPE → SEL']]) {
      await status.selectOption(value);
      await expect(results(page, info)).toHaveCount(1);
      await expect(results(page, info)).toContainText(route);
    }
    await status.selectOption('');
    const sort = page.getByRole('combobox', { name: '排序', exact: true });
    await expect(sort.locator('option')).toHaveCount(7);
    await expect(sort.locator('option[value=gap]')).toHaveJSProperty('disabled', true);
    await sort.selectOption('price-desc');
    await expect(results(page, info).first()).toContainText('首爾');
    await sort.selectOption('price');
    await expect(results(page, info).first()).toContainText('香港');
  });

  test('responsive results remain readable with usable booking links', async ({ page }, info) => {
    await expect(page.locator('#cards')).toBeVisible({ visible: isMobile(info) });
    await expect(page.getByRole('table', { name: '機票觀測資料', exact: true })).toBeVisible({ visible: !isMobile(info) });
    for (const view of ['目的地總覽', '各地三組日期', '歷史最低紀錄']) {
      await page.getByRole('button', { name: view, exact: true }).click();
      await noOverflow(page);
      if (isMobile(info)) {
        // Measured in one call: asking the browser card by card takes seconds under load.
        const cards = await results(page, info).evaluateAll((all, width) => all.map(el => {
          const box = el.getBoundingClientRect();
          return box.x >= 0 && box.x + box.width <= width && el.scrollWidth <= el.clientWidth;
        }), page.viewportSize().width);
        expect(cards.length).toBeGreaterThan(0);
        expect(cards).not.toContain(false);
      }
    }
    await page.getByRole('button', { name: '目的地總覽', exact: true }).click();
    const link = results(page, info).first().getByRole('link', { name: 'Google', exact: true });
    await expect(link).toHaveAttribute('href', 'https://www.google.com/travel/flights?q=TPE+HKG');
    await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    if (isMobile(info)) expect((await link.boundingBox()).height).toBeGreaterThanOrEqual(44);
  });
});

test.describe('EDGE CASES', () => {
  test('empty combinations can be reset; absent historical routes remain visible', async ({ page }, info) => {
    await page.getByRole('searchbox').fill('香港');
    await page.getByRole('combobox', { name: '出發機場', exact: true }).selectOption('RMQ');
    const container = page.locator(isMobile(info) ? '#cards' : '#rows');
    await expect(container).toContainText('沒有符合條件');
    await page.getByRole('button', { name: '清除篩選', exact: true }).click();
    await expect(results(page, info)).toHaveCount(4);
    await expect(page.getByRole('combobox', { name: '出發機場', exact: true })).toHaveValue('');
    await page.getByRole('button', { name: '歷史最低紀錄', exact: true }).click();
    await page.getByRole('searchbox').fill('大阪');
    await expect(results(page, info)).toHaveCount(1);
    await expect(results(page, info)).toContainText('本輪未觀測');
    await expect(results(page, info)).toContainText('NT$5,500');
  });
});

test.describe('ERROR / EXCEPTION PATHS', () => {
  test('stale and incomplete observations show honest warnings', async ({ page }) => {
    await expect(page.locator('#freshness')).toBeHidden();
    await page.goto('/stale.html');
    await expect(page.locator('#freshness')).toBeVisible();
    await expect(page.locator('#freshness')).toContainText('超過 36 小時');
    await page.goto('/incomplete.html?view=overview');
    await expect(page.locator('#provenance')).toContainText('結果不完整');
    await expect(page.locator('body')).not.toContainText('PRIVATE_ERROR_DETAIL');
  });
});

test.describe('INPUT VALIDATION', () => {
  test('HTML-shaped source data and search text never execute, and browsing uses no fare API', async ({ page }, info) => {
    const errors = [], requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => { if (!req.url().startsWith('http://127.0.0.1:8766/')) requests.push(req.url()); });
    await page.goto('/incomplete.html?view=overview');
    await page.getByRole('button', { name: '各地三組日期', exact: true }).click();
    await expect(results(page, info).filter({ hasText: '<img src=x onerror=alert(1)>' })).toHaveCount(3);
    await expect(page.locator('img')).toHaveCount(0);
    await page.getByRole('searchbox').fill('<script>alert(1)</script>');
    await expect(page.locator(isMobile(info) ? '#cards' : '#rows')).toContainText('沒有符合條件');
    await page.getByRole('button', { name: '清除篩選', exact: true }).click();
    expect(errors).toEqual([]);
    expect(requests).toEqual([]);
  });
});
