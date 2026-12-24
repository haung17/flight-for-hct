const { test, expect } = require('@playwright/test');

const rows = page => page.locator('#ranges .range:not(.axis)');
const select = (page, name) => page.getByRole('combobox', { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-28T20:00:00+08:00') });
  await page.goto('/?view=charts');
});

test('every observed route is drawn, including ones absent this run', async ({ page }) => {
  await expect(page.getByRole('button', { name: '圖表總覽', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(rows(page)).toHaveCount(5);
  await expect(page.locator('.table-wrap')).toBeHidden();
  await expect(page.locator('#cards')).toBeHidden();
  await expect(rows(page).filter({ hasText: '大阪' })).toContainText('本輪未觀測');
  const tokyo = rows(page).filter({ hasText: 'TPE → TYO' });
  await expect(tokyo).toContainText('最低 NT$5,000');
  await expect(rows(page).first()).toContainText('香港');
  await expect(tokyo.locator('svg title')).toContainText('NT$5,000–NT$6,000');
  await expect(page.locator('#volume rect')).toHaveCount(2);
  await expect(page.locator('#chart-summary')).toContainText('5 條航線');
});

test('verified lows are a separate chart and all charts follow the filters', async ({ page }) => {
  const lows = page.locator('#verified-chart .range:not(.axis)');
  await expect(lows).toHaveCount(2);
  await expect(lows.first()).toContainText('NT$7,678');
  await select(page, '排序').selectOption('price-desc');
  await expect(lows.first()).toContainText('NT$12,000');
  await select(page, '排序').selectOption('price');
  await expect(page.locator('#ranges')).not.toContainText('NT$7,678');
  await select(page, '出發機場').selectOption('RMQ');
  await expect(rows(page)).toHaveCount(1);
  await expect(lows).toHaveCount(1);
  await page.getByRole('searchbox').fill('沒有這個城市');
  await expect(page.locator('#charts')).toContainText('沒有符合條件');
  await page.getByRole('button', { name: '清除篩選', exact: true }).click();
  await expect(rows(page)).toHaveCount(5);
  await page.getByRole('button', { name: '目的地總覽', exact: true }).click();
  await expect(page.locator('#charts')).toBeHidden();
});

test('charts fit and marks stay inside their track', async ({ page }) => {
  for (const width of [1365, 900, 360, 320]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => {
      const bad = document.documentElement.scrollWidth > innerWidth ? ['page'] : [];
      document.querySelectorAll('#charts svg').forEach(svg => {
        const box = svg.getBoundingClientRect();
        svg.querySelectorAll('circle,rect,line').forEach(el => {
          const b = el.getBoundingClientRect();
          if (b.left < box.left - 1 || b.right > box.right + 1) bad.push(el.outerHTML);
        });
      });
      return bad;
    })).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`charts-${width}.png`), fullPage: true });
  }
});
