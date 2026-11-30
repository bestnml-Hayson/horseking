# 風險登記（Risk Register）

最後更新：2026-11-29　適用版本：v5.86（P0 凍結＋P1 shadow＋P2 快照收集）

| ID | 風險 | 等級 | 狀態 | 影響 | 緩解 | 關閉條件 |
|---|---|---|---|---|---|---|
| R1 | **SP 循環性**：1,048/1,057 場的「賽前賠率」其實是 SP 複製；γ、α、ROI 回測均帶循環 | 高 | 開放 | 任何基於 SP 的參數結論都可能反向 | γ 凍結 1.0、α 維持 0.2/0.35、所有 ROI 標 `SP upper bound`；凍結期內不得改預設 | 真實 pre-race 賠率 ≥50 場完整快照並重跑 honest 回測 |
| R2 | **Shadow 無變異**：歷史 SP 覆蓋≈100%，availability gate／avail_aware 在歷史數據上幾乎冇分別 | 中 | 開放 | 無法用歷史證明 shadow 成效 | shadow 只寫 `pipeline_status`，不動 live；等真實缺賠率場次。2026-11-28 實測 11 場 sparse 全部 coverage=0（賠率未開），非近開跑缺賠率；draw_v2 identity 最大差異 0.00000 | 累積 ≥30 場有缺賠率的真實場次並比較 shadow vs live |
| R3 | **DDL 未套用**：本機 DNS 解析不到 DB host、無 `SUPABASE_DB_URL`／DB 密碼、無 SQL RPC，`odds_snapshots` 表未建立 | 中 | 開放 | 快照只存 JSON，不能 SQL join／跨場查詢 | writer 自動 fallback `pipeline_status.odds_snapshots`；migration 檔已備好；`monthly_data_audit.py` 每月檢查表可用性與 3 個月 escalation 時鐘 | 提供可連 DB 憑證並成功套用 `migrations/add_odds_snapshots.sql` |
| R4 | **Fallback 體積與延遲**：120 日、每 tick 每匹馬一列，JSON read-modify-write 隨時間變大 | 中 | 開放 | tick 寫入延遲上升；單行 JSON 過大 | 去重鍵含 available_at（只去完全重複）；完整度用 per-race `buckets` 索引；每日 log 記大小；`monthly_data_audit.py` 門檻：≥512 KB 壓縮／歸檔、≥2 MB 即時 gzip 並只留 index | 表建立並轉寫 fallback 資料後刪 JSON |
| R5 | **真賽前樣本不足**：只有 9 場 < 50 場門檻；完整快照實測 0/50 | 高 | 開放 | 無法驗證時間加權融合、α 時間加權、drift 特徵 | 每 tick forward 收集；每日 log `complete_pre_race_races = X/50`；每日完整度報表＋每週／每月審計（`docs/MONITORING.md`） | X = 50 且合格場次覆蓋 HV/ST |
| R6 | **draw_v2 誤讀**：draw v2 本來已是 live 預設，shadow 只作身份檢查 | 低 | 已標註 | 可能被誤當成新改善 | 報告、flag registry 均明示「不算新改善」 | —（長期保留標註） |
| R7 | **avail_aware 未驗證**：隔離後 +0.0028、CI 含 0、3/5 fold | 中 | 已否決 | 若誤開會令 NLL 變差 | 維持 flag off，只留 shadow 證據；不再開 combined／stack 變體 | 未來真實缺賠率樣本重測並達標 |
| R8 | **CI 未經實跑**：新增 `.github/workflows/ci.yml` 只在 push 後才首次執行 | 低 | 已關閉 | 首次 push 可能因環境差異失敗 | 本地已跑同一組 pytest／tsx／validate；CI 失敗不影響 runtime | 2026-11-28 首次 push 後 CI run `46110499138` 全綠（36s）：config 一致性、leakage、odds writer idempotency、PREREGISTERED_AB.md 檢查全過；tag `v5.86-honest-baseline-l2` 已推；Vercel Production `23b74cb` success |
| R9 | **前端 profile 切換風險**：`NEXT_PUBLIC_MODEL_PROFILE` 可改前端行為 | 低 | 監控 | 若誤設 exp profile 會出 shadow 邏輯 | 預設 `current_v586`；exp profile 只存在於 config，未部署 | 保持預設直至 honest A/B 達標 |
| R10 | **歷史賽果欄位不齊**：`finish_time` 2026-10/11 為 0%，`margin` 2025-09～2026-03 為 0%；班次命名新舊並存 | 中 | 已緩解 | 任何 speed figure／馬位特徵只能覆蓋部分歷史，跨期比較會偏 | parser 已修；R10 逐場重抓補值（2026-11-29）：1,085 場中 1,073 場判 importer 漏寫，補 finish_time 2,008 列、margin 9,438 列（只補 null、不覆蓋）；官網冇值 12 場、頁面不符 11 場不強填；原始覆蓋 finish_time 98.9%（13,369/13,511）、margin 97.4%（13,157/13,511）；**剔除 ST-20261019 名次佔位 11 場後真值 finish_time 100.0%（13,369/13,370）、margin 98.4%（13,157/13,370）**，但該日仍不得用於速度研究（見 R14）；`speed_engine` 維持 display_only（未做 honest 回測，凍結期不開新 flag） | 剩餘缺口＝官網冇值／頁面錯誤場次；重跑可續補（resumable） |
| R13 | **best_time 覆蓋偏窄**：honest 樣本 1,057 場只有 137 場（13.0%）全場 ≥4 匹有 best_time，全部集中在 2026-10/11；舊場次多為空 | 低 | 監控 | 任何速度研究只能代表近兩個月，不能外推；真締速指數條件未齊 | speed shadow 只描述、不入權重；報表標明覆蓋期間。R10 補值後 finish_time 98.9%／margin 97.4%（≥95% 門檻已達），但 best_time 覆蓋未變、honest 回測未做，凍結期不開新 flag | finish_time／margin 全期覆蓋 ≥95%（已達）＋另開 speed figure 研究並通過 honest 回測 |
| R14 | **ST-20261019 名次佔位值**：11 場全部 `finish_position = horse_no`（DB 冠軍永遠 1 號）；官方頁格式正常、有完成時間／頭馬距離 | 中 | 開放 | 用該日賽果做的速度／命中率／ROI 統計全部無效；speed research 跨期比較會偏。**另：任何「margin 覆蓋 ~98%」講法都不可直接當真**——原始 97.4%（13,157/13,511）把此 11 場 141 匹（margin 全空、名次為佔位值）計入分母；剔除後真值 margin 98.4%（13,157/13,370），而該 141 匹的 finish_time 同樣不可用於速度研究 | R10 位置一致性閘門判定 mismatch、未強填任何 finish_time／margin；抽樣 4 場（R1/R4/R8/R11）官方冠軍分別為 6/14/7/8 號，證實為 importer 佔位值而非 parser 缺欄 → **未強填、parser 升級再處理**（實為 importer 來源修正＋重匯）。2026-10-19 排除於 speed research；賽前 P_model 不依賴賽果，不受影響。`results_quality_report.py` 已分拆「原始 vs 真值」覆蓋並自動列出佔位場次；重抓清單 ST-20261019-01…-11 寫入 `docs/RUNBOOK_DATA_RETRY.md`。報表：`reports/margin_mismatch_sample_2026-11-29.md`、`reports/results_quality_2026-11-29.md` | 以官方頁重匯該日 11 場名次／完成時間／margin，並通過位置一致性驗證 |
| R12 | **jockey_upgrade 早達標假象**：blend 0.15 首次回測即 ΔNLL<0、CI 全負、4/5 折，但屬多重測試下的單次命中，且覆蓋率僅 87.8%（首月 2025-09 只有 17%） | 中 | 已結案（維持 off） | 若因一次達標就開 live，可能重犯 SP 循環性／樣本不足錯誤 | flag 維持 off；只寫 shadow。R12 時間外樣本（discovery 201／confirmation 222，Bonferroni k=2）：兩窗口兩個 blend 全部 CI 含 0，confirmation 只 1/3 折改善 → **時間外不成立、維持 off、日後 ≥50 場真實 pre-race 賠率再獨立 A/B**；與 jockeyTrainer 相關 r=0.57（差分）／0.85（水平）→ 只准 blend 合併 | 獨立 A/B 在 ≥50 場真實賠率樣本重現 ΔNLL<0 且 CI 全負、≥4/5 折 |
| R11 | **going／track_course 歷史缺值與詞彙漂移**：補全前 18 場為空／英文 `Good`／舊值；舊 scraper 只認 9 種 going，官方「封地」被誤判無效 | 低 | 已緩解 | going 覆蓋不足會令未來跑道偏差研究樣本偏，且舊 whitelist 會靜靜丟值 | 4 個寫入點共用 `scripts/track_meta.py`（canonical＋英文／別名、拒絕多值猜測、加入封地）；`backfill_track_meta.py` httpx 補全（date/race_no 校驗、不覆蓋有效值）；實測 1,088 場 going 99.9%、track_course 100%；唯一缺口為官方取消的 ST-20261114-06 | 每場非取消賽事 going 非空；跑道偏差模型另需每個 going×賽道桶 ≥30 場 |

## 收集進度（2026-11-28 實測）

- 完整快照：**0/50**；視窗 2026-11-22→11-28 追蹤 4 場，partial 4
  （缺 60m/15m/close）；store `pipeline_status`；fallback raw 11.0 KB／gzip 0.8 KB
  （<0.5 MB，按月重檢）。
- partial 判定（2026-11-28 ST-20261129）：R1–R4 賠率 coverage=1.0、R5–R11 coverage=0.0
  → 屬「賠率未開」而非 scraper 壞；4 場 partial 全部同一原因，已記錄。
- 每週實跑（2026-11-28）：`odds_snapshot_report.py --weekly` → 窗口內 4 場、完整 0、
  缺 60m/15m/close 各 4/4；offset 平均 79,909s／最大 81,943s，因只抓到 >22h 的 open
  bucket，屬時鐘／開價時序，非長期缺 bucket；建議先修 tick 開價後段，未放寬定義。
- 每月實跑（2026-11-28）：`monthly_data_audit.py` → fallback 11.0 KB、shadow 11 場
  （gate sparse 7／covered 4、全部 coverage=0）、3 個月 escalation 時鐘 0 個月。
  報表：`reports/odds_snapshot_weekly_2026-11-28.md`、`reports/monthly_data_audit_2026-11.md`。
- 部署實測（2026-11-28）：CI run `46110499138` 全綠；tag `v5.86-honest-baseline-l2`
  對應 `23b74cb`；Vercel Production 部署 `23b74cb` success；部署 flag 全 off。
- 每日 log：tick＋每日 05:00 HKT cleanup 輸出 `complete_pre_race_races = X/50`，
  寫入 `pipeline_status.id='odds_snapshot_progress'`。
- 每日完整度報表：cleanup 自動產生，摘要寫 `pipeline_status.id='odds_snapshot_report'`；
  欄位凍結為 `race_id, race_date, venue, n_runners, n_horses_with_4_buckets,
  odds_nonnull_rate, available_at_complete_rate, bucket_offset_sec, missing_reason`。
- 每週週報：`python scripts/odds_snapshot_report.py --weekly`；每月審計：
  `python scripts/monthly_data_audit.py`；格式見 `docs/MONITORING.md`。
- Shadow 實測：11 場（2026-11-29 ST，全部 coverage=0 賠率未開）→ gate sparse 7／covered 4；
  draw_v2 identity 最大差異 0.00000；avail_aware 平均 |Δp_final| 0.00060。
  未有近開跑缺賠率樣本，不可評分。
- 觸發：`complete_pre_race_races = 50` 後才按 `docs/PREREGISTERED_AB.md` 逐項 A/B；
  未達前時間加權融合、α 時間加權、drift 一律不准開。
- 線 2-A 實測（2026-11-28，唯讀）：1,087 場／13,511 匹有完成名次；finish_time 83.8%
  （HV 80.5%、ST 85.7%），margin 27.6%；16 行 margin >30L 屬尾隨馬（保留）；
  頭馬非最快 1 場（ST-20260308-05，94.64 vs 94.62s）。締速基準 28 組（距離未知不進組）。
  報表：`reports/results_quality_2026-11-28.md`、`reports/speed_baseline_2026-11-28.json`。
- R10 補值（2026-11-29，httpx 重抓、只補 null）：1,085 場中 importer 漏寫 1,073 場、
  官網冇值 12 場、舊格式 0 場、頁面不符 11 場；寫入 finish_time 2,008 列、margin 9,438 列，
  成功套用 9,397 列（41 列網絡錯誤，重跑可續補）。原始覆蓋 finish_time 98.9%、
  margin 97.4%（HV 98.7%／ST 96.6%）；2026-10 餘 87.4% 來自 11 場「頁面不符」＝
  ST-20261019 全場名次佔位值（`finish_position = horse_no`），官方頁正常、R10 閘門未強填；
  抽樣 4 場證實並記入 R14（詳見 `reports/margin_mismatch_sample_2026-11-29.md`）。
  **真值口徑（剔除該 11 場 141 匹）：finish_time 100.0%（13,369/13,370）、
  margin 98.4%（13,157/13,370）；該 11 場 margin 全空、finish_time 不可用於速度研究。**
  報表：`reports/missing_fields_2026-11-28.md`、`reports/results_quality_2026-11-29.md`。
  `finish_time_margin`／`speed_engine` 維持 off；補值不入任何權重或預測。
- 賽前 smoke（2026-11-29，生產 alias `horse-ai-live.vercel.app`／commit 0b752f9）：
  11 個 race pill、R1 14 匹；點東方魅影／君達得兩次開合，drawer 市場動態卡正常，
  無 Application error、console／page error 0；檢查後無殘留 headless 進程。
  DOM 文字證據（10:10 重開兩個 drawer、evaluate_script 抽取）：
  東方魅影 `horse_id=K028`／`ST-20261129-01`：「落飛 -6.0%｜已收集 2 個時點｜開盤 5.0 → 最新 4.7」；
  君達得 `horse_id=H392`／`ST-20261129-01`：「回飛 +23.1%｜已收集 2 個時點｜開盤 5.2 → 最新 6.4」；
  同一頁 87 條 console 全部 level=log、0 warning／error。**功能層驗證通過（DOM 文字＋
  DB odds_drift 核對）；截圖因 viewport 隱藏不可用，屬 known gap**（僅限此層級，不外推）。
  證據 `reports/prod_smoke_2026-11-29.json`。Bash Playwright 受分類器限制，
  改用 in-app browser 執行；腳本 `scripts/prod_smoke.py`。
- 線 2-B 實測（2026-11-28，唯讀）：補全後 1,088 場 going 99.9%（唯一缺口＝官方取消
  ST-20261114-06）、track_course 100%；9 種 going，非好地 25.2%（274 場）。
  分桶：好地 813、好地至快地 229、草地黏地 11、好地至黏地 9、軟地 8、濕慢地 7、
  封地 6、慢地 2、快地 2 → 除好地／好地至快地外全部 <30 場，維持不建跑道偏差模型、flags off。
  報表：`reports/track_meta_2026-11-28.md`、`reports/track_meta_2026-11-28.json`。
- 線 2-C 實測（2026-11-28，離線 honest）：騎師欄位 100% 非空；特徵覆蓋 11,584/13,200
  （87.8%，2025-09 首月只有 17.0%，HV 90.9%／ST 85.9%）；r(score, jockeyTrainer)=0.5738、
  r(current_rate, jockeyTrainer)=0.8458 → 只 blend 合併、不另立因子。honest OOS 423 場：
  blend 0.15 ΔNLL −0.00376（CI −0.00721~−0.00034、4/5 折）全期達標；blend 0.30 CI 含 0 不達標。
  R12 時間外樣本：discovery 201 場 blend 0.15 −0.00441／0.30 −0.00763，confirmation 222 場
  −0.00318／−0.00455，全部 95% 及 Bonferroni 97.5% CI 含 0；confirmation 只 1/3 折改善
  → 全期達標不成立，不提升信心。flag `jockey_upgrade` 維持 off，只寫 shadow。
  報表：`reports/jockey_upgrade_2026-11-28.md`、`reports/jockey_upgrade_2026-11-28.json`。
- 線 2-D 實測（2026-11-28，唯讀）：honest 樣本 1,057 場中 best_time 全場 ≥4 匹可比較
  137 場（13.0%，全部 2026-10-01→11-25）。模型（P_model，未融合市場）vs best_time
  排名：平均 Spearman rho 0.2145、Top3 重疊 37.2%；單靠 best_time Top1 7.3%／
  Top3 27.0%，模型 16.1%／48.2% → 速度只 display／shadow，不入權重。
  報表：`reports/speed_shadow_2026-11-28.md`、`reports/speed_shadow_2026-11-28.json`。
- Phase 4 事故（2026-11-29 賽日，記錄於 2026-11-30 08:37）：本地 tick 斷檔
  12:29→15:14、15:14→17:14，17:44 後再無成功 tick（共三段）。15:14 tick 抓 R6 中途中斷
  （log 停在 `[Odds] R6: 14 horses`，之後無 `[OK]`、無例外訊息）；19:20 Phase 4 未自動執行，
  heartbeat 停在 17:16（not_settled），`reports/snapshot_postrace_2026-11-29.md` 當時不存在。
  2026-11-30 08:34 排程 tick 回傳 0x800710E0（operator refused；WakeToRun=False、
  StartWhenAvailable=False）；08:37 手動補跑 `snapshot_postrace_check.py --date 2026-11-29`
  產出報表，`attempted_date=2026-11-29`、outcome=done、last_run=2026-11-30T08:37:58+08:00。
  該日 11 場：完整 0、partial 11；缺 15m 11（11/11 系統性漏）、close 10、60m 7；
  Phase 4 分類 `scraper失敗` 28（未到時 0、未開價 0）。未改任何 flag／配置；
  待另案處理 Task Scheduler 與 15m bucket 時序。

## 變更紀錄

- 2026-11-28：建立；涵蓋 P0 凍結、P1 shadow、P2 fallback 升級與 DDL 中斷。
- 2026-11-28：加入等待期監控（每日 log／每日完整度報表／每週／每月審計）與收集進度實測。
- 2026-11-28：線 2-A results parser（finish_time／margin）＋品質／覆蓋率報表＋締速基準；
  只 display，flags 全部維持 off。
- 2026-11-28：線 2-B going／track_course 共用 normalizer（含封地）＋4 個寫入點＋
  httpx 補全＋描述性變異報表；跑道偏差模型維持 off（分桶樣本不足）。
- 2026-11-28：線 2-C 騎師升級差特徵（as-of，防洩漏單測）＋shadow＋honest 回測；
  blend 0.15 達標但 flag 維持 off，只准 blend 入 jockeyTrainer，不得另立第 10 因子。
- 2026-11-28：線 2-D 速度排名 shadow（best_time vs P_model，只描述）；
  best_time 只覆蓋 2026-10/11 共 137 場，真締速指數維持未開。
- 2026-11-28：等待期監控首跑（每週快照＋每月審計）；R8 關閉（CI 46110499138 綠、
  tag 已推、Vercel Production success）；complete 0/50、partial 4 全屬「賠率未開」。
- 2026-11-28：R12 jockey_upgrade 時間外樣本（discovery 05→08／confirmation 09→11、
  Bonferroni k=2）；兩個窗口兩個 blend 全部 CI 含 0、confirmation 只 1/3 折 →
  全期達標不成立，維持 shadow、flag off、信心不提升。
- 2026-11-29：R10 缺欄重抓補值（httpx，只補 null）；finish_time 98.9%、margin 97.4%，
  R10／R13 覆蓋門檻達標；`finish_time_margin`／`speed_engine` 仍 off，未做 honest 回測前不開新 flag。
- 2026-11-29：生產熱修 b5b96b3 — 前端誤把 odds_drift `points` 的 `[ts, odds]` 當 `{t,o}`，
  點開馬匹抽屜即 TypeError 全頁崩潰；`fetchOddsDrift` 統一正規化兩種格式並加 node 測試；
  已部署（Vercel Production `b5b96b3`），模型輸出／權重零改動。
- 2026-11-29：margin 2026-10 殘留抽樣 — 11 場全屬 ST-20261019 名次佔位值
  （`finish_position = horse_no`），官方頁格式正常；R10 未強填，新增 R14，
  該日排除於 speed research，待獨立 re-import。報表：`reports/margin_mismatch_sample_2026-11-29.md`。
- 2026-11-29：賽前 prod smoke 功能層通過（DOM 文字＋DB odds_drift 核對；drawer 零白屏、
  console 零 error、無殘留進程；截圖因 viewport 隱藏不可用，屬 known gap）；
  R12 結案措辭同步 FLAGS／RISKS（時間外不成立、維持 off、日後 ≥50 場再獨立 A/B）。
- 2026-11-29：P0–P2 補漏 A／B／C —（A）prod smoke 補 DOM 文字證據
  （K028 東方魅影、H392 君達得，同屬 ST-20261129-01；87 條 console 全 level=log、
  0 error），截圖仍不可得，報表維持「DOM 代替截圖」標示；（B）tick Phase 4 改為每個
  tick 檢查、賽後漏跑自動補（含跨日補前一晚），`snapshot_postrace_check.last_run`
  heartbeat 30 分鐘節流，05:00 日報新增「昨日 Phase 4 已／未執行」；
  （C）`results_quality_report.py` 分拆原始／真值 margin、自動列出 ST-20261019
  11 場佔位場次，重抓清單寫入 runbook。
- 2026-11-30：tick 可靠性（已批准項目）— `StartWhenAvailable=True` 已寫入並讀回確認
  （trigger／action 不變；WakeToRun 維持 False，待決策）；tick 執行期間
  `SetThreadExecutionState(ES_SYSTEM_REQUIRED|ES_CONTINUOUS)`，finally 還原；
  新增 `pipeline_status.tick_health`（N=3；`last_tick_started/finished`、`outcome`、
  `failures`、`duration`、`consecutive_failures`、`last_error`、`gap_minutes`，
  賽日窗內另存 `max_gap_minutes`），連續 3 次失敗或窗內斷檔 >2× 間隔 → 05:00 日報標紅；
  Task Scheduler Operational log 無法開啟（`wevtutil sl ... /e:true` 即使管理員亦
  Access is denied，系統鎖死）→ 列為 **Known Gap**：排障依賴 05:00 日報標紅＋
  Task Scheduler `LastTaskResult` 互補，不再嘗試開啟。模型輸出／權重／flag 零改動。
- 2026-11-30：tick 電源 arm／本地日報／6 分鐘 shadow（模型零改動）—（A）電源 arm：
  賽日前一晚 22:00–23:59 偵測到「明日有 races」即保存 AC standby/hibernate 原值並設 0，
  `restore_at=尾場 +2h 或最遲 23:30`，到期／跨日還原；失敗保持 `armed` 待下個 tick 重試，
  日報「今晚 armed／明日有 races」標示，arm 失敗、今日有賽事未 arm、或過 22:00 明日有
  賽事未 arm 會標紅。已知風險：Task 以 Limited 權限執行，`powercfg -change` 可能被拒
  （state=arm_failed、日報標紅，不會靜默）；本輪無人手改任何電源設定。
  （B）本地 05:00 日報：`scripts/daily_report_local.py`＋`.bat`，log 寫
  `logs/daily_report.log`、失敗 traceback＋非零 exit；`Register-ScheduledTask` 指令
  先前被權限層攔下，已由管理員手動登記並即場測試：Task `HorseAI-DailyReport`，
  State=Ready、LastTaskResult=0、StartWhenAvailable=True、
  DisallowStartIfOnBatteries=False、NextRunTime=2026-12-01 05:00；測試於 15:10:59
  跑出 11 場、0/50、2.6s，寫入 `logs/daily_report.log` 與
  `reports/odds_snapshot_completeness_2026-11-30.md`。機器睡眠時靠
  StartWhenAvailable 補跑，睡眠跨過 05:00 則順延至喚醒後補跑。
  （C）`exp_close_special_capture` 預設 off（shadow）：tick_gate 每 tick 記
  `pipeline_status.close_capture.shadow`，≤6 分鐘每場最多一次、不受 20 分鐘節流；
  flag on 才強制捕捉並寫 `captured`，開前先觀察 1–2 個賽日 rate limit。
  （D）push `8cfb546` 後 CI run `46335373852` success。Task Scheduler Operational log
  系統鎖死（管理員執行 `wevtutil sl ... /e:true` 仍 Access is denied）→ 列為 **Known Gap**，
  排障依賴日報＋`LastTaskResult`，不再嘗試。powercfg Limited 手動測試
  （管理員 PowerShell，`standby-timeout-ac 0`→還原）已由用戶執行：**成功**，無
  Access denied；測試後 AC 現值回復 standby=30 分鐘／hibernate=180 分鐘。此結果只
  證明管理員 PowerShell 可改電源設定，Task 以 Limited 執行時是否同樣可改，仍待首次
  真正 arm 賽日前一晚核對日報 `state`／`last_error`（若被拒會 arm_failed＋標紅，
  不會靜默）。
- 相關文件：`reports/phase1_freeze_2026-11-28.md`、`FLAGS.md`、`reports/honest_vs_current_v586.md`。