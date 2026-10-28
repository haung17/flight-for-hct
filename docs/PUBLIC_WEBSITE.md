# Cloudflare Pages 公開機票網站

2026-10-28：使用者已選 Cloudflare Pages 免費方案，帳號註冊完成。沿用既有互動表格，使用平台網址 `https://flight-for-hct.pages.dev`，GitHub 專案保持私有。

## 資料與更新

`public_site.py` 從已保存的 `manual_review.json` 逐層挑選公開欄位，產生獨立目錄的 `index.html` 與 `_headers`。不發布資料目錄、run ID、attempt、詳細錯誤、預算、通知紀錄或憑證。來源不完整時保留提示。超過 36 小時未更新時頁面顯示提醒；資料時間永遠是觀測時間。

訪客可以搜尋、選出發機場、排序、查看各城市三組日期及歷史最低。瀏覽與操作均在瀏覽器處理，不會使用查價 API。快取票價不代表含托運或可訂購的最終金額。

`Publish public flight website` workflow 在原監控 workflow 成功後自動執行，也支援手動發布，以及網站程式更新後重新部署。它只讀取 `flight-state` 一個 commit 的報表，先測試及建置，再以 Wrangler 上傳 `public-dist`。失敗不替換線上版本。這個發布流程本身不查價、不推送 Discord、不增加 SerpAPI 使用量。

## 部署設定

- Cloudflare Direct Upload Pages 專案：`flight-for-hct`，production branch：`main`。
- GitHub Actions Secrets：`CLOUDFLARE_ACCOUNT_ID`、`CLOUDFLARE_API_TOKEN`。
- Token 只需本 Cloudflare 帳號的 Account / Cloudflare Pages / Edit；不需 Global API Key 或 DNS 權限。Cloudflare 此權限涵蓋該帳號的 Pages 專案，並非單一網站。
- 初次網站可上傳同一公開成品壓縮檔；往後由 GitHub Actions 自動部署。
- 使用免費平台網址，不購買網域或升級付費方案。平台與資料源免費額度以各服務當期規則為準。

## 驗證

執行 `python -m unittest discover -s tests -v`。公開匯出測試涵蓋巢狀欄位隔離、連結限制、HTML 跳脫、無效資料拒絕與輸出目錄隔離。部署後以未登入瀏覽器檢查公開網址的搜尋、分頁、歷史及資料時間。

官方部署文件：https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/
