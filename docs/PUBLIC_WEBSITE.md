# Cloudflare Pages 公開機票網站

2026-10-28：Cloudflare Pages 免費網站與 GitHub Actions 自動部署均已上線。沿用既有互動表格，使用平台網址 `https://flight-for-hct.pages.dev`，GitHub 專案保持私有。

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

## 已完成驗證（2026-10-28）

- 本機 114 項測試通過；GitHub 的公開匯出測試、建置及部署成功。
- 首次自動發布：[Actions run 40684777001](https://github.com/haung17/flight-for-hct/actions/runs/40684777001)，程式版本 `a61463f`；部署網址 `https://a56fed38.flight-for-hct.pages.dev`。
- 正式網址匿名 HTTPS 200，公開成品內容與本機版本一致（Windows/Linux 換行差異已排除），安全標頭生效。
- 網站初版資料時間 2026-10-28 18:38（台灣），34 城市、71 組日期、36 筆本輪路線比較。這是資料觀測時間，不是部署時間。
- 正式網站測過東京搜尋、三組日期、歷史日表展開、台中出發篩選、價格反向排序；未出現瀏覽器 JavaScript 錯誤。
- Chrome 390px 手機寬度驗證：控制項重排、頁面無水平溢出，寬表格在自身容器內水平捲動；測試結束已恢復瀏覽器尺寸。
- 使用者明確批准本帳號 Pages Write、無到期日的部署 Token。憑證僅存入 GitHub Secrets，未寫入本機專案或網站；網站訪客不需 Cloudflare 或 GitHub 帳號。
