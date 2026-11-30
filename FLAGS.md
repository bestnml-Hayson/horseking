# Flag 註冊表（v5.86，2026-11-28）

> 規則：所有 flag 預設 `enabled=false`；開啟任何 flag 必須以 **honest_v586** 為基線，通過
> 「ΔNLL < 0、bootstrap 95% CI 全負、≥4/5 walk-forward fold 改善、相關分桶 ≥30 場或 ≥300 runners」。
> SP 賠率只可作上限參考，**不得**作為開 flag 或改預設的依據。

## 已凍結診斷（不是 flag，凍結期內不得改）

| 項目 | 凍結值 | 決定 | Commit |
|---|---|---|---|
| 市場去水 γ | 1.0 | 凍結；SP 循環性未解 | `ee60004` |
| segmented γ | off | 只留 `exp_segmented_gamma`，無 A/B | `ee60004` |
| Platt 校準 | off（identity） | 只留 `exp_platt`，無 A/B | `ee60004` |
| 融合 α | 0.2；極端賠率（<1.8 或 >25）0.35 | 維持；待 ≥50 場真賽前賠率才做時間加權 A/B | `ee60004` |
| ROI 標籤 | `SP upper bound` | 所有含 SP 的回測必須標明 | `ee60004` |

## exp_ profile 對照（`config/model_profiles.json`）

> 規則：新增任何 `exp_*` profile，必須同一 commit 在此表加一行；`tests/test_flag_registry.py`
> 會檢查 config 內每個 `exp_*` 都出現在本文件（CI 強制）。所有 profile 預設不啟用。

| exp_ profile | 對應 flag | 狀態 |
|---|---|---|
| `exp_segmented_gamma` | segmented_gamma | off（凍結診斷） |
| `exp_platt` | platt | off（凍結診斷） |
| `exp_avail_aware` | avail_aware | off（不採納，只累積證據） |
| `exp_availability_gate` | availability_gate | off（shadow only） |
| `exp_draw_v2` | draw_v2 | off（identity 檢查） |
| `exp_timing_fusion` | timing_fusion | off（需 ≥50 場快照） |
| `exp_extreme_favourite_guard` | extreme_favourite_guard | off（樣本不足） |
| `exp_dual_probability` | dual_probability | off（未評估） |
| `exp_st1000_draw_reversal` | st1000_draw_reversal | off（樣本不足） |
| `exp_speed_engine` | speed_engine | off（display_only） |
| `exp_finish_time_margin` | finish_time_margin | off（display_only） |

## Flags

| Flag | 預設 | 作用 | 達標條件／現狀 | 接線位置 | Commit | 回滾 |
|---|---|---|---|---|---|---|
| `availability_gate` | off（min_coverage 0.8, sparse_market_weight 0.0） | 有效賠率覆蓋 <80% → 市場權重 0（P_final=P_model） | shadow only；歷史 SP 覆蓋≈100% 無變異，要等真實缺賠率場次 | `scripts/shadow_predictions.py`、`pipeline_status.shadow_predictions` | `f038762` | 刪 flag／刪 shadow key，live 不受影響 |
| `avail_aware` | off（min_coverage 0.8） | 缺值因子權重剔除後 renormalise | 隔離後 **+0.00283**（CI −0.00211~+0.00933、3/5）→ **不採納**；只累積證據，不再開 combined／stack 新變體 | 同上 | `6aa6cdc`、`f038762` | 同上 |
| `draw_v2` | off | draw v2 shadow | **本來已係 live 預設**；shadow 只作身份檢查（預期 Δ≈0），**不算新改善** | 同上 | `f038762` | 同上 |
| `timing_fusion` | off | 依賠率可得性／時間調整市場權重（>2h 0.55、≤2h 0.80、無賠率 0） | 需 ≥50 場完整 pre-race 快照才回測 | `config/model_profiles.json` | `ee60004` | flag off |
| `extreme_favourite_guard` | off（threshold 1.6, max_model_weight 0.5） | 大熱（<1.6）限制模型權重 | OOS 只有 3 場，樣本不足 | 同上 | `ee60004` | flag off |
| `dual_probability` | off | 同時輸出 main / value 機率 | 未評估，無 A/B | 同上 | `ee60004` | flag off |
| `st1000_draw_reversal` | off（draw_k −0.2） | ST 1000m 檔位反轉 | OOS 只有 5 場，維持預設 0 | 同上 | `ee60004` | flag off |
| `speed_engine` | off（display_only） | best_time 速度評分展示；L2-D 起每 tick 另寫「速度排名 vs P_model 排名」shadow（`rank_corr`、`rank_delta`），不入權重 | 混入 P_model 量得 +0.011~+0.032 NLL；描述性 137 場（2026-10/11）：rho 0.21、速度 Top1 7.3% vs 模型 16.1% → 只可展示；R10 補值後 finish_time 98.9%／margin 97.4%，但 honest 回測未做、等待期凍結 → 維持 display_only，不開新 flag | `scripts/shadow_predictions.py`、`scripts/speed_shadow.py`、`config/model_profiles.json` | `ee60004`、L2-D、R10 | flag off；shadow key 可刪 |
| `finish_time_margin` | off（display_only） | 完成時間（秒）／勝距（馬位）展示；v5.86 後三個 importer 開始寫入 | 只展示、不入權重；R10 重抓補值後覆蓋率 finish_time 98.9%（13,369/13,511）、margin 97.4%（13,157/13,511）；餘下缺口為官網冇值／頁面不符場次，未強填；ST-20261019 為名次佔位值（R14），該日排除於速度研究 | `scripts/results_fields.py`、`scripts/backfill_missing_fields.py`、`auto_pilot.py`、`backfill_results.py`、`post_race_import.py`、`config/model_profiles.json` | `ee60004`、R10、R14 | flag off |
| `segmented_gamma` | off | 按賠率分段擬合 γ | 多數 fold 選 1.0，OOS 無改善；凍結診斷 | `scripts/model_config.py` 已讀取 | `ee60004` | flag off |
| `platt` | off（window 150–300） | rolling Platt 校準 | NLL 改善 <0.01，未部署 | 同上 | `ee60004` | flag off |
| `jockey_upgrade` | off（blend 0.15, min_starts 3, prior_window 6） | 騎師升級差（今場騎師 as-of 勝率 − 最近 6 仗騎師 as-of 勝率均值）blend 入 jockeyTrainer 因子 | 全期 423 場 blend 0.15 ΔNLL −0.00376（CI −0.00721~−0.00034、4/5 折）表面達標；R12 時間外樣本兩個窗口、兩個 blend 全部 CI 含 0（confirmation 222 場 ΔNLL −0.00318、1/3 折；Bonferroni k=2 亦不過）→ **R12 結案：時間外不成立、維持 off；日後 ≥50 場真實 pre-race 賠率再獨立 A/B**；raw 勝率水平 r=0.85>0.65 → 只准 blend 合併、不得另立第 10 因子 | `scripts/shadow_predictions.py`、`scripts/jockey_upgrade.py`、`scripts/backtest_jockey_upgrade.py` | L2-C、R12 | flag off；shadow key 可刪 |

## 與快照收集相關的開關（非模型 flag）

| 項目 | 設定 | 說明 | Commit |
|---|---|---|---|
| `odds_snapshots` 收集 | 每個 tick 寫入，`source='pre-race'` | 表未建立時寫 `pipeline_status.odds_snapshots`，保留 120 日 | `80cc424`、`2bf3460` |
| 完整場次門檻 | `complete_pre_race_races = X/50` | 四個 bucket（open/60m/15m/close）齊＋odds > 1＋available_at 可解析才計；進度寫 `pipeline_status.odds_snapshot_progress` | `2bf3460` |
| bucket 邊界容許度 | ±30 秒（0.5 分鐘） | tick 實際會早幾秒觸發（11-29 實測 15.04 分鐘），分類邊界吸附 ≤30 秒誤差（15.04→15m，不再誤判 60m）；完整定義不變、partial 仍不計入 50 場；歷史列不回溯改寫；日後再改容忍度須另開 flag 及回測 | `c255cac` |
| 本地 tick 健康心跳 | N=3，15 分鐘間隔 | `pipeline_status.tick_health`：`last_tick_started/finished`、`outcome`、`failures`、`duration`、`consecutive_failures`、`last_error`、`gap_minutes`（另存賽日窗內 `max_gap_minutes`、每日 `day_ticks/day_ok/day_failed`）；連續 3 次失敗或賽日窗內斷檔 >2× 間隔 → 05:00 日報標紅；task 從未啟動寫不到，靠日報 stale-heartbeat＋Task Scheduler `LastTaskResult` 互補 | `8cfb546` |
| 電源 arm（賽日前一晚） | 22:00–23:59 arm；尾場 +2h／最遲 23:30 restore | `tick_health.status_json.arm`：arm 時保存 AC standby/hibernate 原值再設 0，`restore_at` 到期或跨日還原；失敗保持 armed 待重試；日報「今晚 armed／明日有 races」，失敗或今日有賽事未 arm 標紅 | 本輪（待 push） |
| `exp_close_special_capture` | off（shadow） | 距開跑 ≤6 分鐘每場最多捕捉一次、不受 20 分鐘節流；flag off 時只寫 `pipeline_status.close_capture.shadow`，on 才強制 `do_odds` 並寫 `captured`；先 shadow 1–2 個賽日觀察 rate limit | 本輪（待 push） |
| 每日進度 log | tick＋每日 cleanup＋本地 05:00 | `[Snapshot] complete_pre_race_races = X/50 ...`；格式見 `docs/MONITORING.md` | — |
| 每日完整度報表 | 每日 05:00 HKT（daily cleanup＋本地 `HorseAI-DailyReport`） | `reports/odds_snapshot_completeness_<date>.md`；摘要寫 `pipeline_status.odds_snapshot_report`；本地版 log 寫 `logs/daily_report.log`，失敗 traceback＋非零 exit | — |
| 每週完整度週報 | `odds_snapshot_report.py --weekly` | 缺 bucket 頻率、`bucket_offset_sec`、HV/ST 差異；長期缺 → 放寬定義（需記錄）或修 scraper | — |
| 每月數據審計 | `monthly_data_audit.py` | fallback raw/gzip 體積、shadow sparse 次數、3 個月 escalation 時鐘 | — |
| 賽後完整性檢查 | tick Phase 4（每個 tick 檢查，賽後 +60m 自動補跑） | `scripts/snapshot_postrace_check.py`；`reports/snapshot_postrace_<date>.md`；核對 recomputed vs stored X/50、缺因分類（未到時／未開價／scraper 失敗）；summary＋`last_run` heartbeat 寫 `pipeline_status.snapshot_postrace_check`；漏跑會於下個 tick 自動補（含跨日補前一晚）；翌日 05:00 日報標明昨日是否有執行 | P1 |
| 報表欄位（凍結） | 9 欄 | `race_id, race_date, venue, n_runners, n_horses_with_4_buckets, odds_nonnull_rate, available_at_complete_rate, bucket_offset_sec, missing_reason` | — |
| 時間加權融合 | 未開啟 | ≥50 場完整快照後才討論 | — |

## 線 2 賽後數據管線（display only，非模型 flag）

| 項目 | 設定 | 說明 | Commit |
|---|---|---|---|
| results parser | `finish_time`（秒）、`margin`（馬位） | 三個 importer 共用 `scripts/results_fields.py`；只寫非 None、不覆蓋舊值；中文／英文馬位詞彙＋分數折算 | L2-A |
| 品質／覆蓋率報表 | `python scripts/results_quality_report.py` | `reports/results_quality_<date>.md`；場地／途程／班次／月份覆蓋＋異常值＋低覆蓋原因；摘要寫 `pipeline_status.results_quality_report` | L2-A |
| 締速基準 | 同上 | `reports/speed_baseline_<date>.json`；同場同程同場地、≥4 名完成者、≥5 場才標足夠；距離未知不進組 | L2-A |
| 入權重 | 未開啟 | `finish_time_margin`、`speed_engine` 維持 off；R10 已補值（finish_time 98.9%／margin 97.4%），仍未經 honest 回測 | L2-A、R10 |
| going／track_course | 逐場讀 `場地狀況`＋`賽道` | 4 個寫入點共用 `scripts/track_meta.py`（canonical＋英文／別名、拒絕多值猜測）；一次性補全 `backfill_track_meta.py`（httpx、date/race_no 校驗、不覆蓋有效值）；描述報表 `track_meta_report.py` | L2-B |
| 跑道偏差模型 | 未開啟 | 等 going 有變異且每個 going×賽道桶 ≥30 場才考慮；現時無任何 going／track_course 權重 | L2-B |
| 速度排名 shadow | 每 tick 寫 `shadow_predictions.speed_engine` | 賽日卡 best_time 排名 vs P_model 排名（`speed_rank`、`model_rank`、`rank_delta`、`rank_corr`）；缺 best_time 留空不填常數、途程分不動；只描述、不入權重 | L2-D |
| 真締速指數 | 未開啟 | R10 補值後 finish_time 98.9%／margin 97.4% 已達覆蓋門檻；ST-20261019 名次佔位值（R14）排除；仍須另開研究並按 `docs/PREREGISTERED_AB.md` 走 honest A/B，凍結期不開 | L2-A、L2-D、R10、R14 |