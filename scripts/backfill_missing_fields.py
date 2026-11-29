#!/usr/bin/env python3
"""Fill missing finish_time / margin from HKJC results pages (display only).

R10: every missing value is first classified by re-fetching the official
results page for that race:

  - importer_gap  page has the value, DB column is null -> patch the null
  - official_missing  page also has no value for those runners
  - format_missing   page table has no such column (older layout)
  - fetch_error / mismatch / no_table  page could not be used

Writes only null finish_time / margin on race_runners. Predictions, odds,
weights and flags are untouched. Bounded (--max-races) and resumable: each
run re-selects races that still miss a field, so rerunning is idempotent
(filled rows are never selected again, updates are update-only, no inserts).
"""
import argparse
import json
import os
import random
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

if __name__ == '__main__' and hasattr(sys.stdout, 'buffer'):
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)
sys.path.insert(0, os.path.dirname(__file__))

from concurrent.futures import ThreadPoolExecutor, as_completed

from common import get_supabase, retry_supabase
from results_fields import parse_finish_position, parse_finish_time, parse_margin

HKT = ZoneInfo('Asia/Hong_Kong')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUS_ID = 'missing_fields_backfill'
BASE_URL = 'https://racing.hkjc.com/zh-hk/local/information/localresults'
HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'),
    'Accept-Language': 'zh-HK,zh;q=0.9,en;q=0.8',
}
NEED_COLUMNS = ('名次', '馬號', '頭馬距離', '完成時間')


def load_state(supabase):
    races, offset = [], 0
    while True:
        got = retry_supabase(
            lambda o=offset: supabase.table('races')
            .select('race_id,race_date,venue,race_no')
            .order('race_id').range(o, o + 999).execute()).data or []
        races += got
        if len(got) < 1000:
            break
        offset += 1000
    race_meta = {r['race_id']: r for r in races}

    runners, offset = [], 0
    while True:
        got = retry_supabase(
            lambda o=offset: supabase.table('race_runners')
            .select('runner_id,race_id,horse_no,finish_position,finish_time,margin')
            .not_.is_('finish_position', 'null')
            .order('runner_id').range(o, o + 999).execute()).data or []
        runners += got
        if len(got) < 1000:
            break
        offset += 1000
    return race_meta, runners


def select_races(race_meta, runners, args):
    by_race = defaultdict(list)
    for row in runners:
        by_race[row['race_id']].append(row)
    picks = []
    for rid, rows in by_race.items():
        meta = race_meta.get(rid)
        if not meta:
            continue
        if args.venue and meta['venue'] != args.venue:
            continue
        date = str(meta['race_date'])[:10]
        if args.start and date < args.start:
            continue
        if args.end and date > args.end:
            continue
        if not any(r.get('finish_time') is None or r.get('margin') is None for r in rows):
            continue
        picks.append((date, meta['venue'], meta['race_no'], rid, rows))
    picks.sort(reverse=args.order == 'newest')
    return picks[:args.max_races] if args.max_races else picks


def coverage_by_month(runners, race_meta):
    out = defaultdict(lambda: [0, 0, 0])
    for row in runners:
        meta = race_meta.get(row['race_id'])
        if not meta:
            continue
        month = str(meta['race_date'])[:7]
        out[month][0] += 1
        out[month][1] += 1 if row.get('finish_time') is not None else 0
        out[month][2] += 1 if row.get('margin') is not None else 0
    return {m: {'runners': n, 'finish_time': t, 'margin': g}
            for m, (n, t, g) in sorted(out.items())}


def fetch_results(client, date, venue, race_no, retries=2):
    date_slash = date.replace('-', '/')
    date_compact = date.replace('-', '')
    url = f'{BASE_URL}?racedate={date_slash}&Racecourse={venue}&RaceNo={race_no}'
    last_error = 'http_error'
    for attempt in range(retries + 1):
        try:
            resp = client.get(url, headers=HEADERS, follow_redirects=True, timeout=30)
            if resp.status_code != 200:
                last_error = f'http_{resp.status_code}'
            else:
                final = str(resp.url)
                if date_slash not in final and date_compact not in final:
                    return None, 'redirected'
                return resp.text, None
        except httpx.HTTPError as exc:
            last_error = f'http_error:{type(exc).__name__}'
        time.sleep(1.0 + attempt)
    return None, last_error


def parse_page(html):
    soup = BeautifulSoup(html, 'lxml')
    for table in soup.find_all('table'):
        rows = table.find_all('tr')
        if len(rows) < 2:
            continue
        headers = [c.get_text(strip=True) for c in rows[0].find_all(['td', 'th'])]
        if '名次' not in headers or '馬號' not in headers:
            continue
        missing_columns = [c for c in NEED_COLUMNS if c not in headers]
        if missing_columns:
            return None, {'reason': 'format_missing', 'columns': missing_columns}
        idx = {h: i for i, h in enumerate(headers)}
        parsed = {}
        for tr in rows[1:]:
            cells = [c.get_text(strip=True) for c in tr.find_all(['td', 'th'])]
            if len(cells) < len(headers):
                continue
            try:
                horse_no = int(cells[idx['馬號']])
            except (TypeError, ValueError):
                continue
            parsed[horse_no] = {
                'pos': parse_finish_position(cells[idx['名次']]),
                'time': parse_finish_time(cells[idx['完成時間']]),
                'margin': parse_margin(cells[idx['頭馬距離']],
                                       parse_finish_position(cells[idx['名次']])),
            }
        return parsed, None
    return None, {'reason': 'no_table'}


def classify_race(rows, page):
    """Position agreement gate; returns (patch_rows, reason_counts)."""
    agreement = matched = 0
    for row in rows:
        entry = page.get(row.get('horse_no'))
        if not entry or entry['pos'] is None or row.get('finish_position') is None:
            continue
        matched += 1
        agreement += 1 if entry['pos'] == row['finish_position'] else 0
    if matched < max(3, len(rows) // 2) or agreement < 0.8 * matched:
        return {}, Counter({f'mismatch:{agreement}/{matched}': 1})

    patches, reasons = {}, Counter()
    for row in rows:
        entry = page.get(row.get('horse_no'))
        patch = {}
        if row.get('finish_time') is None:
            if entry and entry['time'] is not None:
                patch['finish_time'] = entry['time']
            elif entry and entry['pos'] is not None:
                reasons['official_missing_time'] += 1
        if row.get('margin') is None:
            if entry and entry['margin'] is not None:
                patch['margin'] = entry['margin']
            elif entry and entry['pos'] is not None:
                reasons['official_missing_margin'] += 1
        if patch:
            patches[row['runner_id']] = patch
    return patches, reasons


def apply_updates(supabase, patches, workers=6):
    """Partial-column upserts fail NOT NULL on the insert path; patch per row.

    Update-only by design: rerunning the script re-selects races that still
    have a null, so a failed row is retried on the next run and a filled row
    is never touched again. Retries here use exponential backoff (0.5/1/2s).
    """
    def _one(item):
        runner_id, patch = item
        last = None
        for attempt in range(4):
            try:
                supabase.table('race_runners').update(patch).eq(
                    'runner_id', runner_id).execute()
                return True
            except Exception as exc:  # transient PostgREST errors
                last = exc
                if attempt < 3:
                    time.sleep(0.5 * (2 ** attempt))
        print(f'    [WARN] update {runner_id} failed: {last}')
        return False

    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_one, item) for item in patches]
        for future in as_completed(futures):
            ok += 1 if future.result() else 0
    failed = len(patches) - ok
    print(f'    [OK] {ok}/{len(patches)} runner rows updated; {failed} failed (rerun to retry)')
    return ok, failed


def fmt_pct(part, whole):
    return f'{part / whole * 100:.1f}%' if whole else '-'


def build_report(payload):
    lines = []
    add = lines.append
    add(f"# 賽果缺欄原因／補值報表（{payload['generated_at'][:10]}）")
    add('')
    add('- R10：重抓 HKJC 官方賽果頁，只補 `race_runners.finish_time`／`margin` 的 null；'
        '一列都唔覆蓋已有值，亦唔改任何預測、賠率、權重或 flag。')
    add(f"- 範圍：{payload['scope']['start'] or '最早'} → {payload['scope']['end'] or '最新'}"
        f"；order={payload['scope']['order']}；max_races={payload['scope']['max_races'] or '不限'}"
        f"；dry_run={payload['scope']['dry_run']}。")
    add('')
    add('## 缺欄原因分類（逐場抓頁核實）')
    add('')
    add('| 月份 | 抓取場數 | 可補（importer 漏寫） | 官網冇值 | 舊格式缺欄 | 頁面錯誤／不符 | 已補欄位（time/margin） |')
    add('|---|---|---|---|---|---|---|')
    for month, d in payload['by_month'].items():
        add(f"| {month} | {d['races']} | {d['importer_gap']} | {d['official_missing']} | "
            f"{d['format_missing']} | {d['fetch_error']} | {d['patched_time']}/{d['patched_margin']} |")
    add('')
    add(f"- 合計：抓取 {payload['totals']['races']} 場；可補 {payload['totals']['importer_gap']} 場、"
        f"官網冇值 {payload['totals']['official_missing']} 場、舊格式缺欄 "
        f"{payload['totals']['format_missing']} 場、錯誤／不符 {payload['totals']['fetch_error']} 場。")
    add(f"- 寫入：finish_time {payload['totals']['patched_time']} 列、margin "
        f"{payload['totals']['patched_margin']} 列（其餘仍缺＝該馬官網本身無值）。")
    add(f"- 實際成功套用 {payload['applied_rows']} 列"
        + ('（dry-run：只核實、未寫入）' if payload['scope']['dry_run'] else
           f"；失敗 {payload['failed_rows']} 列（已退避重試 4 次，重跑可續補）。"))
    add(f"- 全庫剩餘 null：finish_time {payload['remaining_nulls']['finish_time']} 列、"
        f"margin {payload['remaining_nulls']['margin']} 列"
        "（= 官網冇值／頁面不符等未強填場次；重跑只會再選仍有 null 的場次）。")
    add('')
    add('## 覆蓋率（補值前 → 補值後，按月份）')
    add('')
    add('| 月份 | 馬數 | finish_time 前 | 後 | margin 前 | 後 |')
    add('|---|---|---|---|---|---|')
    for month, before in payload['coverage_before'].items():
        after = payload['coverage_after'].get(month, before)
        add(f"| {month} | {before['runners']} | {fmt_pct(before['finish_time'], before['runners'])} | "
            f"{fmt_pct(after['finish_time'], after['runners'])} | "
            f"{fmt_pct(before['margin'], before['runners'])} | "
            f"{fmt_pct(after['margin'], after['runners'])} |")
    add('')
    add('- 只處理判定為 importer 漏寫的場次；官網冇值與舊格式缺欄場次不會被強行填數。')
    add('- `speed_engine`／`finish_time_margin` flag 維持 off；margin 未達 70% 前 speed 只 display。')
    add('')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description='Backfill missing finish_time/margin (display only)')
    parser.add_argument('--start', default='2025-09-01')
    parser.add_argument('--end', default='2026-12-31')
    parser.add_argument('--venue', choices=['ST', 'HV'])
    parser.add_argument('--max-races', type=int, default=0)
    parser.add_argument('--order', choices=['newest', 'oldest'], default='newest')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--sleep-min', type=float, default=1.0)
    parser.add_argument('--sleep-max', type=float, default=2.0)
    parser.add_argument('--out-dir', default=os.path.join(ROOT, 'reports'))
    args = parser.parse_args()

    stamp = datetime.now(HKT).strftime('%Y-%m-%d')
    supabase = get_supabase()
    race_meta, runners = load_state(supabase)
    coverage_before = coverage_by_month(runners, race_meta)
    picks = select_races(race_meta, runners, args)
    print(f'[Load] {len(runners)} finished runners / {len(race_meta)} races; '
          f'{len(picks)} races in scope')

    by_month = defaultdict(lambda: {'races': 0, 'importer_gap': 0, 'official_missing': 0,
                                    'format_missing': 0, 'fetch_error': 0,
                                    'patched_time': 0, 'patched_margin': 0})
    totals = {'races': 0, 'importer_gap': 0, 'official_missing': 0,
              'format_missing': 0, 'fetch_error': 0, 'patched_time': 0, 'patched_margin': 0}
    all_patches = []
    errors = Counter()

    with httpx.Client(follow_redirects=True) as client:
        for i, (date, venue, race_no, rid, rows) in enumerate(picks, 1):
            month = date[:7]
            stats = by_month[month]
            stats['races'] += 1
            totals['races'] += 1
            html, error = fetch_results(client, date, venue, race_no)
            if error:
                stats['fetch_error'] += 1
                totals['fetch_error'] += 1
                errors[error] += 1
                print(f'[{i}/{len(picks)}] {rid} {error}')
            else:
                page, meta = parse_page(html)
                if meta:
                    key = 'format_missing' if meta['reason'] == 'format_missing' else 'fetch_error'
                    stats[key] += 1
                    totals[key] += 1
                    detail = ','.join(meta.get('columns') or [meta['reason']])
                    errors[detail] += 1
                    print(f'[{i}/{len(picks)}] {rid} {detail}')
                else:
                    patches, reasons = classify_race(rows, page)
                    if patches:
                        stats['importer_gap'] += 1
                        totals['importer_gap'] += 1
                    else:
                        stats['official_missing'] += 1
                        totals['official_missing'] += 1
                    for reason, count in reasons.items():
                        if reason.startswith('mismatch'):
                            stats['fetch_error'] += 1
                            totals['fetch_error'] += 1
                            errors[reason] += 1
                    for runner_id, patch in patches.items():
                        stats['patched_time'] += 1 if 'finish_time' in patch else 0
                        stats['patched_margin'] += 1 if 'margin' in patch else 0
                        totals['patched_time'] += 1 if 'finish_time' in patch else 0
                        totals['patched_margin'] += 1 if 'margin' in patch else 0
                        all_patches.append({'runner_id': runner_id, **patch})
                    print(f'[{i}/{len(picks)}] {rid} patches={len(patches)}')
            if i < len(picks):
                time.sleep(random.uniform(args.sleep_min, args.sleep_max))

    applied = 0
    failed = 0
    if all_patches and not args.dry_run:
        applied, failed = apply_updates(
            supabase, [(p['runner_id'], {k: v for k, v in p.items()
                                         if k != 'runner_id'})
                       for p in all_patches])
        patch_by_id = {p['runner_id']: p for p in all_patches}
        if applied:
            for row in runners:
                patch = patch_by_id.get(row['runner_id'])
                if patch:
                    row.update({k: v for k, v in patch.items() if k != 'runner_id'})
    coverage_after = coverage_by_month(runners, race_meta)
    remaining_time = sum(1 for r in runners if r.get('finish_time') is None)
    remaining_margin = sum(1 for r in runners if r.get('margin') is None)

    payload = {
        'generated_at': datetime.now(HKT).isoformat(),
        'scope': {'start': args.start, 'end': args.end, 'venue': args.venue,
                  'order': args.order, 'max_races': args.max_races, 'dry_run': args.dry_run},
        'by_month': dict(sorted(by_month.items())),
        'totals': totals,
        'applied_rows': applied,
        'failed_rows': failed,
        'remaining_nulls': {'finish_time': remaining_time, 'margin': remaining_margin},
        'coverage_before': coverage_before,
        'coverage_after': coverage_after,
        'errors': dict(errors.most_common(10)),
        'flags': {'finish_time_margin': False, 'speed_engine': False},
    }

    os.makedirs(args.out_dir, exist_ok=True)
    json_path = os.path.join(args.out_dir, f'missing_fields_{stamp}.json')
    with open(json_path, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    md_path = os.path.join(args.out_dir, f'missing_fields_{stamp}.md')
    with open(md_path, 'w', encoding='utf-8') as fh:
        fh.write(build_report(payload))
    print(f'[Write] {os.path.basename(md_path)} | {os.path.basename(json_path)}')

    try:
        retry_supabase(lambda: supabase.table('pipeline_status').upsert({
            'id': STATUS_ID,
            'last_run': datetime.now(HKT).isoformat(),
            'status_json': {'totals': totals, 'errors': payload['errors'],
                            'flags': payload['flags']},
        }, on_conflict='id').execute())
    except Exception as exc:
        print(f'[WARN] status not persisted: {exc}')
    return 0


if __name__ == '__main__':
    sys.exit(main())