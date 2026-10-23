# 含托運、已核對票源的來回票：選定設計

2026-10-23 使用者指定出發機場僅 TPE、RMQ；每位成人去回程至少一件托運，重量依票規；所有推播需有票價與行李查核依據。使用者已選擇先使用 SerpAPI 免費額度，另行設定 API Key。

## Diagram

```mermaid
flowchart LR
    A[Travelpayouts 候選價] --> B[精確機場與日期篩選]
    B --> C[候選優先順序與用量控管]
    C --> D[SerpAPI Google Flights 搜尋]
    D --> E[選定去回程與訂票選項]
    E --> F[票價及托運證據驗證]
    F -->|合格| G[合格票歷史與去重]
    G --> H[Discord]
    F -->|未知或不合格| I[查核紀錄，不推票]
```

## Module Table

| Module | Responsibility | Depends on | Does NOT do |
| --- | --- | --- | --- |
| flight_watch.py | 候選搜尋、排程協調、通知與歷史整合 | verification、serpapi_provider、runtime、discord_notify | 不從航空公司名稱猜行李，不以候選價當已核對價 |
| verification.py | 來源、時效、精確航班、含稅報價、去回程托運證據的規則 | 標準函式庫 | 不連網、不發通知、不信任任意 verified=true |
| serpapi_provider.py | 依公開 API 契約查 Google Flights 與訂票選項、標準化原始證據、控管免費額度 | runtime、verification | 不聲稱已登入 OTA 或完成付款，不使用未文件化網站內部 API |
| runtime.py | HTTP、受限設定、原子保存、執行鎖 | 標準函式庫 | 不列印密鑰或供應商錯誤原文 |
| discord_notify.py | 只接收已經通過驗證的呈現內容、確認送達 | runtime | 不推斷行李、不替代驗證 |

## Decision Log

| Decision | Alternatives considered | Why this one |
| --- | --- | --- |
| 精確機場 TPE、RMQ | 台北城市包含 TSA、高雄 | 使用者明確指定；未知實際機場不得通過 |
| 候選搜尋後獨立驗證 | 直接推快取、由航空公司一般行李政策推論 | 快取缺完整票種與行李，無法證明指定票包含托運 |
| Google Flights via SerpAPI | Skyscanner 官方 API、Trip.com 聯盟連結、Duffel/Amadeus | 使用者選定免費 SerpAPI；Skyscanner 行李欄位目前不具功能，聯盟連結本身不是票規證據 |
| 僅明確包含托運才合格 | 未知則估行李費、看到可加購就當已包含 | 使用者要求每人雙向至少一件，未計價附加項不能補成合格 |
| 逐個實際訂票選項驗證 | 全頁共同提示套用至所有票種 | 同一行程可能有不同票種與售票商；免費托運文字必須屬於選定報價 |
| 有限免費用量 | 無上限查詢、自動付費加值 | 免費 250 次／月，預留額度；先使用每月 240、每天 8、每次執行 3 次的上限，且核對帳號剩餘額度。實際次數依訂票查詢鏈而異，未查核的候選明示未覆蓋 |
| 新的已核對歷史命名空間 | 延用舊版未含行李的價格基準 | 未知行李的快取價不可與含托運的已核對報價混比 |
| 持續觀測與探索並行 | 對全部候選只做一次輪流抽查 | 每個出發機場保留一組最低已核對價行程，優先重查既有班次累積可比較歷史；其餘額度輪替探索。免費額度不夠支撐無限候選反覆查價 |
| 08 點與 20 點各一組 | 半夜與每次候選搜尋都查價 | 每個例行時段最多 3 次搜尋，避免每日額度在日報前耗盡；其他兩小時排程仍找候選，不呼叫 SerpAPI |

## 查核證據與完成條件

每筆合格票須記錄：Google Flights（透過第三方 SerpAPI）查詢 ID／時間、選定的去回程航班與機場、成人數、幣別與報價、實際售票商、該訂票選項的免費托運原文及其適用範圍、可用的訂票／搜尋連結。只含手提、托運加價、單向有行李、航班日期不符、報價時間太舊、資料解析不完整均不能推票。

「Google Flights 訂票報價已核對」不等於「直接查過 Trip.com 付款頁」。如果 Trip.com 只在 Google 列為售票商，必須這樣註明；沒有獨立查核 Skyscanner 或其他來源，不得顯示成已交叉驗證。價格、庫存和最終付款條件仍可能在查核後變動。

新架構需完成來源契約測試、行李正反案例、機場與日期精確比對、用量／失敗／重跑保存、舊歷史隔離及真實 SerpAPI 查詢，最後部署至原私有 repository 並驗證 Actions。只實作攔截而沒有可用的真實驗證來源，不算整體完成。

依據：[SerpAPI 訂票選項](https://serpapi.com/google-flights-booking-options)、[SerpAPI 用量方案](https://serpapi.com/pricing)、[Skyscanner 行李欄位限制](https://developers.skyscanner.net/api/flights-live-pricing)、[Trip.com 聯盟連結用途](https://www.trip.com/partners/help/faq/tools)。

## Non-goals

- 不自動購票、付款或建立訂位。
- 不繞過 CAPTCHA、登入、付費牆或存取限制。
- 不推未驗證票湊滿每日數量，不保證覆蓋所有國家／平台與全市場最低價。
- 不自動訂閱付費方案或超出免費額度。
