# 數據收集監控手冊（等待期，Line 1）

適用：v5.86 數據收集等待期。此文件只描述監控與報表，不改變任何模型 flag 或 live 預設。
門檻：**≥50 場完整 pre-race 快照**（open/60m/15m/close 四 bucket 齊、odds > 1、available_at 可解析）。
未達門檻前：時間加權融合、α 時間加權 A/B、drift 特徵一律不准開。

## 1. 每日 log（自動）

觸發：每個 race-day tick（`scripts/auto_pilot.py`）與每日 05:00 HKT cleanup
（`.github/workflows/daily_cleanup.yml` → `scripts/daily_cleanup.py`）。
本地另於 05:00 HKT 跑 `scripts/daily_report_local.py`（Windows Task Scheduler
`HorseAI-DailyReport`，輸出寫 `logs/daily_report.log`，失敗會 traceback＋
非零 exit，不會靜靜失敗）；GitHub cron 延遲時本地版為後備，兩邊可並行寫同一份報表。

指令（手動重跑）：

```bash
python scripts/odds_snapshots.py
```

輸出格式：

```text
[Snapshot] complete_pre_race_races = X/50 | partial=Y | missing={缺 close: n, ...} | store=pipeline_status | fallback=NN.N KB
```

| 欄位 | 意思 | 持久化位置 |
|---|---|---|
| `complete_pre_race_races` | 四 bucket 齊全且每行 odds > 1、available_at 可解析的賽事數 | `pipeline_status.id='odds_snapshot_progress'` |
| `partial_races` | 有快照但未達完整定義的賽事數（不計入 50） | 同上 |
| `missing` | 缺失 bucket 分佈（例如 `缺 close`） | 同上 |
| `store` | `table`（DB）或 `pipeline_status`（fallback） | 同上 |
| `fallback=NN.N KB` | fallback JSON 大小；DB 模式顯示 `n/a` | 同上 |

每日另會自動產生完整度報表（見下）並寫入 `pipeline_status.id='odds_snapshot_report'`。

日報頂部固定有一行「昨日（YYYY-MM-DD）賽後 Phase 4：已執行／未執行」，並附
`last_run` 時間戳（例如「已執行（outcome=done，last_run=2026-11-29T19:20）」；
無賽事／未執行亦會標示 `last_run=…` 或 `last_run=無紀錄`）：

- 來源：`pipeline_status.snapshot_postrace_check.status_json.attempted_date`；
- 若昨日有賽事但 Phase 4 未執行，行內附補跑指令（`--date <昨日>`）；
- Phase 4 由每個 tick 檢查，最後一場 +60 分鐘後自動寫報告；漏跑（例如機器關機）
  會在下一個 tick 自動補，包括跨日補前一晚，毋須人手 `--force`；
- 每次未結算 tick 會更新 `last_run` heartbeat（30 分鐘節流），但不動 `attempted_date`。

日報另有固定一行本地 tick 心跳（來源 `pipeline_status.id='tick_health'`）：

- 每次 tick 開始寫 `outcome='running'`＋`last_tick_started`，結束寫
  `last_tick_finished`、`outcome`、`failures`、`duration`、`consecutive_failures`、
  `last_error`、`gap_minutes`；
- 賽日窗內（首場 −4h 至尾場 +2h）另記 `max_gap_minutes`；跨日保留
  `last_day_max_gap_minutes` 供日報回看；
- 每日計數 `day_ticks/day_ok/day_failed`（跨日轉存 `last_day_*`），日報顯示
  昨日「成功率=OK/TOTAL」；
- **標紅規則**：連續 3 次失敗，或賽日窗內斷檔 >2×15 分鐘；
- task 完全未啟動時不會有紀錄，日報會標「無 `tick_health` 紀錄」，
  需以 Task Scheduler `LastTaskResult` 互補核對。

日報另有固定一行電源 arm（來源同一 `tick_health.status_json.arm`）：

- 賽日前一晚 22:00–23:59 任何一次 tick 偵測到「明日有 races」→ 讀取並保存
  AC `standby-timeout-ac`／`hibernate-timeout-ac` 原值（`standby_ac_min`、
  `hibernate_ac_min`），再將兩者設 0；`state='armed'`、`armed_for=<賽日>`、
  `restore_at=尾場 +2h 或最遲 23:30`；
- 到 `restore_at`（或跨日仍未還原）→ 還原原值（讀不到則用 30/180 分鐘）；
  `state='restored'`、`restored_at`；
- 還原失敗保持 `armed` 留待下個 tick 重試；arm／restore 失敗寫
  `last_action='arm_failed'/'restore_failed'`＋`last_error`；
- 日報顯示「今晚 armed=yes/no；今日有 races=…；明日有 races=…；state、armed_for、
  restore_at」；**標紅**：arm／restore 失敗、今日有賽事但未 arm（前一晚 arm 未發生）、
  或已過 22:00 而明日有賽事仍未 arm。05:00 時明日場次只屬「今晚 22:00–23:59 待 arm」。
- `StartWhenAvailable` 只作後備：機器睡眠期間不執行，醒後補跑一次，不保證賽前時段。

### 1.1 開跑前 6 分鐘特別捕捉（shadow，flag off）

- `tick_gate.decide()` 每 tick 檢查「距開跑 ≤6 分鐘」的賽事，寫
  `pipeline_status.id='close_capture'`：`shadow` 記錄全部候選（flag off 亦記）、
  `captured` 只在 `exp_close_special_capture=true` 時寫入；
- 每場每日最多一次，不受 `ODDS_REFRESH_MIN=20` 節流；live 時強制 `do_odds=True`；
- flag 預設 **off**，先 shadow 觀察 1–2 個賽日有無 rate limit，才考慮開啟；
  與 tick 頻率無關（10 分鐘 tick 仍暫緩，待 ±30 秒修正後 1–2 個乾淨賽日再議）。

## 2. 每週快照完整性週報（自動／手動）

```bash
python scripts/odds_snapshot_report.py --weekly --days 7
```

輸出：`reports/odds_snapshot_weekly_<YYYY-MM-DD>.md`；
摘要寫入 `pipeline_status.id='odds_snapshot_weekly_report'`。

模板內容：

| 區塊 | 內容 | 判定 |
|---|---|---|
| 缺 bucket 頻率 | 每個 bucket 在視窗內缺場數／缺場率 | 某 bucket ≥80% 場缺失 → 標「長期缺」 |
| 場地差異 | HV vs ST：完整率、四 bucket 齊馬數、賠率有效率、available_at、offset | 兩場地分開報，不合并結論 |
| `bucket_offset_sec` | 平均／最大偏移秒數、非零偏移賽事數 | 長期非零 → 先查 tick 時鐘 |
| 建議 | 自動列出「長期缺」bucket | 二選一：**放寬 bucket 定義（必須在 FLAGS.md 記錄並保留對照）** 或 **修 scraper**；partial 一律不當完整 |

每日版（同樣欄位，逐場）：

```bash
python scripts/odds_snapshot_report.py
```

產出 `reports/odds_snapshot_completeness_<YYYY-MM-DD>.md`，每場固定欄位：

`race_id | race_date | venue | n_runners | n_horses_with_4_buckets | odds_nonnull_rate | available_at_complete_rate | bucket_offset_sec | missing_reason`

## 3. 每月數據審計（手動／月度例行）

```bash
python scripts/monthly_data_audit.py
```

輸出：`reports/monthly_data_audit_<YYYY-MM>.md`（唯讀，不寫預測）。

檢查清單：

1. **收集進度**：`complete_pre_race_races = X/50`、partial、missing_reason 分佈、store、DB 表是否可用。
2. **Fallback 體積**：raw 與 gzip 大小；≥512 KB 安排壓縮／歸檔，≥2 MB 立即 gzip 歸檔並只保留 index。
3. **availability_gate shadow**：
   - 記錄 sparse / covered 場數；
   - 若 sparse 全部 coverage=0（賠率未開），標明「未開價場次，未可評分」；
   - 若歷史 SP 覆蓋仍≈100%，標明「shadow 無變異，等真實缺賠率場次」；
   - draw_v2 identity 最大差異應為 0（draw_v2 本身已是 live 預設，shadow 只作身份檢查）。
4. **Escalation**：收集開始 2026-11-28；滿 3 個月仍無 DB 表 → 提出 (a) staging IPv4 環境收集＋定期 sync，或 (b) 第三方 storage 寫快照、`pipeline_status` 只存 index。
5. 用報表第 5 節的 R2–R5 更新行同步 `RISKS.md`。

## 4. 不變硬約束

- 完整定義不得為湊數而放寬；partial 不計入 50。
- SP 不得補數當 pre-race 快照。
- 未滿 50 場：不開時間加權融合、α 時間加權 A/B、drift 特徵。
- 任何 flag 改動必須同一 commit 更新 `FLAGS.md`、`RISKS.md`、`reports/honest_vs_current_v586.md`（如涉及）。
- 回測一律日期 walk-forward、as-of、離線；Vercel 只部署前端／API。