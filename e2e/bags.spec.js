const { test, expect } = require('@playwright/test');

const mobile = info => info.project.name.includes('mobile');
const results = (page, info) => page.locator(mobile(info) ? '#cards .fare-card' : '#rows > tr');
// Fares that only follow an airline's rule have a list of their own.
const block = page => page.getByRole('region', { name: '未驗證：依航空公司規定推估', exact: true });
const unverified = (page, info) => page.locator(mobile(info) ? '#unverified-cards .fare-card' : '#unverified-rows > tr');
const select = (page, name) => page.getByRole('combobox', { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-28T20:00:00+08:00') });
});

test('headline numbers and the main list hold only tickets checked for baggage both ways', async ({ page }, info) => {
  await page.goto('/');
  // Bag-inclusive fares are the first thing shown.
  await expect(page.getByRole('button', { name: '含來回托運', exact: true })).toHaveAttribute('aria-pressed', 'true');
  for (const [i, text] of ['已驗證含托運的目的地2 個城市', '已驗證最低含來回托運價NT$7,678', '近 7 天查核通過1 組'].entries()) await expect(page.locator('.stat').nth(i)).toHaveText(text);
  await expect(results(page, info)).toHaveCount(2);
  const first = results(page, info).first();
  for (const text of ['已查核', 'TPE → SEL', 'NT$7,678', '去程：1 free checked bag', '回程：1 free checked bag', '測試賣家', 'TW 664 / TW 663', '今天查核']) await expect(first).toContainText(text);
  // Neither the cached NT$4,000 nor the NT$4,500 that follows an airline's rule was checked.
  for (const text of ['NT$4,000', 'NT$4,500', '未驗證']) await expect(results(page, info).filter({ hasText: text })).toHaveCount(0);
  await expect(page.locator('#scope')).toContainText('只列出逐票查核');
  await expect(page.locator('#count')).toHaveText('顯示 2 筆');
  await expect(first.getByRole('link', { name: 'Google', exact: true })).toBeVisible();
});

test('airline-rule fares are a block of their own, marked as not verified', async ({ page }, info) => {
  await page.goto('/');
  await expect(block(page)).toContainText('沒有逐票查核');
  await expect(block(page)).toContainText('顯示 2 筆');
  await expect(unverified(page, info)).toHaveCount(2);
  for (const [i, price] of ['NT$4,500', 'NT$8,800'].entries()) {
    const row = unverified(page, info).nth(i);
    for (const text of ['未驗證', price]) await expect(row).toContainText(text);
    for (const text of ['已查核', '含托運總價']) await expect(row).not.toContainText(text);
  }
  const [checked, inferred] = [await results(page, info).last().boundingBox(), await block(page).boundingBox()];
  expect(inferred.y).toBeGreaterThanOrEqual(checked.y + checked.height);
  // Views without baggage information do not show it.
  await page.getByRole('button', { name: '目的地總覽', exact: true }).click();
  await expect(block(page)).toBeHidden();
  await page.goto('/incomplete.html');
  await expect(unverified(page, info).first()).toContainText('<img src=x onerror=alert(3)>');
  await expect(page.locator('img')).toHaveCount(0);
});

test('an airline-rule fare shows the cheapest recent date, the rule and its price level', async ({ page }, info) => {
  await page.goto('/?q=東京&origin=TPE');
  await expect(page.locator(mobile(info) ? '#cards' : '#rows')).toContainText('沒有符合條件的已查核票');
  await expect(unverified(page, info)).toHaveCount(1);
  const row = unverified(page, info).first();
  for (const text of ['NT$8,800', '每程至少 1 件 23 公斤', '低檔', '快取 10-28', '訂票前請再確認']) await expect(row).toContainText(text);
  await expect(row.getByRole('link', { name: '航空公司規定', exact: true })).toHaveAttribute('href', /^https:\/\/www\.china-airlines\.com\//);
  await expect(row.getByRole('link', { name: 'Google', exact: true })).toHaveAttribute('href', /2026-12-02/);
  // Osaka was last seen five days ago: comparable, but not offered as a current price.
  await page.getByRole('searchbox').fill('大阪');
  await expect(block(page)).toBeHidden();
});

test('each list has its own order, and an old check is not the lowest price', async ({ page }, info) => {
  await page.clock.setFixedTime(new Date('2026-11-20T20:00:00+08:00'));
  await page.goto('/?view=bags');
  for (const [i, price] of ['NT$7,678', 'NT$12,000'].entries()) await expect(results(page, info).nth(i)).toContainText(price);
  for (const [i, price] of ['NT$4,500', 'NT$8,800'].entries()) await expect(unverified(page, info).nth(i)).toContainText(price);
  // Seoul NT$7,678 was checked 23 days ago: listed in order and marked, but not the headline.
  // No price that was not checked may take its place.
  await expect(results(page, info).first()).toContainText('23 天前查核');
  await expect(page.locator('#cheapest')).toHaveText('近 7 天沒有');
  await expect(page.locator('#new-lows')).toHaveText('0 組');
  await select(page, '排序').selectOption('price-desc');
  await expect(results(page, info).first()).toContainText('NT$12,000');
  await expect(unverified(page, info).first()).toContainText('NT$8,800');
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

test('filters and layout work in both baggage lists', async ({ page }, info) => {
  await page.goto('/?view=bags');
  await expect(select(page, '歷史比較')).toBeEnabled();
  await select(page, '地區').selectOption('TH');
  await expect(page.locator(mobile(info) ? '#cards' : '#rows')).toContainText('沒有符合條件');
  await expect(block(page)).toBeHidden();
  await page.getByRole('button', { name: '清除篩選', exact: true }).click();
  await expect(unverified(page, info)).toHaveCount(2);
  for (const width of mobile(info) ? [390, 360, 320] : [1365]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth
      && [...document.querySelectorAll('.fare-card')].every(c => c.scrollWidth <= c.clientWidth))).toBe(true);
    // Cards look the same in both lists.
    if (mobile(info)) expect(await page.evaluate(() => ['cards', 'unverified-cards'].map(id => {
      const card = document.querySelector(`#${id} .fare-card`), title = card.querySelector('h2 .city');
      return title.getBoundingClientRect().left - card.getBoundingClientRect().left;
    }).reduce((a, b) => a - b))).toBe(0);
  }
  await page.getByRole('button', { name: '目的地總覽', exact: true }).click();
  await expect(select(page, '歷史比較')).toBeEnabled();
});
