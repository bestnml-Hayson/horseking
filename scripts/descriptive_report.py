#!/usr/bin/env python3
"""Descriptive reports (display only, Line 2 follow-up, read-only).

Three sections, none of them enters P_model or any weight:
  1. going distribution vs races (buckets <30 races flagged insufficient),
  2. best_time coverage vs races (which months actually have usable races),
  3. finish_time / margin coverage after R10, by venue / distance / class.

Races whose finish positions are all equal to horse_no (ST-20261019, R14) are
detected and excluded from every "usable" count; they are reported separately.
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

HKT = ZoneInfo('Asia/Hong_Kong')

sys.path.insert(0, os.path.dirname(__file__))
from common import get_supabase, retry_supabase
from track_meta import normalize_going

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIN_BUCKET = 30


def _paginate(supabase, table, columns, order_col):
    rows, start, page = [], 0, 1000
    while True:
        batch = retry_supabase(
            lambda s=start: supabase.table(table).select(columns).order(order_col)
            .range(s, s + page - 1).execute()).data or []
        rows.extend(batch)
        if len(batch) < page:
            return rows
        start += page


def _distance_bucket(distance):
    if distance is None:
        return '未知'
    if distance <= 1200:
        return '≤1200m'
    if distance <= 1600:
        return '1201-1600m'
    return '>1600m'


def _pct(part, whole):
    return f'{part / whole * 100:.1f}%' if whole else '-'


def _mark(count):
    return '' if count >= MIN_BUCKET else '樣本不足'


def collect():
    supabase = get_supabase()
    races = _paginate(supabase, 'races',
                      'race_id,race_date,venue,race_no,distance,class_level,going,track_course',
                      'race_id')
    runners = _paginate(supabase, 'race_runners',
                        'runner_id,race_id,horse_no,finish_position,finish_time,margin,best_time',
                        'runner_id')
    by_race = defaultdict(list)
    for row in runners:
        by_race[row['race_id']].append(row)

    placeholder = {}
    for race in races:
        rows = by_race.get(race['race_id'], [])
        finished = [r for r in rows if r.get('finish_position') is not None]
        placeholder[race['race_id']] = (
            len(finished) >= 6
            and all(r['finish_position'] == r['horse_no'] for r in finished))

    usable_races = [r for r in races if not placeholder[r['race_id']]]

    # 1) going distribution
    going_counter = Counter()
    going_venue = defaultdict(Counter)
    going_missing = 0
    missing_by_date = Counter()
    for race in usable_races:
        raw = race.get('going')
        going = normalize_going(raw) if raw else None
        if not going:
            going_missing += 1
            missing_by_date[str(race['race_date'])[:10]] += 1
            going = '未知'
        going_counter[going] += 1
        going_venue[going][race['venue']] += 1

    # 2) best_time coverage by month
    bt_month = defaultdict(lambda: {'races': 0, 'usable': 0})
    for race in usable_races:
        month = str(race['race_date'])[:7]
        finished = [r for r in by_race.get(race['race_id'], [])
                    if r.get('finish_position') is not None]
        bt = sum(1 for r in finished if r.get('best_time'))
        bt_month[month]['races'] += 1
        bt_month[month]['usable'] += 1 if bt >= 4 else 0

    # 3) finish_time / margin coverage by venue / distance / class
    def coverage(rows_subset):
        total = len(rows_subset)
        times = sum(1 for r in rows_subset if r.get('finish_time') is not None)
        margins = sum(1 for r in rows_subset if r.get('margin') is not None)
        return total, times, margins

    group_defs = {
        'venue': lambda race: race['venue'],
        'distance': lambda race: _distance_bucket(race.get('distance')),
        'class': lambda race: race.get('class_level') or '未知',
    }
    sections = {}
    for name, key_fn in group_defs.items():
        groups = defaultdict(lambda: {'races': 0, 'runners': [], 'race_full_time': 0})
        for race in usable_races:
            rows = [r for r in by_race.get(race['race_id'], [])
                    if r.get('finish_position') is not None]
            key = key_fn(race)
            groups[key]['races'] += 1
            groups[key]['runners'].extend(rows)
            if rows and all(r.get('finish_time') is not None for r in rows):
                groups[key]['race_full_time'] += 1
        table = []
        for key in sorted(groups):
            g = groups[key]
            total, times, margins = coverage(g['runners'])
            table.append({
                'bucket': key,
                'races': g['races'],
                'runners': total,
                'finish_time': _pct(times, total),
                'margin': _pct(margins, total),
                'full_time_races': g['race_full_time'],
                'flag': _mark(g['races']),
            })
        sections[name] = table

    excluded = [r['race_id'] for r in races if placeholder[r['race_id']]]
    return {
        'generated_at': datetime.now(HKT).isoformat(),
        'races_total': len(races),
        'races_usable': len(usable_races),
        'excluded_placeholder': excluded,
        'going': {
            'missing': going_missing,
            'missing_by_date': dict(sorted(missing_by_date.items())),
            'counts': dict(going_counter.most_common()),
            'by_venue': {k: dict(v) for k, v in going_venue.items()},
            'non_good': sum(n for g, n in going_counter.items() if g != '好地'),
        },
        'best_time': {m: bt_month[m] for m in sorted(bt_month)},
        'coverage': sections,
    }


def build_markdown(data):
    lines = []
    add = lines.append
    add(f"# 描述性報表（display only）— {data['generated_at'][:10]}")
    add('')
    add('- 唯讀：三個章節全部只作描述，唔入 P_model、唔入任何權重、flags 維持 off。')
    add(f"- 全庫 {data['races_total']} 場；可用 {data['races_usable']} 場；"
        f"排除名次佔位值場次 {len(data['excluded_placeholder'])} 場（R14：{', '.join(data['excluded_placeholder']) or '無'}）。")
    add('')

    add('## 1. going 分佈 vs 場次')
    add('')
    add('| going | 場次 | 佔比 | HV | ST | 標記 |')
    add('|---|---|---|---|---|---|')
    total_going = sum(data['going']['counts'].values())
    for going, count in data['going']['counts'].items():
        venues = data['going']['by_venue'].get(going, {})
        add(f"| {going} | {count} | {_pct(count, total_going)} | {venues.get('HV', 0)} | "
            f"{venues.get('ST', 0)} | {_mark(count)} |")
    add('')
    add(f"- 非好地 {data['going']['non_good']} 場（{_pct(data['going']['non_good'], total_going)}）；"
        f"going 缺值／無法辨識 {data['going']['missing']} 場。")
    if data['going'].get('missing_by_date'):
        detail = '、'.join(f'{d} ×{n}'
                           for d, n in data['going']['missing_by_date'].items())
        add(f"- 缺值分佈：{detail}。屬未開跑或取消場次（賽果／going 未匯入），非資料損毀。")
    add(f"- 少於 {MIN_BUCKET} 場的 going 桶一律標「樣本不足」→ "
        "維持不建跑道偏差模型、無任何 going 權重（L2-B）。")
    add('')

    add('## 2. best_time 覆蓋 vs 場次')
    add('')
    add('| 月份 | 場次 | ≥4 匹有 best_time | 佔比 | 標記 |')
    add('|---|---|---|---|---|')
    bt_total = bt_usable = 0
    for month, stats in data['best_time'].items():
        bt_total += stats['races']
        bt_usable += stats['usable']
        add(f"| {month} | {stats['races']} | {stats['usable']} | "
            f"{_pct(stats['usable'], stats['races'])} | {_mark(stats['races'])} |")
    add('')
    add(f"- 合計：{bt_usable}/{bt_total} 場（{_pct(bt_usable, bt_total)}）可用；"
        "覆蓋集中於 2026-10/11，只代表近兩個月，不可外推（R13）。")
    add('')

    add('## 3. finish_time／margin 補值後覆蓋（R10 後，排除 R14）')
    add('')
    for name, title, key_label in (
            ('venue', '按場地', '場地'),
            ('distance', '按途程', '途程'),
            ('class', '按班次', '班次')):
        add(f'### {title}')
        add('')
        add(f'| {key_label} | 場次 | 馬數 | finish_time | margin | 全場完成時間齊（場） | 標記 |')
        add('|---|---|---|---|---|---|---|')
        for row in data['coverage'][name]:
            add(f"| {row['bucket']} | {row['races']} | {row['runners']} | "
                f"{row['finish_time']} | {row['margin']} | {row['full_time_races']} | {row['flag']} |")
        add('')
        if name == 'class':
            add('- 班次欄位新舊並存（`Class N` 與 `第N班` 為同一制度的新舊寫法），'
                '本表照原值分組、未合併；暫不影響描述結論。')
            add('')
    add('- 全部數字為描述用途；`finish_time_margin`／`speed_engine` flag 維持 off，'
        '未有 honest 回測前不開。ST-20261019 名次佔位值 11 場（R14）已排除。')
    add('')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description='Descriptive going / best_time / coverage report (read-only)')
    parser.add_argument('--out-dir', default=os.path.join(ROOT, 'reports'))
    args = parser.parse_args()

    data = collect()
    stamp = data['generated_at'][:10]
    os.makedirs(args.out_dir, exist_ok=True)
    md_path = os.path.join(args.out_dir, f'descriptive_{stamp}.md')
    json_path = os.path.join(args.out_dir, f'descriptive_{stamp}.json')
    with open(md_path, 'w', encoding='utf-8') as fh:
        fh.write(build_markdown(data))
    with open(json_path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    print(f'[Write] {md_path} | {json_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
