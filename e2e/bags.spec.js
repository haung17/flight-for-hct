const { test, expect } = require('@playwright/test');

const results = (page, info) => page.locator(info.project.name.includes('mobile') ? '#cards .fare-card' : '#rows > tr');
const select = (page, name) => page.getByRole('combobox', { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-28T20:00:00+08:00') });
});

test('only fares checked for baggage both ways are listed', async ({ page }, info) => {
  await page.goto('/');
  // Bag-inclusive fares are the first thing shown.
  await expect(page.getByRole('button', { name: '含來回托運', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#cheapest')).toHaveText('NT$7,678');
  await expect(page.locator('#cities')).toHaveText('2 個城市');
  await expect(page.locator('#new-lows')).toHaveText('1 條路線');
  await expect(results(page, info)).toHaveCount(3);
  const first = results(page, info).first();
  for (const text of ['TPE → SEL', 'NT$7,678', '去程：1 free checked bag', '回程：1 free checked bag', '測試賣家', 'TW 664 / TW 663', '今天查核']) await expect(first).toContainText(text);
  // Cached prices, including the cheaper NT$4,000 fare, never enter this list.
  await expect(results(page, info).filter({ hasText: 'NT$4,000' })).toHaveCount(0);
  await expect(page.locator('#scope')).toContainText('只列出去程與回程都含托運');
  await expect(first.getByRole('link', { name: 'Google', exact: true })).toBeVisible();
});

test('airline-rule fares show the cheapest recent date, its evidence and price level', async ({ page }, info) => {
  await page.goto('/?q=東京&origin=TPE');
  await expect(results(page, info)).toHaveCount(1);
  const row = results(page, info).first();
  for (const text of ['航空規定含托運', 'NT$8,800', '每程至少 1 件 23 公斤', '低檔', '快取 10-28', '訂票前請再確認']) await expect(row).toContainText(text);
  await expect(row).not.toContainText('已查核');
  await expect(row.getByRole('link', { name: '航空公司規定', exact: true })).toHaveAttribute('href', /^https:\/\/www\.china-airlines\.com\//);
  await expect(row.getByRole('link', { name: 'Google', exact: true })).toHaveAttribute('href', /2026-12-02/);
  // Osaka was last seen five days ago: comparable, but not offered as a current price.
  await page.getByRole('searchbox').fill('大阪');
  await expect(results(page, info).filter({ hasText: 'NT$' })).toHaveCount(0);
});

test('the list runs from low to high, and an old check is not the lowest price', async ({ page }, info) => {
  await page.clock.setFixedTime(new Date('2026-11-20T20:00:00+08:00'));
  await page.goto('/?view=bags');
  for (const [i, price] of ['NT$7,678', 'NT$8,800', 'NT$12,000'].entries()) await expect(results(page, info).nth(i)).toContainText(price);
  // Seoul NT$7,678 was checked 23 days ago: listed in order and marked, but not the headline.
  await expect(results(page, info).first()).toContainText('23 天前查核');
  await expect(page.locator('#cheapest')).toHaveText('NT$8,800');
});

test('old checks are marked and unknown details are not invented', async ({ page }, info) => {
  await page.goto('/?view=bags&origin=RMQ');
  await expect(results(page, info)).toHaveCount(1);
  const row = results(page, info).first();
  await expect(row).toContainText('20 天前查核');
  await expect(row).toContainText('價格可能已變');
  await expect(row).toContainText('去程：已核對含托運');
  await expect(row).toContainText('起飛時刻未保存');
});

test('filters, sorting and layout work in the baggage list', async ({ page }, info) => {
  await page.goto('/?view=bags');
  await expect(select(page, '歷史比較')).toBeEnabled();
  await select(page, '排序').selectOption('price-desc');
  await expect(results(page, info).first()).toContainText('NT$12,000');
  await select(page, '地區').selectOption('TH');
  await expect(page.locator(info.project.name.includes('mobile') ? '#cards' : '#rows')).toContainText('沒有符合條件');
  await page.getByRole('button', { name: '清除篩選', exact: true }).click();
  for (const width of info.project.name.includes('mobile') ? [390, 360, 320] : [1365]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth
      && [...document.querySelectorAll('#cards .fare-card')].every(c => c.scrollWidth <= c.clientWidth))).toBe(true);
  }
  await page.getByRole('button', { name: '目的地總覽', exact: true }).click();
  await expect(select(page, '歷史比較')).toBeEnabled();
});
