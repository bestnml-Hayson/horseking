# 資料補值重跑 Runbook（R10）

適用：`scripts/backfill_missing_fields.py`（`finish_time`／`margin`，display only）。
原則：只補 null、update-only（唔會 insert／upsert）、唔覆蓋非 null、唔改任何預測／賠率／權重／flag。

## 何時重跑

- `reports/missing_fields_<date>.json` 的 `failed_rows > 0`（上次寫入仍失敗的列）
- 或 `remaining_nulls` 比對上一次報表有上升

## 手動指令

```bash
# 先乾跑核實（唔寫 DB）
python scripts/backfill_missing_fields.py --dry-run --max-races 50

# 正式重跑（預設全期、最新先；只會再選仍有 null 的場次）
python scripts/backfill_missing_fields.py
# 等同：--start 2025-09-01 --end 2026-12-31 --order newest
```

## 判讀

- `failed_rows`：今次 4 次退避重試（0.5s／1s／2s）後仍失敗的列；下次重跑會自動再選中。
- `remaining_nulls`：全庫仍為 null 的列數；`official_missing`／`mismatch` 場次屬官網冇值／頁面不符，不會強填。
- 完成後看 `reports/missing_fields_<date>.md` 的新增條目；`finish_time_margin`／`speed_engine` flag 永遠保持 off（除非另有 honest 回測達標）。

## 標準測試指令

```bash
python -m pytest tests -q      # 唯一標準（等同 npm run test:py）
npm run test:ts
npm run validate:config
```

不要裸跑 `pytest`：repo 曾因 pytest doctest 預設 glob `test*.txt` 收集
`scripts/test_backfill_output.txt` 而 `UnicodeDecodeError`。該檔已刪除、
`scripts/test_*.txt` 已列入 `.gitignore`，且 `pytest.ini` 已設 `testpaths = tests`；
仍以明確 `tests` 路徑作驗收標準。

## 注意

- 每個請求之間有 1–2 秒 sleep；不要同時開多個實例。
- 賽日開跑前 30 分鐘內不要跑（避免與 RaceTick 爭網絡）。
- DB 寫入直接生效，不需 commit；只需 commit 腳本／報表／文件變更。

## R14：ST-20261019 待重新匯入清單

該日 11 場的 `finish_position` 全部等於 `horse_no`（DB 冠軍永遠 1 號），屬 importer
佔位值而非真實名次；141 匹完成馬的 `margin` 全空，`finish_time` 亦不可用於速度研究。
`backfill_missing_fields.py` 的位置一致性閘門會判 mismatch，**不要**用它強填。

| 場次 | race_id |
|---|---|
| R1 | ST-20261019-01 |
| R2 | ST-20261019-02 |
| R3 | ST-20261019-03 |
| R4 | ST-20261019-04 |
| R5 | ST-20261019-05 |
| R6 | ST-20261019-06 |
| R7 | ST-20261019-07 |
| R8 | ST-20261019-08 |
| R9 | ST-20261019-09 |
| R10 | ST-20261019-10 |
| R11 | ST-20261019-11 |

重匯要求：

1. 以官方賽果頁逐場核對名次、完成時間、頭馬距離（R1/R4/R8/R11 官方冠軍分別為
   6/14/7/8 號，與 DB 的 1 號不符，可直接用作驗證樣本）。
2. 匯入後每場必須 `finish_position != horse_no` 全集，並通過位置一致性驗證。
3. 跑 `python scripts/results_quality_report.py`，確認「名次佔位場次」一節變空、
   真值 margin 覆蓋回升、締速基準不含該日舊值。
4. 在 `RISKS.md` R14 記錄驗證場次與日期後才可把 R14 關閉。

若官方頁面不可得，維持排除於 speed research，不得以估算值填補。
