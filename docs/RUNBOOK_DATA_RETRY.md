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

## 注意

- 每個請求之間有 1–2 秒 sleep；不要同時開多個實例。
- 賽日開跑前 30 分鐘內不要跑（避免與 RaceTick 爭網絡）。
- DB 寫入直接生效，不需 commit；只需 commit 腳本／報表／文件變更。
