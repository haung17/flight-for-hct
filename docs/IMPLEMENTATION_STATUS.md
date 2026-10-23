# 驗證狀態：2026-10-23

使用者選定改造 flight-watch；來源、版本與本地修改記錄於 UPSTREAM.md。

已驗證：

- 本機 bundled Python 3.12.14 可直接執行，無 venv、無 pip 安裝需求。
- PowerShell `Run.ps1 -Mode demo` 可運行；假資料明確標示，測試證明不連網、不發送、不改歷史。
- `Run.ps1 -Mode tests`：36 項測試通過。包含來回驗證、分頁、國際目的地、去重、比較基準、Discord 部分送達、429、逾時、原子保存與單機鎖。
- GitHub 工作流程的實際 restore/save Bash 腳本已對本機 Git remote 跑過兩輪，狀態可保存／復原、第二次接續第一次提交，主分支不變，.env 未進入狀態分支。
- 對 Travelpayouts 官方公開城市目錄做過真實唯讀請求：回傳 9,653 個城市；TPE/KHH/RMQ 國別為 TW，TYO 為 JP，MAD 為 ES。這只是目錄連線驗證，不是票價查詢驗證。

尚未完成：

- 使用者自己的 TRAVELPAYOUTS_TOKEN 尚未就緒，未執行已授權的真實票價查詢。
- 使用者自己的 DISCORD_WEBHOOK_URL 尚未就緒，未發送真實 Discord 訊息。
- 尚未選定並部署使用者自己的 GitHub repository，未啟用雲端排程；也未註冊 Windows 排程工作。

上述三項不能以離線測試取代。下一步是依 README 在本機 .env 填入兩項設定，再依序執行 check、preview、test-discord、daily，最後部署並驗證排程。
