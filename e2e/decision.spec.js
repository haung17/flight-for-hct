const { test, expect } = require('@playwright/test');

const results = (page, info) => page.locator(info.project.name.includes('mobile') ? '#cards .fare-card' : '#rows > tr');
const select = (page, name) => page.getByRole('combobox', { name, exact: true });
const query = page => Object.fromEntries(new URL(page.url()).searchParams);

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date('2026-10-28T20:00:00+08:00') });
});

test('decision tags select the right trips', async ({ page }, info) => {
  await page.goto('/?view=overview');
  for (const [tag, routes] of [
    ['連假可飛', ['TPE → HKG']], ['週末快閃', ['TPE → HKG']], ['請假≤2天', ['TPE → SEL']], ['破紀錄', ['TPE → TYO']],
    ['早去晚回', ['TPE → HKG', 'TPE → TYO', 'RMQ → TYO']], ['排除紅眼', ['TPE → HKG', 'TPE → TYO', 'RMQ → TYO']],
  ]) {
    await select(page, '決策標籤').selectOption(tag);
    await expect(results(page, info)).toHaveCount(routes.length);
    for (const [i, route] of routes.entries()) await expect(results(page, info).nth(i)).toContainText(route);
  }
  await select(page, '決策標籤').selectOption('破紀錄');
  await expect(results(page, info).first()).toContainText('⚡ 疑似破紀錄（待確認托運）');
});

test('region, leave-day and price-position sorting work', async ({ page }, info) => {
  await page.goto('/?view=overview');
  await select(page, '排序').selectOption('leave');
  await expect(results(page, info).first()).toContainText('請假 0 天');
  await select(page, '排序').selectOption('tier');
  await expect(results(page, info).first()).toContainText('TPE → TYO');
  await expect(results(page, info).last()).toContainText('近 90 天樣本不足');
  await select(page, '地區').selectOption('KR');
  await expect(results(page, info)).toHaveCount(1);
  await expect(results(page, info).first()).toContainText('首爾');
});

test('the address restores filters, follows changes and resets', async ({ page }, info) => {
  await page.goto('/?view=overview&origin=RMQ&region=JP&tag=' + encodeURIComponent('早去晚回') + '&q=' + encodeURIComponent('東京') + '&sort=leave&utm=keep');
  await expect(select(page, '出發機場')).toHaveValue('RMQ');
  await expect(select(page, '地區')).toHaveValue('JP');
  await expect(select(page, '決策標籤')).toHaveValue('早去晚回');
  await expect(page.getByRole('searchbox')).toHaveValue('東京');
  await expect(select(page, '排序')).toHaveValue('leave');
  await expect(results(page, info)).toHaveCount(1);
  await select(page, '出發機場').selectOption('TPE');
  await page.getByRole('button', { name: '各地三組日期', exact: true }).click();
  expect(query(page)).toEqual({ origin: 'TPE', region: 'JP', tag: '早去晚回', q: '東京', sort: 'leave', view: 'dates', utm: 'keep' });
  await page.reload();
  await expect(results(page, info)).toHaveCount(2);
  await expect(page.getByRole('button', { name: '各地三組日期', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: '清除篩選', exact: true }).click();
  expect(query(page)).toEqual({ view: 'dates', utm: 'keep' });
  await expect(select(page, '排序')).toHaveValue('price');
});

test('unknown address values are ignored and never executed', async ({ page }, info) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/?origin=XXX&region=ZZ&tag=nope&sort=bad&view=bad&status=%3Cimg%3E');
  // The home view lists fares checked for baggage.
  await expect(results(page, info)).toHaveCount(2);
  expect(query(page)).toEqual({});
  await page.goto('/?view=overview&q=%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E');
  await expect(page.locator(info.project.name.includes('mobile') ? '#cards' : '#rows')).toContainText('沒有符合條件');
  await expect(page.locator('img')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('verified offers stay separate from cached prices and follow the filters', async ({ page }, info) => {
  await page.goto('/?view=overview');
  const deals = page.locator('#verified');
  await expect(deals).toBeVisible();
  for (const text of ['🏆 破紀錄新低', 'NT$7,678', '原最低紀錄 NT$8,200，再省 NT$522', '1 free checked bag']) await expect(deals).toContainText(text);
  await expect(results(page, info).filter({ hasText: 'NT$7,678' })).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText('PRIVATE_DEAL_DETAIL');
  await select(page, '出發機場').selectOption('RMQ');
  await expect(deals).toBeHidden();
  await page.goto('/incomplete.html?view=overview');
  await expect(deals).toContainText('<img src=x onerror=alert(2)>');
  await expect(page.locator('img')).toHaveCount(0);
});

for (const width of [1365, 900, 360]) {
  test(`charts and labels fit at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ['/?view=overview', '/?view=dates', '/?view=history']) {
      await page.goto(path);
      const list = page.locator(width > 900 ? '#rows' : '#cards');
      if (path !== '/?view=history') {
        await expect(list.locator('svg.meter circle').first()).toBeVisible();
        await expect(list.locator('.tier').first()).toHaveText(/低檔|合理|偏高/);
      }
      if (path !== '/?view=dates') {
        await expect(list.locator('svg.spark').first()).toBeVisible();
        await expect(list.getByText('走勢樣本不足').first()).toBeVisible();
      }
      const clipped = await page.evaluate(() => {
        const bad = [];
        if (document.documentElement.scrollWidth > innerWidth) bad.push('page overflow');
        document.querySelectorAll('.chip,.plot,.plot svg,.controls select,.fare-card').forEach(el => {
          const box = el.getBoundingClientRect();
          if (!box.width) return;
          const parent = el.closest('td,.fare-card,.controls').getBoundingClientRect();
          if (box.left < parent.left - 1 || box.right > parent.right + 1) bad.push(el.outerHTML.slice(0, 120));
        });
        return bad;
      });
      expect(clipped).toEqual([]);
    }
    await page.goto('/?view=overview');
    await page.screenshot({ path: test.info().outputPath(`board-${width}.png`), fullPage: true });
  });
}

test('the RSS feed is linked, well formed and public', async ({ page, request }) => {
  await page.goto('/?view=overview');
  await expect(page.locator('link[rel="alternate"][type="application/rss+xml"]')).toHaveAttribute('href', 'deals.xml');
  const xml = await (await request.get('/deals.xml')).text();
  const feed = await page.evaluate(text => {
    const doc = new DOMParser().parseFromString(text, 'application/xml');
    return { broken: doc.querySelectorAll('parsererror').length, titles: [...doc.querySelectorAll('item > title')].map(t => t.textContent) };
  }, xml);
  expect(feed).toEqual({ broken: 0, titles: ['🏆 破紀錄新低｜台北桃園 → 首爾 NT$7,678'] });
  expect(xml).not.toContain('PRIVATE');
});
