# horse-ai-live

香港賽馬 AI 預測（Benter 9 因子 + 市場融合）。前端 Next.js 部署於 Vercel；數據管線為 Python（HKJC 抓取 → Supabase → tick 自動化）。

## 標準測試指令

```bash
python -m pytest tests -q      # Python 測試（唯一標準；勿裸跑 pytest）
npm run test:ts                # TypeScript 測試（tsx）
npm run validate:config        # 14 個 model profile 驗證
```

- 一律使用 `python -m pytest tests -q`（等同 `npm run test:py`）。
- `pytest.ini` 已設 `testpaths = tests`；即便如此，也不要依賴裸跑 `pytest` 作為驗收。
- 測試產出的暫存文字檔不應留在 `scripts/`（`test*.txt` 會被 pytest doctest glob 收集）；`scripts/test_*.txt` 已列入 `.gitignore`。

## 重要文件

- `FLAGS.md` — flag registry 與凍結狀態
- `RISKS.md` — 風險登記
- `docs/MONITORING.md` — 數據收集監控手冊
- `docs/RUNBOOK_DATA_RETRY.md` — 補值重跑／R14 重匯 runbook
- `docs/PREREGISTERED_AB.md` — 預先註冊 A/B 規則

## 凍結紀律

未滿 50 場完整 pre-race 快照前：不得啟用時間加權融合、α 時間加權 A/B 或 drift 特徵；不得改動 live `P_model`／`P_final` 預設或未達標 flag。
