# GitHub Actions 延遲排程修復

## 已確認的故障

2026-10-27 從 GitHub 瀏覽器讀取 run 40453786867 / job 122022290560：自動排程於台北 13:10 啟動，Search and notify 在 0 秒內輸出「目前不在設定的候選搜尋時段，未查詢 API」，整個工作卻顯示成功。原程式以實際啟動小時判斷工作，GitHub 延遲會造成漏查，延遲到 12 點則會把早上的完整查核誤當成候選掃描。

本機 gh 登入憑證另外已失效；這是讀取與部署的阻礙，不是上述雲端漏查的原因。

## 修復設計（依原已核准的四時段與免費額度方案）

- 四個 cron 分開宣告，使 GitHub 的 schedule 事件可以明確指出原時段。
- 讀取該 Actions run 的 created_at，而非重跑時的牆上時鐘，還原最近一次對應的台北排程日期、時間；即使隔日重跑也維持相同去重鍵。
- 10:17／20:17 事件即使晚到仍做完整查核；08:17／12:17 事件仍只蒐集候選。查價使用實際當日日期與當日／月用量限制。
- 超過 24 小時的舊排程明確報錯，不拿舊排程批量補扣額度。已送達時段不重複查詢；保留至少兩天的時段去重資料，支援跨午夜延遲。
- 手動 Run workflow 預設 daily；手動 auto 也執行一次日報，不因按下按鈕的小時而靜默跳過。
- 每輪紀錄附 run ID、attempt、原排程時間、送達與票價筆數；Actions Summary 顯示本輪結果，不把還原的舊紀錄當成本輪成功。額度未查核與查核後沒合格票分開說明。
- 查核條件、免費上限、目的地輪替及憑證保存方式沿用既有設計。

## 驗證計畫

使用既有 unittest 與暫存目錄，外部查價、Discord、時間皆隔離。案例包含：四個準點時段、早上延遲到 13 點、晚上延遲至隔日、同一事件重跑、兩個不同時段、候選掃描不扣 SerpAPI、無效／過期排程、配額不足與來源故障、Summary 拒絕舊 run 資料。完成後部署 main，實際執行雲端查價、核對遠端用量與 Discord 回執；另驗證 schedule 事件路徑。

GitHub 官方說明排程可能延遲或漏發，修復能處理送達的延遲事件，不能承諾 GitHub 未產生的事件準時執行：
https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule

## 部署與實際驗證結果（2026-10-27）

- 修正已部署至 main，程式版本 `ce5ae3f52b1f2fdcc131a26fba73b31cf0817664`。
- 手動以 `mode=auto` 啟動雲端驗證：[run 40501299418](https://github.com/haung17/flight-for-hct/actions/runs/40501299418)，台北時間 20:08 完成，結論 success。
- 雲端 86 項測試通過，原排程時間的 GitHub metadata API 查詢、遠端狀態還原、真實查價、Discord 回執與狀態保存均成功。
- 本輪取得 177 筆快取候選，使用 3 次 SerpAPI 查核 TPE–NRT、2026-11-03 至 2026-11-07 的一組來回票。訂票選項未提供明確雙向含托運證據，因此合格票價 0 筆；Discord 收到的是查核摘要，沒有將不符合條件的票推播為優惠。
- `flight-state` 提交 `c16cf577207fe6a3ccefdb98ef2a40859c8b8bd6` 保存本輪 run ID、`status=sent`、`discord_acknowledged=true`、空錯誤清單及當日 3 次用量；遠端帳戶同時確認 Free Plan、月費 0、已用 9 次、剩餘 241 次。
- 延遲 schedule 事件、跨日及重跑去重由自動測試驗證。本次真實雲端執行是 workflow_dispatch，尚未將部署後自然觸發的 cron 列為已觀察證據。20 點時段已由本次手動查核完成，當晚相同時段會去重，避免重複扣額度與推播。

查看方式：repository → Actions → **Taiwan round-trip fares to Discord** → 點選執行 → **Summary**。摘要會列出候選數、即時查核組數、SerpAPI 次數及 Discord 送達確認；需要逐步追查時開啟 **watch → Search and notify**。
