#!/usr/bin/env python3
"""Post-race odds-snapshot completeness check (P1, read-only + report).

Runs after the last race of a meeting (tick Phase 4, once per day) and answers:
  * how many of today's races carry all four buckets (open/60m/15m/close),
  * for each missing bucket: 未到時（window not elapsed yet）、未開價（no valid
    price at all before the off）or scraper 失敗（window elapsed, no capture）,
  * whether the recomputed store-wide X/50 count matches the stored
    `pipeline_status.odds_snapshot_progress` counter (increment check).

It never writes predictions, odds rows, weights or flags; the only writes are
the markdown report and one `pipeline_status` summary row.

Usage:
  python scripts/snapshot_postrace_check.py                 # today, writes once settled
  python scripts/snapshot_postrace_check.py --dry-run       # print, no writes
  python scripts/snapshot_postrace_check.py --date 2026-11-29 --force
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HKT = ZoneInfo('Asia/Hong_Kong')

sys.path.insert(0, os.path.dirname(__file__))
from common import get_supabase, retry_supabase
import odds_snapshots as O
import tick_gate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUS_ID = 'snapshot_postrace_check'
PROGRESS_ID = O.PROGRESS_ID
RESULT_BUFFER_MIN = 60
BUCKETS = O.BUCKETS


def race_start(race):
    date_str, race_time = race.get('race_date'), race.get('race_time')
    if not date_str or not race_time:
        return None
    try:
        hour, minute = (int(x) for x in str(race_time).split(':')[:2])
        day = datetime.strptime(str(date_str)[:10], '%Y-%m-%d')
    except (TypeError, ValueError):
        return None
    return day.replace(hour=hour, minute=minute, tzinfo=HKT)


def bucket_deadline(start):
    """Last moment a bucket can still be captured (bucket edges of O.snapshot_bucket)."""
    if start is None:
        return {}
    return {
        'open': start - timedelta(minutes=60),
        '60m': start - timedelta(minutes=15),
        '15m': start - timedelta(minutes=5),
        'close': start,
    }


def _valid(row):
    return O._valid_row(row)


def _presence(rows):
    presence = defaultdict(set)
    for row in rows:
        bucket = row.get('snapshot_type')
        if bucket in BUCKETS and _valid(row):
            presence[row.get('race_id')].add(bucket)
    return presence


def analyse(races, rows, now):
    """Per-race bucket status plus the missing-bucket reason classification."""
    presence = _presence(rows)
    by_race = defaultdict(list)
    for row in rows:
        if _valid(row):
            by_race[row.get('race_id')].append(row)

    entries = []
    for race in races:
        rid = race['race_id']
        start = race_start(race)
        deadlines = bucket_deadline(start)
        valid = by_race.get(rid, [])
        present = presence.get(rid, set())
        missing = [b for b in BUCKETS if b not in present]
        reason = {}
        for bucket in missing:
            if not valid and (start is None or now < start):
                reason[bucket] = '未開價'
            elif deadlines.get(bucket) is None or now < deadlines[bucket]:
                reason[bucket] = '未到時'
            else:
                reason[bucket] = 'scraper失敗'
        stamps = sorted(str(r.get('available_at')) for r in valid if r.get('available_at'))
        counts = Counter(r.get('snapshot_type') for r in valid)
        entries.append({
            'race_id': rid,
            'venue': race.get('venue'),
            'race_no': race.get('race_no'),
            'race_time': race.get('race_time'),
            'is_finished': race.get('is_finished'),
            'present': [b for b in BUCKETS if b in present],
            'missing': missing,
            'reason': reason,
            'rows_by_bucket': {b: counts.get(b, 0) for b in BUCKETS},
            'first_capture': stamps[0] if stamps else None,
            'last_capture': stamps[-1] if stamps else None,
            'complete': not missing,
        })
    return entries


def summarise(entries):
    reasons = Counter()
    missing_buckets = Counter()
    for entry in entries:
        for bucket in entry['missing']:
            missing_buckets[bucket] += 1
            reasons[entry['reason'][bucket]] += 1
    return {
        'races': len(entries),
        'complete': sum(1 for e in entries if e['complete']),
        'partial': sum(1 for e in entries if not e['complete']),
        'missing_bucket_counts': dict(missing_buckets),
        'reason_counts': dict(reasons),
    }


def store_totals(rows):
    presence = _presence(rows)
    missing_counts = Counter()
    complete = 0
    for buckets in presence.values():
        missing = [b for b in BUCKETS if b not in buckets]
        if missing:
            missing_counts['缺 ' + '/'.join(missing)] += 1
        else:
            complete += 1
    return {
        'races': len(presence),
        'complete': complete,
        'partial': len(presence) - complete,
        'missing_reason_counts': dict(missing_counts),
        'target': O.TARGET_COMPLETE_RACES,
    }


def counter_status(stored, recomputed):
    if stored is None:
        return {'stored': None, 'recomputed': recomputed, 'delta': None,
                'ok': False, 'label': '未有已存計數（先跑 log_progress）'}
    delta = recomputed - stored
    if delta == 0:
        return {'stored': stored, 'recomputed': recomputed, 'delta': 0,
                'ok': True, 'label': '一致'}
    if delta > 0:
        return {'stored': stored, 'recomputed': recomputed, 'delta': delta,
                'ok': False, 'label': f'應遞增但未同步（+{delta}，需重跑 log_progress）'}
    return {'stored': stored, 'recomputed': recomputed, 'delta': delta,
            'ok': False, 'label': f'倒退 {delta}（查資料是否被清）'}


def all_settled(races, now):
    """Every race finished, or past the off + result buffer (void/late results)."""
    if not races:
        return False
    for race in races:
        if race.get('is_finished') is True:
            continue
        start = race_start(race)
        if start is None or now < start + timedelta(minutes=RESULT_BUFFER_MIN):
            return False
    return True


def load_races(supabase, date):
    return retry_supabase(
        lambda: supabase.table('races')
        .select('race_id,race_date,venue,race_no,race_time,is_finished')
        .eq('race_date', date).order('race_no').execute()).data or []


def load_status(supabase):
    try:
        resp = retry_supabase(
            lambda: supabase.table('pipeline_status').select('status_json,last_run')
            .eq('id', STATUS_ID).execute())
        rows = resp.data or []
        if not rows:
            return {}
        status = dict(rows[0].get('status_json') or {})
        if rows[0].get('last_run'):
            # The row column is rewritten on every upsert; an embedded copy can be
            # stale from a previous heartbeat, so the column always wins.
            status['last_run'] = rows[0]['last_run']
        return status
    except Exception as exc:
        print(f'[WARN] postrace status unreadable: {exc}')
        return {}


def _since_last_check(status, now, minutes):
    stamp = status.get('last_checked')
    if not stamp:
        return None
    try:
        when = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=HKT)
    return (now - when).total_seconds() / 60 >= minutes


def write_heartbeat(supabase, now, date, outcome, base_status=None, min_gap_min=30):
    """Prove Phase 4 is alive without touching attempted_date or the counter."""
    base = dict(base_status or {})
    if outcome != 'done' and _since_last_check(base, now, min_gap_min) is False:
        return
    base.update({
        'last_checked': now.isoformat(),
        'heartbeat_outcome': outcome,
        'heartbeat_date': date,
    })
    base.pop('last_run', None)
    retry_supabase(lambda: supabase.table('pipeline_status').upsert({
        'id': STATUS_ID,
        'last_run': now.isoformat(),
        'status_json': base,
    }, on_conflict='id').execute())


def load_stored_progress(supabase):
    try:
        resp = retry_supabase(
            lambda: supabase.table('pipeline_status').select('status_json')
            .eq('id', PROGRESS_ID).execute())
        rows = resp.data or []
        return (rows[0].get('status_json') or {}) if rows else {}
    except Exception as exc:
        print(f'[WARN] stored snapshot progress unreadable: {exc}')
        return {}


def collect(supabase, date, now, races=None):
    races = races if races is not None else load_races(supabase, date)
    if not races:
        return None
    rows, store = O.fetch_snapshot_rows(supabase)
    today_ids = {r['race_id'] for r in races}
    entries = analyse(races, [r for r in rows if r.get('race_id') in today_ids], now)
    totals = store_totals(rows)
    stored = load_stored_progress(supabase)
    stored_complete = stored.get('complete_pre_race_races')
    return {
        'date': date,
        'generated_at': now.isoformat(),
        'store': store,
        'settled': all_settled(races, now),
        'today': summarise(entries),
        'entries': entries,
        'store_totals': totals,
        'stored_progress': {
            'complete_pre_race_races': stored_complete,
            'partial_races': stored.get('partial_races'),
            'missing_reason_counts': stored.get('missing_reason_counts') or {},
        },
        'counter': counter_status(stored_complete, totals['complete']),
    }


def _hhmm(stamp):
    if not stamp:
        return '-'
    text = str(stamp)
    return text[11:16] if len(text) >= 16 else text


def build_markdown(summary):
    lines = []
    add = lines.append
    today = summary['today']
    counter = summary['counter']
    add(f"# 賽後快照完整性檢查 — {summary['date']}")
    add('')
    add('- 唯讀：只寫本報表與一條 `pipeline_status` 摘要；不改賠率、預測、權重、flag。')
    add(f"- 產生：{summary['generated_at'][:16]} HKT；store={summary['store']}；"
        f"全部場次已結算={summary['settled']}。")
    add('')
    add('## 今日總覽')
    add('')
    add(f"- 場次 {today['races']}；四 bucket 齊 {today['complete']} 場；partial {today['partial']} 場。")
    add(f"- 全庫 recomputed：{summary['store_totals']['complete']}/{summary['store_totals']['target']}"
        f"；stored：{counter['stored']}（Δ={counter['delta']}，{counter['label']}）。")
    if today['missing_bucket_counts']:
        missing = '、'.join(f"{b}×{n}" for b, n in today['missing_bucket_counts'].items())
        add(f"- 今日缺 bucket：{missing}。")
    if today['reason_counts']:
        reasons = '、'.join(f"{r} {n}" for r, n in today['reason_counts'].items())
        add(f"- 今日缺因：{reasons}。")
    add('')
    add('## 今日逐場')
    add('')
    add('| 場次 | 開跑 | 結果 | 已齊 | 缺 | 缺因 | 賠率列數（open/60m/15m/close） | 首／末 capture |')
    add('|---|---|---|---|---|---|---|')
    for entry in summary['entries']:
        present = '/'.join(entry['present']) or '-'
        missing = '/'.join(entry['missing']) or '-'
        reason = '、'.join(f"{b}:{entry['reason'][b]}" for b in entry['missing']) or '-'
        counts = entry['rows_by_bucket']
        count_txt = '/'.join(str(counts[b]) for b in BUCKETS)
        result = '已完賽' if entry['is_finished'] is True else '未完賽'
        add(f"| {entry['venue']}-{entry['race_no']:02d} | {entry['race_time'] or '-'} | {result} | "
            f"{present} | {missing} | {reason} | {count_txt} | "
            f"{_hhmm(entry['first_capture'])}／{_hhmm(entry['last_capture'])} |")
    add('')
    add('## 全庫計數核對')
    add('')
    add(f"- stored `complete_pre_race_races`：{counter['stored']}；recomputed："
        f"{counter['recomputed']}；判定：**{counter['label']}**。")
    stored_missing = summary['stored_progress'].get('missing_reason_counts') or {}
    if stored_missing:
        add(f"- stored missing_reason：{json.dumps(stored_missing, ensure_ascii=False)}。")
    add(f"- recomputed missing_reason（全庫）："
        f"{json.dumps(summary['store_totals']['missing_reason_counts'], ensure_ascii=False)}。")
    add('')
    add('- 判讀：`未到時`＝該 bucket 窗口未結束（正常，賽後檢查時應為 0）；'
        '`未開價`＝開跑前完全冇有效賠率；`scraper失敗`＝窗口已過仍冇 capture，需查 tick／scraper。')
    add('- 全部 flag 維持 off；本檢查不產生任何模型輸入。')
    add('')
    return '\n'.join(lines) + '\n'


def persist(supabase, summary, path, base_status=None):
    status = dict(base_status or {})
    status.update({
        'attempted_date': summary['date'],
        'outcome': 'done',
        'last_checked': summary['generated_at'],
        'heartbeat_outcome': 'done',
        'date': summary['date'],
        'complete_pre_race_races': summary['store_totals']['complete'],
        'today': summary['today'],
        'counter': summary['counter'],
        'store': summary['store'],
        'report': os.path.basename(path) if path else None,
    })
    status.pop('last_run', None)
    retry_supabase(lambda: supabase.table('pipeline_status').upsert({
        'id': STATUS_ID,
        'last_run': summary['generated_at'],
        'status_json': status,
    }, on_conflict='id').execute())


def execute(supabase, date, now, out_dir, dry_run=False, write=True,
            races=None, base_status=None):
    summary = collect(supabase, date, now, races=races)
    if summary is None:
        return None
    markdown = build_markdown(summary)
    if dry_run:
        print(markdown)
        return summary
    path = None
    if write:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"snapshot_postrace_{date}.md")
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(markdown)
        persist(supabase, summary, path, base_status=base_status)
    print(markdown)
    print(f"[PostRace] {date}: complete {summary['today']['complete']}/"
          f"{summary['today']['races']} today; store {summary['store_totals']['complete']}/"
          f"{summary['store_totals']['target']} ({summary['counter']['label']})"
          + (f' -> {path}' if path else ''))
    return summary


def _attempt(supabase, date, now, status, dry_run, heartbeat):
    races = load_races(supabase, date)
    if not races:
        return 'no_races'
    if not all_settled(races, now):
        if heartbeat and not dry_run:
            write_heartbeat(supabase, now, date, 'not_settled', base_status=status)
        return 'not_settled'
    execute(supabase, date, now, os.path.join(ROOT, 'reports'),
            dry_run=dry_run, races=races, base_status=status)
    return 'done'


def run_for_today(supabase, now=None, dry_run=False):
    """Tick hook: run on every tick so a missed post-race check catches up.

    Today's card is checked first. When today's check cannot run yet (no card,
    or races still open), yesterday is checked too, so a machine that was off
    all evening still produces last night's report on the next start.
    """
    now = now or tick_gate.clock_now()
    today = now.strftime('%Y-%m-%d')
    status = load_status(supabase)
    if status.get('attempted_date') == today:
        return 'already'
    outcome = _attempt(supabase, today, now, status, dry_run, heartbeat=True)
    if outcome == 'done':
        return 'done'
    yesterday = (now - timedelta(days=1)).strftime('%Y-%m-%d')
    if status.get('attempted_date') != yesterday:
        backfill = _attempt(supabase, yesterday, now, status, dry_run, heartbeat=False)
        if backfill == 'done':
            return f'{outcome};yesterday:done'
    return outcome


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Post-race odds-snapshot completeness check (read-only by default).')
    parser.add_argument('--date', help='race date YYYY-MM-DD (default: today HKT)')
    parser.add_argument('--out-dir', default=os.path.join(ROOT, 'reports'))
    parser.add_argument('--dry-run', action='store_true', help='print only; no file/status writes')
    parser.add_argument('--force', action='store_true',
                        help='write even when not settled or already checked today')
    args = parser.parse_args(argv)

    now = tick_gate.clock_now()
    date = args.date or now.strftime('%Y-%m-%d')
    supabase = get_supabase()
    status = load_status(supabase)
    if not args.force and not args.dry_run and status.get('attempted_date') == date:
        print(f'[PostRace] {date}: already checked (use --force to rerun)')
        return 0

    races = load_races(supabase, date)
    if not races:
        print(f'[PostRace] {date}: no races')
        return 0
    settled = all_settled(races, now)
    write = settled or args.force
    if not write and not args.dry_run:
        print(f'[PostRace] {date}: not settled yet ({len(races)} races); printing only')
        args.dry_run = True
    execute(supabase, date, now, args.out_dir, dry_run=args.dry_run, write=write,
            races=races, base_status=status)
    return 0


if __name__ == '__main__':
    sys.exit(main())
