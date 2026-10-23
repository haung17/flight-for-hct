# 真實執行驗證（2026-10-23，Asia/Taipei）

## 本機

- 14:31：使用使用者自己的 Token，對三個出發點和 180 天涵蓋的七個月份做真實預覽；預覽不發送、不保存票價狀態。發現來源連結可能帶數日前搜尋日，修正程式，在缺精確 found_at 時排除超過兩個日曆日的連結快取。
- Discord Incoming Webhook 連線測試：API 回傳訊息 ID，程式顯示已確認收到測試通知；密鑰未列印。
- 14:33：正式 daily 查詢 21 次，成功 21、失敗 0、截斷 0；符合行程與快取條件 256 筆，選出並確認送達 10 筆。
- 發送後 data/seen.json 有 10 個確認紀錄，data/baseline.json 有 256 組可辨識行程，data/state.json 的 last_daily 為 2026-10-23。
- 再跑 daily：顯示今天已送達，未再次抓價或發送。
- 14:35：真實 alert 再次取得 256 筆；尚無足夠歷史判定新降價，選出 0 筆、沒有發送訊息，正常保存觀測。

已發送日報的價格例子（快取參考，不保證目前可訂）：台北—香港 NT$4,339（12/03–12/07），高雄—濟州 NT$4,392（11/23–11/28），台中—香港 NT$4,402（11/19–11/22）。

## 雲端

部署目標為使用者提供的私有 repository：https://github.com/haung17/flight-for-hct 。已確認初始為空且具 ADMIN 權限，已推送 main，設定兩項 Actions Secrets，並建立只有 data/ 的 flight-state 分支，帶入本機已確認通知與歷史。未註冊 Windows 排程。

- [雲端預覽 39912892028](https://github.com/haung17/flight-for-hct/actions/runs/39912892028)：success；37 項測試成功、成功讀回既有狀態，真實抓價 256 筆；預覽不發送、不保存新狀態。
- [雲端 Discord 測試 39913015704](https://github.com/haung17/flight-for-hct/actions/runs/39913015704)：success；Search and notify 步驟成功，由雲端發送連線測試，驗證 repository Secrets 可用。
- 初次雲端執行發現舊上游 Actions 版本會被強制切換 Node.js 24 並警告，因此改用已核對官方 tag 的 checkout v7.0.1、setup-python v7.1.0，固定至完整 commit SHA，兩者均原生使用 node24。
- [正式 auto 39913180498](https://github.com/haung17/flight-for-hct/actions/runs/39913180498)：success，執行時間台北 14:42–14:43；37 項測試、恢復歷史、真實查價、保存狀態與推送狀態分支全部成功。查價成功 21 次、失敗 0、符合 256 筆、選出 0 筆；沒有新降價，因此沒有重複通知。
- 從遠端 flight-state 再讀回驗證：10 個確認通知、256 組歷史觀測、last_daily=2026-10-23、last_run.status=no-new-alerts、sent=0、errors=[]、truncated=0。狀態樹只包含五個 data/*.json，沒有 .env。
- repository 仍為 private，預設分支 main，daily.yml 為 active。每兩小時第 17 分（UTC）約略執行，換算台北偶數小時第 17 分；台北 08 點時段為日報。未來排程不保證準點，不將設定啟用冒稱為已觀察到未來事件。
