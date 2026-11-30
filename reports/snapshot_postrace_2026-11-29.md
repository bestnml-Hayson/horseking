# 賽後快照完整性檢查 — 2026-11-29

- 唯讀：只寫本報表與一條 `pipeline_status` 摘要；不改賠率、預測、權重、flag。
- 產生：2026-11-30T08:37 HKT；store=pipeline_status；全部場次已結算=True。

## 今日總覽

- 場次 11；四 bucket 齊 0 場；partial 11 場。
- 全庫 recomputed：0/50；stored：0（Δ=0，一致）。
- 今日缺 bucket：15m×11、close×10、60m×7。
- 今日缺因：scraper失敗 28。

## 今日逐場

| 場次 | 開跑 | 結果 | 已齊 | 缺 | 缺因 | 賠率列數（open/60m/15m/close） | 首／末 capture |
|---|---|---|---|---|---|---|
| ST-01 | 12:45 | 已完賽 | open/60m | 15m/close | 15m:scraper失敗、close:scraper失敗 | 42/28/0/0 | 12:14／12:29 |
| ST-02 | 13:15 | 已完賽 | open/60m | 15m/close | 15m:scraper失敗、close:scraper失敗 | 36/12/0/0 | 12:14／12:29 |
| ST-03 | 13:45 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 36/0/0/0 | 12:14／12:29 |
| ST-04 | 14:15 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 42/0/0/0 | 12:29／12:29 |
| ST-05 | 15:05 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 20/0/0/0 | 13:14／12:30 |
| ST-06 | 15:35 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 14/0/0/0 | 13:44／13:44 |
| ST-07 | 16:05 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 13/0/0/0 | 19:34／19:34 |
| ST-08 | 16:40 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 12/0/0/0 | 19:34／19:34 |
| ST-09 | 17:10 | 已完賽 | open | 60m/15m/close | 60m:scraper失敗、15m:scraper失敗、close:scraper失敗 | 14/0/0/0 | 19:34／19:34 |
| ST-10 | 17:45 | 已完賽 | open/60m/close | 15m | 15m:scraper失敗 | 14/14/0/14 | 19:34／17:44 |
| ST-11 | 18:20 | 已完賽 | open/60m | 15m/close | 15m:scraper失敗、close:scraper失敗 | 24/12/0/0 | 19:34／17:44 |

## 全庫計數核對

- stored `complete_pre_race_races`：0；recomputed：0；判定：**一致**。
- stored missing_reason：{"缺 15m": 1, "缺 15m/close": 3, "缺 60m/15m/close": 7}。
- recomputed missing_reason（全庫）：{"缺 15m/close": 3, "缺 60m/15m/close": 7, "缺 15m": 1}。

- 判讀：`未到時`＝該 bucket 窗口未結束（正常，賽後檢查時應為 0）；`未開價`＝開跑前完全冇有效賠率；`scraper失敗`＝窗口已過仍冇 capture，需查 tick／scraper。
- 全部 flag 維持 off；本檢查不產生任何模型輸入。

