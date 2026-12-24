const { test, expect } = require('@playwright/test');

const results = (page, info) => page.locator(info.project.name.includes('mobile') ? '#cards .fare-card' : '#rows > tr');
const unverified = (page, info) => page.locator(info.project.name.includes('mobile') ? '#unverified-cards .fare-card' : '#unverified-rows > tr');
const select = (page, name) => page.getByRole('combobox', { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-28T20:00:00+08:00') });
});

test('each route shows its current low against the lowest ever seen', async ({ page }, info) => {
  await page.goto('/?view=overview');
  await page.getByRole('button', { name: '含托運比價', exact: true }).click();
  await expect(results(page, info)).toHaveCount(3);
  // Every list opens from the lowest price to the highest.
  for (const [i, price] of ['NT$7,678', 'NT$10,000', 'NT$12,000'].entries()) await expect(results(page, info).nth(i)).toContainText(price);
  // Seoul: NT$7,000 was the record, but that trip has departed and cannot be the current price.
  const seoul = results(page, info).nth(0);
  for (const text of ['NT$7,000', '2026-10-01', '貴 NT$678', '10%', '高於歷史最低', '2026-12-11']) await expect(seoul).toContainText(text);
  await expect(page.locator('body')).not.toContainText('最高含托運價');
  await expect(page.locator('#scope')).toContainText('另有 2 條航線還沒有查核通過的票');
});

test('prices that follow an airline rule are compared in a list of their own', async ({ page }, info) => {
  await page.goto('/?view=compare');
  await expect(results(page, info).filter({ hasText: '未驗證' })).toHaveCount(0);
  await expect(unverified(page, info)).toHaveCount(3);
  for (const [i, price] of ['NT$4,500', 'NT$6,500', 'NT$8,800'].entries()) for (const text of ['未驗證', price]) await expect(unverified(page, info).nth(i)).toContainText(text);
  await expect(page.locator('#unverified')).not.toContainText('含托運價');
  await page.getByRole('searchbox').fill('大阪');
  await expect(results(page, info)).toHaveCount(1);
  await expect(results(page, info).first()).toContainText('NT$10,000');
  await expect(unverified(page, info).first()).toContainText('創觀測新低');
  await page.getByRole('searchbox').fill('東京');
  for (const text of ['NT$8,800', 'NT$8,000', '貴 NT$800', '展開 2 筆']) await expect(unverified(page, info).first()).toContainText(text);
});

test('a first record is not presented as a comparison', async ({ page }, info) => {
  await page.goto('/?view=compare&origin=RMQ');
  await expect(results(page, info)).toHaveCount(1);
  await expect(results(page, info).first()).toContainText('首次紀錄');
  await expect(results(page, info).first()).not.toContainText('貴');
});

test('history filter works on both lists of both baggage pages', async ({ page }, info) => {
  const lists = async (checked, inferred) => {
    for (const [list, text] of [[results(page, info), checked], [unverified(page, info), inferred]]) {
      await expect(list).toHaveCount(1);
      await expect(list).toContainText(text);
    }
  };
  await page.goto('/?view=compare&status=new-low');
  await lists('NT$10,000', 'NT$6,500');
  await select(page, '歷史比較').selectOption('higher');
  await lists('NT$7,678', 'NT$8,800');
  await page.getByRole('button', { name: '含來回托運', exact: true }).click();
  await lists('歷史最低 NT$7,000', '歷史最低 NT$8,000');
});

test('dates can be compared and departed trips are marked', async ({ page }, info) => {
  await page.goto('/?view=compare&q=首爾');
  const row = results(page, info).first();
  await row.locator('summary').click();
  const dates = row.locator('details tbody tr');
  await expect(dates).toHaveCount(3);
  await expect(dates.nth(0)).toContainText('最低');
  await expect(dates.nth(0)).toContainText('已出發');
  await expect(dates.nth(1)).toContainText('+678');
  await expect(dates.nth(2)).toContainText('+2,178');
});

test('sorting by distance from the record stays here and the layout fits', async ({ page }, info) => {
  await page.goto('/?view=compare&sort=gap');
  await expect(select(page, '排序')).toHaveValue('gap');
  await expect(results(page, info).last()).toContainText('NT$7,678');
  await expect(unverified(page, info).last()).toContainText('NT$8,800');
  for (const width of info.project.name.includes('mobile') ? [390, 360, 320] : [1365]) {
    await page.setViewportSize({ width, height: 900 });
    for (const list of [results(page, info), unverified(page, info)]) await list.first().locator('details').evaluate(d => { d.open = true; });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth
      && [...document.querySelectorAll('.fare-card')].every(c => c.scrollWidth <= c.clientWidth))).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`compare-${width}.png`), fullPage: true });
  }
  await page.getByRole('button', { name: '目的地總覽', exact: true }).click();
  await expect(select(page, '排序')).toHaveValue('price');
});
