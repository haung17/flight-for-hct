# 台灣來回低價機票 → Discord

依你的選擇，優先改造 [jinchanchai8-collab/flight-watch](https://github.com/jinchanchai8-collab/flight-watch)。保留原專案的目的地設定、歷史觀測、航線排名與行程篩選思路，改成 Discord Incoming Webhook，修正資料判讀與送達紀錄。來源版本見 [UPSTREAM.md](UPSTREAM.md)；舊版操作說明保留於 README.upstream.md，**本版請以這份 README 為準**。

## 預設行為

- 僅桃園 TPE、台中 RMQ 出發；已驗證票必須核對實際去回機場。另附的手動比價候選會明列尚未確認的機場與行李。
- 7–180 天後出發，去程起飛到回程起飛含首尾 3–14 天；雙向直飛、單人經濟艙來回，新台幣報價；每人雙向至少一件已含於報價的托運，重量依票規。
- 不限定國家；可辨識國別的國際目的地均可參加。城市目錄更新失敗時退回已知目的地並標示資料不完整。
- 每天台北時間約 08:17、10:17、12:17、20:17 搜尋候選；10:17 與 20:17 各核對一組來回及行李，有新合格票就推播。兩個時段分開去重，晚間也能推新低價觀察。
- 至少三個不同觀測日，與相同去回日期、雙向班次、機場、艙等、售票商、票種及行李條款相比，下降至少 10% 且 NT$500 才推降價快報。舊版未核對行李的歷史已隔離，不混比。
- 同一行程五天內不重複通知；若相對上次通知價又降 10% 且 NT$500 可再次通知。日報與快報分開記錄。當天日報送達後不重送。
- 不把快取消失稱作真錯價；不把估算行李或單人價乘二當成可訂總價。
- 查核額度依「疑似破紀錄 → 核心城市 → 其他城市」分配。核心城市和其他城市都是最久沒查的先查，從沒查過的最優先；同樣久時，核心城市照 `core_destinations` 的順序，其他城市照 `destinations.json` 的 `groups` 順序輪流。既有追蹤僅在輪到該城市時優先，避免香港或最低價地區佔住額度。
- **先查傳統航空**：每一層都先查 `baggage_rules.json` 名單上的航空，插隊時也只跟名單航空自己的最低價比，並先查觸發插隊的那家航空。名單只決定先查誰，不當成證據：訂票選項要明寫含托運才算通過，名單外的航空之後照樣輪到。
- 目前明確規劃 32 個城市、36 個機場；指定城市沒有快取也排入無票價的查詢計畫。計畫不能當成可售票，必須取得並通過來源／托運查核才可推播。

**已驗證含托運票價**來自 Google Flights 訂票選項，透過第三方 SerpAPI 查核。必須核對雙向實際機場、日期、班次、單人 TWD 來回總價與該選項明列的免費托運。只含手提、需加購、未知行李、拆票、去回程不同航空或資料不完整均排除，不以航空公司名稱猜測。

**手動比價清單**使用 Travelpayouts／Aviasales 快取候選，每個有資料的城市列出本輪最便宜的三組不同去回日期。東京等城市的機場合併，同一日期組合只留最低參考價；不足三組會明列實際筆數。顯示出發機場、航空公司、來源起飛時間（未提供就註明）、單人來回參考價、快取觀測時間及 Google Flights／Skyscanner 查詢連結。每張卡均標示「雙向托運未確認」，不算作已驗證票或降價證據；連結不保證重現快取價。

10:17／20:17 日報即使沒有含托運合格票，仍附這份候選清單。不想耗用 SerpAPI 時，在 Actions → Run workflow 選 **manual-review** 可立即重新取得候選並推播；它不佔用當天的含托運驗證時段。完整清單會顯示在該次 Actions **Summary**，並保存於私有 `flight-state` 分支的 `data/manual_review.md` 與 `data/manual_review.json`。

每則票價顯示賣家、票種（來源有提供時）、行李原文、查核時間及 Google 行程連結。沒有直接進入賣家結帳，也沒有獨立查核 Trip.com／Skyscanner 的全部票庫；即使 Google 列出 Trip.com 賣家，也只代表 Google 訂票資料中的該選項。價格及庫存仍會變動，不保證全市場最低價。來源差異與查核規則見 [設計](docs/VERIFIED_BAGGAGE_DESIGN.md)。

## 互動表格與目的地歷史

日報及 manual-review 現在另附 **flight-prices.html**：在 Discord 下載後用瀏覽器開啟，可搜尋目的地、篩選桃園／台中、依價格或低於歷史的差額排序。檢視分為「目的地總覽」「各地三組日期」「歷史最低紀錄」。每輪都會附新版快照；GitHub Actions Summary 也有直接可讀的比較表。

最低紀錄按「出發機場 → 目的地城市」保存，顯示本輪最低、先前最低、價差、狀態與旅行日期。第一次只標首次紀錄；低於先前觀測才標創新低。這是跨日期／航空的快取價，不等於同一含托運票種降價。每日最低保留最近 365 天，累計最低持續保存；某次沒有候選也不抹除歷史。首次部署匯入上一輪實際保存的選項，不補造過去價格。

持久資料在私有 `flight-state` 分支的 `data/destination_history.json`，表格為 `data/flight-prices.html`；與原有 `verified_baseline.json` 含托運歷史分開。詳細規則見 [視覺化與歷史設計](docs/PRICE_DASHBOARD.md)。

## V2：破紀錄、決策標籤與 RSS

- **兩條紀錄互不混算**：`verified_baseline.json` 的 `verified_all_time_low` 是含托運查核價；快取最低價沿用 `destination_history.json` 的 `best`，不另存第二份。鍵都是「出發機場|城市」。
- **🏆 破紀錄新低**：查核價比舊紀錄低至少 `ranking.min_record_drop_twd`。首次觀測只建檔；Discord 確認送達後才更新紀錄，送失敗下次會重報。
- **⚡ 疑似破紀錄（待確認托運）**：快取價比「今天以前」的最低價低至少同一金額，且該航線今天尚未查核。
- **額度參數**（`verification`）：`record_jump_threshold_ratio` 決定誰能插隊；`jump_daily_limit` 限制每日插隊組數；`jump_recheck_days` 天內查過的路線不再插隊，除非比這段期間每次查核時的最低價都再便宜至少 `jump_min_drop_twd`（名單航空只跟名單航空的票比；那幾次查核都沒記到可比的價格時，照平常的插隊門檻；當天查過的一律不再插隊；查核中斷、沒拿到結果的不算查過，隔天可再插隊）；`core_destinations` 是核心城市：查核通過後休 `core_recheck_days` 天；沒通過只休 `core_retry_days` 天，並先換沒試過的日期（同城的不同機場算同一組；有快取價的日期都試過時，改試沒有快取價的日期）。休完的城市裡最久沒查的先查，一直沒通過的城市才不會佔掉其他核心城市的機會。只計算目前追蹤的出發機場。`[]` 可停用核心層。
- **標籤**：請假天數依 `holidays.json` 計算；補班日填 `makeup_workdays`。超出收錄年份只算週末，並標示未含國定假日資料。沒有起飛時刻就不給時段標籤。
- **價位區間**：近 90 天每日最低價的低點到高點，位置 ≤25% 低檔、≤75% 合理、其餘偏高；少於兩個觀測日不判斷。
- **含來回托運（首頁）**：清單和最上方三個數字只算「已查核」，也就是 SerpAPI 逐票核對、訂票選項寫明去回都含托運的總價；最低價只看近 7 天的查核，沒有就寫沒有。
- **未驗證（依航空公司規定推估）**：Travelpayouts 快取價，只收 `baggage_rules.json` 裡官網載明最便宜經濟艙也含托運的航空。沒有核對過那張票，所以自成一區並標「未驗證」，不進標題數字、不跟已查核的票一起排序，也不進 Discord 通知。歷史存於 `bag_history.json`。新增航空前必須先查官方票種表，只要有任何經濟艙票種不含托運就不能列入。
- **已查核的票**：存於 `verified_baseline.json` 的 `verified_fares`。每次查核通過就更新，再查發現沒有托運就移除；超過 3 天的查核會提醒價格可能已變。
- **含托運比價**：`?view=compare` 依路線列出未出發日期的最低含托運價、歷史最低價，以及貴多少；推估的快取價（近 30 天內看到的）同樣另列一區。每次查核通過都會累積到 `verified_baseline.json` 的 `verified_checks`（上限 2000 筆，已出發的也保留）；第一次執行由 `verified_checks_seed.json` 補回過去的 25 筆。
- **圖表總覽**：`?view=charts` 顯示所有累計航線的價格範圍、每日觀測數，以及已查核含托運的票（分開畫）。
- **推播網站連結**：每次日報的附件訊息都附線上版連結；單獨推播用 `--mode share-site`，只讀已保存的報表，不查價。
- **指定日期查詢**：來源的每月查詢對每組去回日期只回最便宜的一張票，同日期較貴的航空（例如傳統航空）看不到。所以先逐城市逐月查出有哪些日期，再用確切的去回日期各查一次，取得所有航空。一輪約 350 次請求，間隔至少 0.15 秒（官方上限每分鐘 600 次），平常約 50 秒；來源變慢時最多等 15 分鐘。
- **查詢失敗的處理**：單次失敗只影響那個城市的那個月，或那組日期的較貴航空，並記在 Actions Summary。每月查詢掉超過 10%、指定日期查詢掉超過 30%，或完全沒有回應，就標示本輪來源不完整（歷史、額度與查核結果照常存檔並推播，另發失敗通知；網站用的比價快照保留上一份完整的）；查詢不到 10 筆時容許掉 1 筆。
- **排除國家**：`excluded_countries` 排除不想去的國家，歷史仍保留。
- **網址可分享**：`origin`、`region`、`tag`、`q`、`status`、`sort`、`view`。`deals.xml` 只收近 14 天已查核的降價與破紀錄，可能是空的。

## 多目的地與查價時間依據

`destinations.json` 是明確城市與機場目錄：日本 17 城市（含東京成田／羽田、大阪關西／神戶、沖繩那霸、北海道札幌／函館、福岡、名古屋、仙台及其他既有航點），韓國首爾仁川／金浦、釜山、濟州、大邱，馬來西亞吉隆坡／檳城／亞庇，泰國曼谷兩機場／清邁／普吉，越南河內／胡志明／峴港／芽莊／富國島。其他可辨識國際候選繼續參與。搜尋計畫不保證各出發點都有直飛航班。

插隊與核心用剩的額度，給最久沒查的城市。插隊、核心查核、沒拿到結果的查核都算查過一次；每個出發機場分開計算，所以台中查過不算桃園查過。每天約兩組完整查核，其中最多一組給疑似破紀錄；每個城市的完整輪替會更久，無法每天全面即時查所有機票。廣泛探索也會降低同一航班的歷史樣本數；不足三個觀測日仍只標低價觀察。沒有快取的航點輪替搜尋未來日期，重新遵守起訖、排除日與行程天數；已核對行程可沿用原日期重查。

[完整論壇與官方研究](docs/DESTINATIONS_AND_SEARCH_TIMING.md)區分購買時機、起飛日期與一天的查詢時段。實務上建議提前 2–6 個月開始觀察，日韓東南亞留意出發前 1–3 個月；旺季盡早比較。10:17／20:17 的安排兼顧已公布過的促銷時間與免費額度，並無固定小時必定最低價的保證。特定促銷仍以其公布時區及開賣時間為準。

## Windows 開始使用

本機已驗證可執行的 Python 3.12 可由 Run.ps1 自動尋找；程式只用標準函式庫，不需 pip 或 venv。PowerShell 5.1 可用；若公司政策封鎖 .ps1，不要更改公司政策，直接呼叫可用的 python.exe 與同樣參數即可。

在這個 flight-watch 資料夾執行：

```powershell
.\Run.ps1 -Mode demo       # 假資料預覽，不連網、不推播
.\Run.ps1 -Mode tests      # 核心測試，不使用真實憑證
.\Run.ps1 -Mode check      # 僅顯示設定是否存在，不顯示秘密
```

### 取得三項憑證

1. 註冊 [Travelpayouts](https://www.travelpayouts.com/)，到 Profile 的 API token 區域取得 Data API Token。[官方存取說明](https://support.travelpayouts.com/hc/en-us/articles/203956083-Requirements-for-Aviasales-data-API-access)。這不是需要額外申請的即時 Search API。
2. 在 Discord **目標伺服器的文字頻道** → 編輯頻道 → 整合 → Webhooks → 建立 Webhook → 複製 URL。這是推送到頻道，並非個人私訊；不需要 Discord Bot Token。若你沒有管理 Webhook 的權限，需由該伺服器管理者建立。
3. 使用 [SerpAPI 免費方案](https://serpapi.com/pricing)，在帳號後台取得 API Key，填入 `SERPAPI_KEY`。程式先查免費 Account API，無法確認免費方案即停止；不呼叫升級或購買 API。
4. 本機已有 `.env` 時直接編輯它；只有檔案不存在時才把 `.env.example` 複製成 `.env`。請填寫 `.env`，不要把密鑰填進會提交的 `.env.example`。**不要把真實值貼到聊天、README 或 GitHub 提交**：

```dotenv
SERPAPI_KEY=你的SerpAPIKey
TRAVELPAYOUTS_TOKEN=你的token
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/你的ID/你的密鑰
```

環境變數優先於 .env。`.env` 已被 .gitignore 排除。Webhook 是可發訊息的秘密，請妥善保管。

### 實際驗證順序

```powershell
.\Run.ps1 -Mode check         # 三項 configured 都應為 true
.\Run.ps1 -Mode preview       # 真實查價，會消耗 SerpAPI 額度並保存用量／查核紀錄；不推播、不改通知歷史
.\Run.ps1 -Mode test-discord  # 發一則連線測試，等 Discord 回傳訊息 ID
.\Run.ps1 -Mode daily         # 真實日報；確認送達後才記錄已通知
.\Run.ps1 -Mode manual-review # 每城三組快取日期供手動比價，推播但不消耗 SerpAPI
.\Run.ps1 -Mode alert         # 無新的明顯降價時保持安靜，仍累積觀測
```

不要把 demo 當成真實票價或已發送證據。CLI exit code：0 成功／無新通知；1 來源不完整、發送失敗或設定錯誤；check 的 2 表示憑證尚未齊全。

## 調整搜尋條件

修改 config.json 後下次執行生效。

| 設定 | 用途 |
| --- | --- |
| origins | 僅 TPE、RMQ；以實際去回機場驗證 |
| min_days_ahead / max_days_ahead | 最早／最晚出發天數；預設 7 / 180 |
| regions.*.trip_days | 各地區含首尾天數；預設 [3,14]，長程可改 [7,21] |
| destinations | 目前限定 22 個熱門城市；[] 為所有可辨識國際目的地。不在清單的路線只是不顯示，歷史仍保留 |
| max_price | 單人來回上限；null 為不限制 |
| budgets | 目的地上限，例如 {"TYO":8000,"SEL":6000}，優先於全域上限 |
| max_transfers | 目前必須為 0：雙向直飛；未知仍排除 |
| verification | 每月最多 240、每天 8、每輪 3 次，可調低；查詢失敗也保守計數，不盲目重試 |
| schedule | candidate_hours=[8,10,12,20]、verification_hours=[10,20]；改動時須同步 workflow cron，測試會檢查兩者一致 |
| market | 候選 API 市場；最終 Google Flights 查核使用台灣市場／TWD |
| departure_from / departure_to | 可選 YYYY-MM-DD，限出去日期範圍 |
| excluded_departure_dates / excluded_return_dates | 可選日期清單，排除不方便的出發或回程日 |
| ranking | 通知筆數、最低降幅、最低節省金額、最低歷史觀測天數 |
| page_limit / max_pages | 每次查詢的分頁上限，避免無界請求 |

目前只啟用經濟艙來回；one_way 必須為 false，currency 必須為 twd。沒有假日／班表資料時不估算請假天數。旅程天數以回程起飛日計算，不包含跨時區後返台抵達時間；跨夜或換日線行程請檢查訂票頁。

## 免開電腦的 GitHub Actions 排程

把 **flight-watch 資料夾內的內容**放到你自己的 repository 根目錄（含 `.github`）。建議用私有 repository 保存個人搜尋紀錄；先確認上游授權，勿直接對外發布改作。

1. 新增 repository Secrets：`TRAVELPAYOUTS_TOKEN`、`DISCORD_WEBHOOK_URL`、`SERPAPI_KEY`。不要把本機 .env 上傳。
2. Actions →「Taiwan round-trip fares to Discord」→ Run workflow。預設 daily 會實際查價與推播；preview 會扣查詢額度但不推播，test-discord 只送連線測試。手動 auto 也會立即執行一次日報。
3. 確認執行成功、Discord 接收，且 `flight-state` 狀態分支已建立。它只保存 data/，不覆寫主分支程式。preview 也會保存用量與查核紀錄，以免額度遺失。
4. 保持工作流程位於預設分支；UTC 00:17／02:17／04:17／12:17，對應台北 08:17／10:17／12:17／20:17。08、12 點只蒐集候選，10、20 點各核對一組並提供摘要。

同一 repository 的工作流程序列執行，避免兩次同時發相同通知。GitHub 排程可能延遲／漏跑，不保證準點；公開 repository 長期無活動也可能停用排程。免費額度與費用依你的帳號方案和執行量，沒有宣稱永久零成本。

排程延遲時依 **原事件時段** 執行：10:17 的事件延至 13 點仍會查核，不會因實際啟動小時錯過而跳過。四個 cron 分開宣告，並用 Actions run 的建立時間還原原日期；跨午夜或重跑仍用原時段去重。超過 24 小時的舊排程會明確失敗，請改執行新的 daily。查價與額度以實際執行當日計算，免費上限不變。

每次執行的 **Summary → 機票監控執行結果** 會顯示原排程、實際時間、查核數、SerpAPI 次數、票價卡片數及 Discord 回執；沒有本輪紀錄時會明示，不能把舊狀態當成新成功。查價、測試或狀態保存失敗會嘗試透過 Discord 發送附執行連結的故障通知（runner 或 checkout 本身故障時可能無法通知）。[延遲排程修復與驗證](docs/SCHEDULE_RECOVERY.md)。

## 資料、故障與隱私

- data/verified_baseline.json：最近 30 天、每天最後一次掃描中相同可辨識條件的價格中位數。資料變少不代表沒有其他更便宜機票。
- data/verified_seen.json：每批送達後立即保存的通知紀錄；失敗批次保留待重試。
- data/verified_state.json：當日日報與來源故障通知狀態。
- data/bag_history.json：傳航快取價的每日最低價（365 天）與近 30 天看過的行程（每組日期只留最便宜的一家），由 `bag_history_seed.json` 起始。
- 新增狀態檔時，`daily.yml` 的還原與保存清單都要加；`tests/test_state_roundtrip.py` 會用真實的 workflow 步驟連跑四輪，漏存、漏讀或漏列都會失敗。
- data/last_run.json：本輪 run ID／attempt、原排程、抓取筆數、截斷與錯誤、已確認發送筆數及 Discord 回執。沒有 Token 或 Webhook。
- data/verification_budget.json：每個帳號額度週期與台北日曆日的保守查詢計數；preview 也保存，以免重跑繞過額度。
- data/verification_audit.json：本輪候選／查核／通過數、未通過原因、合格報價證據及輪替進度。只保存允許的欄位，排除 API Key 與賣家 POST 訂票資料。
- data/candidate_coverage.json：候選蒐集時段的各群組／城市／路線計畫數；沒有快取的城市仍可見。
- data/cities.json：官方城市／國別目錄快取。
- `.run.lock`：單機執行鎖。若程式異常中止留下檔案，先確認沒有 Python 程式正在執行，才手動刪除。狀態 JSON 損壞會停止並保留原檔，不默默重置。

Discord 429 依 retry_after 有限重試；Webhook 失效不無限嘗試。送出後網路逾時可能「已收到但沒有確認」，程式不會立即盲目重送；跨系統無法保證嚴格只送一次。送達後保存狀態失敗時，執行會失敗並保留錯誤，請先處理狀態再重跑。

來源抓取失敗／部分成功／真的無符合條件資料分別顯示。當日相同來源故障不重複發快報；恢復會通知。Discord 本身失敗則查看執行紀錄與 Actions 失敗狀態。

## 部署與查核紀錄

原私有 repository：[haung17/flight-for-hct](https://github.com/haung17/flight-for-hct)。初版部署紀錄保留在 [LIVE_VERIFICATION.md](docs/LIVE_VERIFICATION.md)，該版未驗證行李，不能用作本版完成證據。含托運版紀錄見 [VERIFIED_BAGGAGE_STATUS.md](docs/VERIFIED_BAGGAGE_STATUS.md)，本次多目的地驗證見 [MULTI_DESTINATION_STATUS.md](docs/MULTI_DESTINATION_STATUS.md)。

日常請使用 GitHub Actions，避免同時執行本機與雲端例行掃描，造成獨立的去重／每日額度紀錄。帳號月用量仍會與 SerpAPI 核對。GitHub 排程可能延遲；查核失敗、額度不足或沒有合格票都不會推未驗證票湊數。
