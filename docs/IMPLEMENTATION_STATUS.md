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

尚未完成：

- 使用者已選定私有 repository `haung17/flight-for-hct`（已確認空倉庫且具 ADMIN 權限），正在部署 GitHub Actions；尚未以雲端執行結果證明排程可用。

雲端部署仍須設定 Secrets、帶入已通知紀錄、執行並檢查 workflow。不能以本機測試代替雲端驗證。
