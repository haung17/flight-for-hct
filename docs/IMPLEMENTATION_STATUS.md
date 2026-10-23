# 驗證狀態：2026-10-23

使用者選定改造 flight-watch；來源、版本與本地修改記錄於 UPSTREAM.md。

已驗證：

- 本機 bundled Python 3.12.14 可直接執行，無 venv、無 pip 安裝需求。
- PowerShell `Run.ps1 -Mode demo` 可運行；假資料明確標示，測試證明不連網、不發送、不改歷史。
- `Run.ps1 -Mode tests`：37 項測試通過。包含來回驗證、分頁、國際目的地、快取日期、去重、比較基準、Discord 部分送達、429、逾時、原子保存與單機鎖。
- GitHub 工作流程的實際 restore/save Bash 腳本已對本機 Git remote 跑過兩輪，狀態可保存／復原、第二次接續第一次提交，主分支不變，.env 未進入狀態分支。
- 對 Travelpayouts 官方公開城市目錄做過真實唯讀請求：回傳 9,653 個城市；TPE/KHH/RMQ 國別為 TW，TYO 為 JP，MAD 為 ES。這只是目錄連線驗證，不是票價查詢驗證。
- 使用者設定的兩項憑證已通過讀取與真實驗證；程式不顯示秘密，.env 已排除於 Git，範本已恢復空白。
- 14:31 真實預覽取得 583 筆，發現搜尋連結有較舊快取，新增過濾後於 14:33 取得 256 筆；21 次價格查詢全部成功，沒有截斷，選出 10 筆，Discord 確認送達全部項目。
- 當天重跑 daily 直接跳過；14:35 真實 alert 沿用 256 筆條件資料、沒有新的可證實降價，保持安靜。詳見 LIVE_VERIFICATION.md。

雲端部署已驗證：

- 私有 repository `haung17/flight-for-hct` 的 main 已部署程式；兩項 Actions Secrets 已設定；專用 flight-state 分支已帶入本機觀測與 10 筆已通知紀錄。
- 雲端預覽 39912892028、雲端 Discord 測試 39913015704、正式 auto 39913180498 全部 success。
- 正式 auto 使用固定 SHA 的官方 Node.js 24 Actions，37 項測試成功；讀取狀態、21 次真實查價與狀態提交／推送步驟均成功。
- 雲端狀態再次讀回：256 組觀測、10 筆已通知、last_daily=2026-10-23、最後狀態 no-new-alerts，送出 0 筆、錯誤 0、截斷 0，符合沒有新降價就不重複推播的要求。
- 工作流程為 active、預設分支為 main；cron `17 */2 * * *`，台北 08 點時段執行日報，其餘時段為快報。GitHub 排程可能延遲，尚未聲稱已觀察到下一次未來排程事件。

詳細 run 連結與真實驗證記錄見 LIVE_VERIFICATION.md。未註冊 Windows 排程；日常執行由 GitHub Actions 負責。
