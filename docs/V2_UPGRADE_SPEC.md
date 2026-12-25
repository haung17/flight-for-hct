# `flight-for-hct` V2 重構與功能升級規格書（供 Claude Code 執行）

這份規格書整理了 `haung17/flight-for-hct` 的三階段重構與升級需求，涵蓋架構整理、雙軌「破紀錄新低價」警報、SerpAPI 混合配額、台灣連假與時段決策標籤，以及零相依前端儀表板與公開站升級。

> **實作差異（2026-12-24）**：`site_template.html` 沒有任何程式引用，已刪除；下文提到它的需求都實作在 `dashboard_template.html`，RSS 連結由 `public_site.py` 加入。插隊另加每日上限 `jump_daily_limit` 與休息天數 `jump_recheck_days`（休息中的路線要再便宜至少 `jump_min_drop_twd` 才能插隊），核心城市另加 `core_recheck_days`（查核通過後休幾天）與 `core_retry_days`（沒通過休幾天，並先換日期）；「疑似破紀錄」標示改為低於舊紀錄至少 `min_record_drop_twd`，`1.05` 只用於排隊。核心城市與常規輪替都改為最久沒查的城市先查，不再照清單順序或讓各國輪流。

## 全域約束與工程原則（執行前必讀）

在所有階段的開發與重構中，請嚴格遵守以下既有架構原則：

1. **零第三方 Python 相依**：核心 Python 程式僅使用 Python 3.12 標準函式庫，禁止新增 `pip` 套件。
2. **嚴格區分「已驗證含托運」與「快取參考價」**：`verified_baseline.json`（SerpAPI 含免費托運驗證結果）與 `price_history.py`（Travelpayouts 快取觀測紀錄）的資料與判斷邏輯必須保持獨立，不可混算。
3. **額度與防併發保護不可削弱**：維持 `verification_budget.json` 保守計數（`month_limit: 240`、`day_limit: 8`、`run_limit: 3`）、先查免費 Account API，以及 `.run.lock` 單機鎖定機制。
4. **前端維持離線可用與嚴格 CSP**：`dashboard_template.html` 與 `site_template.html` 不得引入外部 CDN、字體或 JS 套件；所有圖表與視覺元件必須以純 inline SVG 與原生 CSS/JS 實作。
5. **公開站白名單原則**：`public_site.py` 的 `QUOTE_FIELDS` 僅允許匯出扁平、非巢狀、有限數值或純字串的公開票價與標籤欄位，不可外洩任何個人設定或狀態路徑。
6. **每階段獨立驗證**：每完成一個 Phase，必須執行既有與新增的 Python 單元測試（及對應的 Playwright E2E 測試）並確認全數通過，再進入下一個 Phase。

## 給 Claude Code 的執行指令範例

將本檔案存為 `docs/V2_UPGRADE_SPEC.md` 後，可直接對 Claude Code 下達：

```text
請先閱讀 docs/V2_UPGRADE_SPEC.md 以及目前專案相關檔案，依照 Phase 1 → Phase 2 → Phase 3 的順序逐步實作。每個 Phase 完成後請補齊單元測試（Phase 3 含 Playwright E2E），執行測試確認全部通過並回報變更摘要，再繼續下一個 Phase。
```

## Phase 1：架構重構、雙軌破紀錄新低警報與 SerpAPI 混合配額

### 1.1 單一資料來源重構（區域與輪替群組）
- **問題現況**：`config.json` 定義了 10 個 `regions`，而 `destination_search.py` 的 `validate_catalog()` 硬性檢查 `destinations.json` 的 `GROUPS` 必須等於 `['JP', 'KR', 'MY', 'TH', 'VN', 'OTHER']` 6 個群組，兩套分類容易不同步。
- **改動要求**：
  - 在 `destinations.json` 或 `config.json` 中建立單一權威設定（Single Source of Truth），由設定檔定義輪替群組清單與順序，移除 `destination_search.py` 中寫死的 6 群組常數檢查。
  - `validate_catalog()` 改為驗證「設定檔定義的群組非空、每個城市所屬群組皆存在、機場代碼格式合法且不重複」。
  - 調整長程航線天數：在 `config.json` 中將所有 `long_haul: true` 區域（北美、歐洲、中東、澳紐）的預設 `trip_days` 從 `[3, 14]` 改為 `[7, 21]`。
  - 預留出發地分層結構：在 `config.json` 支援區分 `origins`（預設 `["TPE", "RMQ"]`，相容舊欄位）與可選的 `cache_only_origins`（預設 `[]`，未來若加入 `KHH`/`TSA` 僅做快取看板而不消耗 SerpAPI 額度）。

### 1.2 雙軌「破紀錄新低價（All-Time Low）」比對機制
以系統歷史抓到的最低價作為動態基準，取代手動維護目標價。

- **資料結構（`price_history.py` 與 `verified_baseline.json`）**：
  - 以 `(origin, destination)` 為鍵，各自維護：
    - `verified_all_time_low`：記錄歷史上通過 SerpAPI 含托運驗證的最低總價（含 `price_twd`、`observed_at`、`depart_date`、`return_date`、`airline`）。
    - `cache_all_time_low`：記錄 Travelpayouts 快取觀測到的歷史最低總價（含 `price_twd`、`observed_at`、`depart_date`、`return_date`）。
- **觸發與防洗版規則（`flight_watch.py`）**：
  - **冷啟動保護**：若該 `(origin, destination)` 尚無歷史紀錄，首次觀測僅寫入作為初始低點，**不觸發**破紀錄警報。
  - **防匯率微幅抖動**：在 `config.json` 的 `ranking` 新增 `min_record_drop_twd`（預設 `100`）。僅當 `new_price <= old_record - min_record_drop_twd` 時，才認定為有效破紀錄新低。
  - **去重覆寫規則**：沿用 `dedupe_days: 5`，但在去重期間內若同一航線**再次打破最新紀錄**（且再降達 `min_record_drop_twd`），仍允許立即推播。
  - **已驗證破紀錄通知（`discord_notify.py`）**：為 `is_new_record: true` 的已驗證行程新增專屬標記與區塊（例如 `🏆 破紀錄新低`），明確列出「原最低紀錄 `NT$X` → 本次新低 `NT$Y`（再省 `NT$Z`）」。

### 1.3 SerpAPI 混合配額與異常低價插隊（`serpapi_provider.py`、`destination_search.py`）
- **問題現況**：免費額度（日 8 次、單次 3 次）純靠 6 群組輪替時，容易稀釋熱門航線的歷史樣本數，也無法第一時間驗證突發破盤價。
- **改動要求**：
  - 在 `config.json` 的 `verification` 新增可設定參數：
    - `core_destinations`：固定優先照顧的核心城市清單（可設預設熱門城市或空陣列由使用者自訂）。
    - `record_jump_threshold_ratio`：預設 `1.05`（當 Travelpayouts 快取價格 `<= cache_all_time_low * 1.05` 時視為疑似破紀錄候選）。
  - 每次排程挑選 SerpAPI 驗證候選（受 `run_limit` 與 `day_limit` 嚴格上限約束）時，依下列優先序分配：
    1. **優先 1（異常插隊）**：快取中符合疑似破紀錄條件（且當日尚未驗證過）的候選票。
    2. **優先 2（核心固定）**：`core_destinations` 中尚未在近期驗證的候選，確保核心航線能穩定累積 `min_history_days >= 3` 的基準線。
    3. **優先 3（常規輪替）**：剩餘額度依原有「國家 → 城市 → 出發機場」輪替計畫填滿。
  - 若某候選觸發疑似破紀錄但當日 SerpAPI 額度已滿，在資料標記 `suspected_record_low: true`，供手動比價清單與看板高亮提示「⚡ 疑似破紀錄（待確認托運）」。

### Phase 1 驗收標準
- `destination_search.py` 不再寫死 6 群組；修改 `destinations.json` 群組後測試仍通過。
- 新增單元測試覆蓋：冷啟動不誤報、差額 `< min_record_drop_twd` 不誤報、破紀錄觸發特別通知與再破紀錄覆寫去重、SerpAPI 額度優先序（異常插隊 > 核心固定 > 輪替）且絕不超過 `run_limit`/`day_limit`。

## Phase 2：決策標籤（台灣連假請假天數 ＋ 航班時間帶）

### 2.1 整合 `holidays.json` 計算請假 CP 值
- 新增共用日期／假期計算模組（或整合於 `flight_watch.py` 輔助模組），讀取 `holidays.json`：
  - 針對每組 `(depart_date, return_date)` 計算：
    - `total_days`：行程總天數（含首尾）。
    - `leave_days`：去回期間（含首尾）落在週一至週五且非 `holidays.json` 國定假日／補假的工作日數（若 `holidays.json` 包含補班日欄位亦一併正確納入）。
    - `holiday_days`：涵蓋的週末與國定假日總天數。
    - `holiday_names`：涵蓋到的連假名稱清單（如無則為空陣列）。
  - 依規則產生精簡標籤 `trip_tags`：
    - 涵蓋任一國定假日／連假 → `連假可飛`
    - `leave_days <= 2` 且 `total_days >= 4` → `請假≤2天`
    - `leave_days == 0` 且 `total_days <= 4` → `週末快閃`
- **日期邊界降級**：若航班日期超出 `holidays.json` 收錄年份範圍，不應報錯；僅依週末計算並標記 `holiday_data_available: false`（不掛 `連假可飛` 標籤）。

### 2.2 航班時間帶標籤
- 針對具備去回起降時間的行程（SerpAPI 驗證結果與含時間欄位的快取結果），自動分類並加上 `time_band_tags`：
  - `早去晚回`：去程起飛時間 `06:00–11:59` 且回程起飛時間 `16:00–22:59`。
  - `紅眼班機`：去程或回程起飛時間落在 `23:00–05:59`。
  - 若來源資料不含明確起飛時間，保持 `time_band_tags: []`，不猜測也不報錯。
- 將 `leave_days`、`trip_tags` 與 `time_band_tags` 整合至 Discord 推播卡片與 `manual_review.py` 手動比價清單。

### Phase 2 驗收標準
- 新增單元測試覆蓋：橫跨國定連假、一般週五去週日回、補班日（若有）、跨年無假日資料降級、以及早去晚回／紅眼／無時間資料的標籤判斷。

## Phase 3：儀表板、公開靜態站與 RSS Feed 升級

### 3.1 歷史價位視覺化（零相依純 inline SVG）
- 在 `price_dashboard.py` 計算每個 `(origin, destination)` 近 90 天（若不足 90 天則取現有區間）的歷史價格統計：`hist_min_90d`、`hist_max_90d`、`hist_percentile`（0–100）與 `price_tier`（`低檔` `<= 25%`、`合理` `26%–75%`、`偏高` `> 75%`），以及精簡的近期趨勢點陣列。
- 在 `dashboard_template.html` 與 `site_template.html` 中，維持既有嚴格 CSP（`default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'`），以純 inline SVG 繪製：
  - **價位區間條（Price Meter）**：顯示當前票價落在近 90 天低高區間的位置與 `低檔／合理／偏高` 徽章。
  - **迷你趨勢線（Sparkline）**：在目的地總覽與卡片中以輕量 SVG `<polyline>` 呈現近期價格走勢（歷史樣本 `< 2` 筆時自動顯示文字狀態而非空白圖）。
  - **破紀錄徽章**：針對 `is_new_record` 顯示 `🏆 破紀錄新低`，針對 `suspected_record_low` 顯示 `⚡ 疑似破紀錄（待確認托運）`。

### 3.2 篩選體驗與 URL Query String 雙向同步
- 在篩選控制列新增快捷切換：
  - 決策標籤篩選（全部 / `連假可飛` / `請假≤2天` / `週末快閃` / `早去晚回` / `排除紅眼` / `破紀錄`）。
  - 價格區間或排序選項（依價格、依請假天數、依近 90 天低檔程度）。
- 實作 **URL Query String 同步**（透過 `URLSearchParams` 與 `history.replaceState`）：
  - 載入頁面時讀取 `?origin=RMQ&region=JP&tag=連假可飛&q=...&sort=...` 自動套用篩選。
  - 切換篩選或點「清除條件」時即時更新網址，方便收藏與分享。

### 3.3 公開站白名單擴充與靜態 RSS Feed（`public_site.py`）
- 擴充 `public_site.py` 的 `QUOTE_FIELDS` 白名單，納入純公開的扁平欄位（如 `leave_days`、`trip_tags_text`、`time_band_text`、`price_tier`、`hist_min_90d`、`hist_max_90d`、`is_new_record`、`suspected_record_low`），並維持既有的非巢狀與有限數值安全驗證。
- 在公開站匯出流程新增靜態 **RSS 2.0（`deals.xml`）** 產生器（使用 Python 標準庫 `xml.etree.ElementTree`）：
  - 收錄最新已驗證降價與破紀錄新低行程，每筆含標題、出發／目的地、日期、含托運總價、請假天數與查詢連結。
  - 輸出至靜態站輸出目錄，並在 `site_template.html` 的 `<head>` 加上 `<link rel="alternate" type="application/rss+xml" href="deals.xml">`。

### Phase 3 驗收標準
- 執行所有 Python 單元測試（含 `test_price_history.py`、`test_public_site.py`、`test_dashboard_delivery.py` 等）全數通過。
- 更新並執行 `npm run test:e2e`（Playwright 桌面與行動版 `900px` / `360px` 響應式測試），驗證：
  - SVG 價位區間條與新篩選標籤在桌面表格與手機卡片皆無破版或文字截斷。
  - URL Query String 載入與重設行為正確。
  - `deals.xml` 為合法 XML 且不含任何非白名單私密欄位。

## 實作順序與交付建議

| 順序 | 階段 | 建議驗證指令 |
| :--- | :--- | :--- |
| 1 | Phase 1（重構設定 ＋ 雙軌破紀錄 ＋ 混合配額） | `python -m unittest discover -s tests` |
| 2 | Phase 2（連假請假天數 ＋ 航班時段標籤） | `python -m unittest discover -s tests` |
| 3 | Phase 3（SVG 價位條 ＋ URL 同步 ＋ RSS ＋ RWD 測試） | `python -m unittest discover -s tests` 與 `npm run test:e2e` |
