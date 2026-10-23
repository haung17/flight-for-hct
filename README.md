# 台灣來回低價機票 → Discord

依你的選擇，優先改造 [jinchanchai8-collab/flight-watch](https://github.com/jinchanchai8-collab/flight-watch)。保留原專案的目的地設定、歷史觀測、航線排名與行程篩選思路，改成 Discord Incoming Webhook，修正資料判讀與送達紀錄。來源版本見 [UPSTREAM.md](UPSTREAM.md)；舊版操作說明保留於 README.upstream.md，**本版請以這份 README 為準**。

## 預設行為

- 桃園／台北 TPE、高雄 KHH、台中 RMQ 出發；城市與實際機場資訊分開，沒有機場欄位時會標示待確認。松山可在 origins 加 TSA。
- 7–180 天後出發，去程起飛到回程起飛含首尾 3–14 天；雙向直飛、單人經濟艙來回，新台幣參考價。
- 不限定國家；可辨識國別的國際目的地均可參加。城市目錄更新失敗時退回已知目的地並標示資料不完整。
- 每天台北時間約 08:17 一份摘要；每兩小時檢查一次降價。首次即有低價觀察，不需要等歷史累積。
- 至少三個不同觀測日，與相同日期、來源可辨識的航空公司／去程班次、機場、轉機、艙等、市場和幣別相比，下降至少 10% 且 NT$500 才推降價快報。來源沒有完整回程班次，所以這是相同可辨識條件的比較，不能保證兩次觀測是完全相同票種；缺航空公司、去程班次或機場資訊時只做觀察。
- 同一行程五天內不重複通知；若相對上次通知價又降 10% 且 NT$500 可再次通知。日報與快報分開記錄。當天日報送達後不重送。
- 不把快取消失稱作真錯價；不把估算行李或單人價乘二當成可訂總價。

**來源是 Aviasales 使用者搜尋快取，並非即時報價、完整航班庫或保證全市場最低價。** 缺少回程／轉機資訊、國內線、不符日期天數、無效價格或幣別不符均排除。滿頁會繼續翻頁，到上限會警告截斷。實際行李、付款總額和可售席位請到訂票頁確認。

若 API 有 found_at，排除超過 48 小時的觀測；未提供時，若搜尋連結有 search_date，排除超過兩個台北日曆日的項目，並明示它只有日期精度。兩者都沒有時標示時間未知，不將本次查詢時間冒充報價時間。真實預覽發現連結可能比端點說明的快取時效更舊，因此程式會另外檢查。

## Windows 開始使用

本機已驗證可執行的 Python 3.12 可由 Run.ps1 自動尋找；程式只用標準函式庫，不需 pip 或 venv。PowerShell 5.1 可用；若公司政策封鎖 .ps1，不要更改公司政策，直接呼叫可用的 python.exe 與同樣參數即可。

在這個 flight-watch 資料夾執行：

```powershell
.\Run.ps1 -Mode demo       # 假資料預覽，不連網、不推播
.\Run.ps1 -Mode tests      # 核心測試，不使用真實憑證
.\Run.ps1 -Mode check      # 僅顯示設定是否存在，不顯示秘密
```

### 取得兩項憑證

1. 註冊 [Travelpayouts](https://www.travelpayouts.com/)，到 Profile 的 API token 區域取得 Data API Token。[官方存取說明](https://support.travelpayouts.com/hc/en-us/articles/203956083-Requirements-for-Aviasales-data-API-access)。這不是需要額外申請的即時 Search API。
2. 在 Discord **目標伺服器的文字頻道** → 編輯頻道 → 整合 → Webhooks → 建立 Webhook → 複製 URL。這是推送到頻道，並非個人私訊；不需要 Discord Bot Token。若你沒有管理 Webhook 的權限，需由該伺服器管理者建立。
3. 本機已有 `.env` 時直接編輯它；只有檔案不存在時才把 `.env.example` 複製成 `.env`。請填寫 `.env`，不要把密鑰填進會提交的 `.env.example`。**不要把真實值貼到聊天、README 或 GitHub 提交**：

```dotenv
TRAVELPAYOUTS_TOKEN=你的token
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/你的ID/你的密鑰
```

環境變數優先於 .env。`.env` 已被 .gitignore 排除。Webhook 是可發訊息的秘密，請妥善保管。

### 實際驗證順序

```powershell
.\Run.ps1 -Mode check         # 兩項 configured 都應為 true
.\Run.ps1 -Mode preview       # 真實查價，但不推播、不改歷史或已通知紀錄
.\Run.ps1 -Mode test-discord  # 發一則連線測試，等 Discord 回傳訊息 ID
.\Run.ps1 -Mode daily         # 真實日報；確認送達後才記錄已通知
.\Run.ps1 -Mode alert         # 無新的明顯降價時保持安靜，仍累積觀測
```

不要把 demo 當成真實票價或已發送證據。CLI exit code：0 成功／無新通知；1 來源不完整、發送失敗或設定錯誤；check 的 2 表示憑證尚未齊全。

## 調整搜尋條件

修改 config.json 後下次執行生效。

| 設定 | 用途 |
| --- | --- |
| origins | TPE、TSA、KHH、RMQ；只留你願意搭車前往的機場／城市 |
| min_days_ahead / max_days_ahead | 最早／最晚出發天數；預設 7 / 180 |
| regions.*.trip_days | 各地區含首尾天數；預設 [3,14]，長程可改 [7,21] |
| destinations | [] 為所有可辨識國際目的地；例如 ["TYO","OSA","SEL"] 限定城市 |
| max_price | 單人來回上限；null 為不限制 |
| budgets | 目的地上限，例如 {"TYO":8000,"SEL":6000}，優先於全域上限 |
| max_transfers | 0 雙向直飛；1 或 2 允許各方向相應轉機次數；未知仍排除 |
| market | 預設空白沿用 API 市場；不同市場價格不可混比 |
| departure_from / departure_to | 可選 YYYY-MM-DD，限出去日期範圍 |
| excluded_departure_dates / excluded_return_dates | 可選日期清單，排除不方便的出發或回程日 |
| ranking | 通知筆數、最低降幅、最低節省金額、最低歷史觀測天數 |
| page_limit / max_pages | 每個出發點每月份的分頁預算，避免無界請求 |

目前只啟用經濟艙來回；one_way 必須為 false，currency 必須為 twd。沒有假日／班表資料時不估算請假天數。旅程天數以回程起飛日計算，不包含跨時區後返台抵達時間；跨夜或換日線行程請檢查訂票頁。

## 免開電腦的 GitHub Actions 排程

把 **flight-watch 資料夾內的內容**放到你自己的 repository 根目錄（含 `.github`）。建議用私有 repository 保存個人搜尋紀錄；先確認上游授權，勿直接對外發布改作。

1. 新增 repository Secrets：`TRAVELPAYOUTS_TOKEN`、`DISCORD_WEBHOOK_URL`。不要把本機 .env 上傳。
2. Actions →「Taiwan round-trip fares to Discord」→ Run workflow，先選 preview，再選 test-discord，最後 daily。
3. 確認執行成功、Discord 接收，且 `flight-state` 狀態分支已建立。它只保存 data/，不覆寫主分支程式。
4. 保持工作流程位於預設分支，之後每兩小時約第 17 分執行。08 點時段送日報，其餘時段只送新降價或新的故障／恢復狀態。

同一 repository 的工作流程序列執行，避免兩次同時發相同通知。GitHub 排程可能延遲／漏跑，不保證準點；公開 repository 長期無活動也可能停用排程。免費額度與費用依你的帳號方案和執行量，沒有宣稱永久零成本。

## 資料、故障與隱私

- data/baseline.json：最近 30 天、每天最後一次掃描中相同可辨識條件的價格中位數。資料變少不代表沒有其他更便宜機票。
- data/seen.json：每批送達後立即保存的通知紀錄；失敗批次保留待重試。
- data/state.json：當日日報與來源故障通知狀態。
- data/last_run.json：抓取筆數、截斷與錯誤、已確認發送筆數。沒有 Token 或 Webhook。
- data/cities.json：官方城市／國別目錄快取。
- `.run.lock`：單機執行鎖。若程式異常中止留下檔案，先確認沒有 Python 程式正在執行，才手動刪除。狀態 JSON 損壞會停止並保留原檔，不默默重置。

Discord 429 依 retry_after 有限重試；Webhook 失效不無限嘗試。送出後網路逾時可能「已收到但沒有確認」，程式不會立即盲目重送；跨系統無法保證嚴格只送一次。送達後保存狀態失敗時，執行會失敗並保留錯誤，請先處理狀態再重跑。

來源抓取失敗／部分成功／真的無符合條件資料分別顯示。當日相同來源故障不重複發快報；恢復會通知。Discord 本身失敗則查看執行紀錄與 Actions 失敗狀態。

## 目前交付邊界

本使用者版本已部署至私有 repository [haung17/flight-for-hct](https://github.com/haung17/flight-for-hct)，完成真實查價、第一份 10 筆日報與雲端 Discord 測試；37 項自動測試及正式雲端 auto 已成功。詳見 [真實驗證紀錄](docs/LIVE_VERIFICATION.md)。

日常請使用 GitHub Actions；本機保留獨立狀態，避免同時啟動本機與雲端例行掃描而各自通知。後續修改 GitHub main 分支的 config.json，下次排程便會採用新條件。若複製到另一個 repository，仍須自行設定 Secrets 並驗證，不能沿用這份部署完成聲明。
