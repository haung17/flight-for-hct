# 手機閱讀與選單修正（2026-10-28）

使用者要求改善手機版、修正僅見台中機場的選單，並加入有意義的測試。

## 根因與版面

原 HTML 把 `<option value="TPE">` 寫成 `</option value="TPE">`。瀏覽器將桃園當成選單外文字，未建立可選的 option。歷史比較的 new-low 與排序的 price-desc 也有同類錯誤，已一併修正。

900px 以下使用直向卡片，價格與路線置頂，日期、歷史比較及比價按鈕有獨立標籤；電腦保留表格。卡片直接沿用已篩選、排序及跳脫的表格儲存格內容，避免兩種版面產生不同數據。窄手機卡片標頭自動分行，操作按鈕與選單至少 44px。篩選目前涵蓋桃園 TPE 與台中 RMQ，與既有資料源設定一致；並加入清除篩選。

只增加 CSS 橫向捲動仍需使用者左右找價格與連結，無法滿足這次閱讀需求；整站重寫框架則會放大維護成本。因此保留單檔網站，新增手機專用卡片與共享的篩選結果。

## 可重跑的測試

固定 Playwright 套件版本及 lockfile，測試使用隔離的假資料與固定時間，不讀取 .env、不消耗機票 API、不發送 Discord。測試前由實際 public exporter 產生 HTML。另測試本輪即將部署的真實資料成品。

4 個瀏覽器／尺寸配置：桌機 Chromium 1365px、手機 Chromium 390px、小手機 Chromium 320px、手機 WebKit 390px（模擬 Safari 核心，不等於實體 iPhone 測試）。每個配置 8 個案例，共 32 個 E2E。

- HAPPY PATH：全部機場選項及實際結果、搜尋與機場篩選跨分頁保持、三組日期與歷史展開、全部比較狀態、正反價格排序、版面切換與比價按鈕。
- EDGE CASES：篩選交集沒有結果、清除恢復、歷史保留本輪未觀測路線。
- ERROR / EXCEPTION PATHS：資料過期及來源不完整提示，詳細內部錯誤不公開。
- INPUT VALIDATION：HTML 形狀的來源資料及搜尋字串不執行，瀏覽與操作不發出外部查價請求。
- 生產成品：真實資料三個分頁都能載入、兩個機場選項完整、手機卡片及頁面無橫向溢出、無 JavaScript 例外。

重跑（使用可執行的系統 Python；Windows 用 npm.cmd）：

```text
python -m unittest discover -s tests -q
python e2e/build_fixture.py
npm ci
npx playwright install chromium webkit
npm run test:e2e
```

若本機沒有 public-dist/index.html，4 個生產成品 smoke test 會明確略過；GitHub 發布流程先建置 public-dist，32 個案例全部必須執行成功才能部署。測試自行啟停 8766 埠的測試伺服器，不能同時占用該埠。

在 GitHub Actions 的 Publish public flight website → Desktop and mobile E2E gate 可查看結果；browser-test-results artifact 保留 7 天，包含 HTML 報告，以及失敗時的畫面與 trace。E2E 失敗會阻擋新網站發布，原線上版本保持可用。

## 驗證結果

- 本機既有 Python 測試：114 項通過。
- [GitHub Actions run 40689732843](https://github.com/haung17/flight-for-hct/actions/runs/40689732843)：32 個 E2E 全數通過（29.6 秒），包含 4 個真實生產成品案例，沒有略過。測試報告 artifact 已上傳；其後 Cloudflare 部署成功。
- 程式版本 `24afb4c`；部署網址 `https://605d301b.flight-for-hct.pages.dev`；正式入口 `https://flight-for-hct.pages.dev/`。
- 正式網址 390px Chrome 實測：卡片 grid 顯示、寬表格隱藏、頁面無橫向溢出；桃園選項可用且結果全為 TPE（34 筆），台中結果全為 RMQ（2 筆），清除後恢復 36 筆。這些筆數取決於當次觀測資料，並非固定產品限制。
- 手機正式畫面保存在本機 `E:\機票查詢\results\rwd-mobile-live.png`；瀏覽器尺寸已恢復。
