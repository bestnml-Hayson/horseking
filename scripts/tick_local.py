#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/tick_local.py
One race-day tick on this machine: asks tick_gate.decide() what the database needs,
then runs those phases in-process.

Why local: this account's GitHub Actions scheduler delivers roughly two runs a day
for a */30 cron and lands them 3-8 h late, so odds and same-night results keep
missing their windows. Windows Task Scheduler fires every 15 minutes; the Actions
tick stays as the backup for when this machine is off.

Usage:
  python scripts/tick_local.py             # decide and do the work
  python scripts/tick_local.py --dry-run   # decide and log, no writes
"""
import os
import sys
import argparse

if sys.stdout is None:  # running under pythonw.exe from Task Scheduler
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

sys.path.insert(0, os.path.dirname(__file__))

import auto_pilot  # wraps stdout as utf-8; must happen before the tee below
import tick_health
from datetime import datetime

LOG_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'logs', 'tick_local.log'))
MAX_LOG_BYTES = 512 * 1024

_phase_errors = []


class Tee:
    def __init__(self, stream, fh):
        self.stream = stream
        self.fh = fh

    def write(self, data):
        for target in (self.stream, self.fh):
            try:
                target.write(data)
            except Exception:
                pass
        return len(data)

    def flush(self):
        for target in (self.stream, self.fh):
            try:
                target.flush()
            except Exception:
                pass


def open_log():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > MAX_LOG_BYTES:
        os.replace(LOG_PATH, LOG_PATH + '.1')
    return open(LOG_PATH, 'a', encoding='utf-8', buffering=1)


def run_phase(name: str, fn) -> bool:
    print(f"\n--- {name}")
    try:
        fn()
        return True
    except Exception as e:
        message = f'{name}: {e}'
        print(f"[ERROR] {message}")
        _phase_errors.append(message)
        return False


def tick(dry_run: bool = False) -> int:
    import tick_gate
    from common import get_supabase

    if not tick_gate.URL or not tick_gate.KEY:
        print('[TICK] no Supabase credentials — nothing to do')
        return 1

    now = tick_gate.clock_now()
    today = now.strftime('%Y-%m-%d')
    d = tick_gate.decide(now, today)
    if d['close_captures'] and not dry_run:
        tick_gate.record_close_capture(today, d['close_captures'], d['close_live'])
    print(f"[TICK] {now.strftime('%Y-%m-%d %H:%M')} HKT — odds={d['odds']} "
          f"archive={d['archive']} discover={d['discover']} integrity={d['integrity_work']} "
          f"({d['reason']})")

    supabase = get_supabase()
    failures = 0
    window = tick_health.race_window(supabase, today)
    previous_health = tick_health.begin(supabase, now, window, dry_run=dry_run)
    arm = previous_health.get('arm')

    try:
        if d['discover']:
            def _discover():
                upcoming = auto_pilot.discover_upcoming_race_days(lookahead_days=7)
                scraped = auto_pilot.scrape_new_race_days(supabase, upcoming, dry_run=dry_run)
                print(f"  [Discover] {len(upcoming)} race days checked, {scraped} scraped")
                if not dry_run:
                    tick_gate.mark_discovery_attempt(today)

            failures += not run_phase('Phase 1: discover race days', _discover)

        if d['odds']:
            failures += not run_phase(
                'Phase 1.5: inject live odds',
                lambda: auto_pilot.inject_odds_for_upcoming_races(supabase, dry_run=dry_run))

        if d['archive']:
            def _archive():
                unfinished = auto_pilot.find_unfinished_past_races(supabase)
                archived, reviewed = auto_pilot.archive_past_races(supabase, unfinished, dry_run=dry_run)
                print(f"  [Archive] {archived} races archived, {reviewed} AI reviews")
                if d['stale_wait'] and not dry_run:
                    tick_gate.mark_attempt(tick_gate.STALE_MARKER_ID, today)

            failures += not run_phase('Phase 2: archive results + AI review', _archive)

        if d['integrity_work']:
            def _integrity():
                import backfill_results
                from playwright.sync_api import sync_playwright
                recovered = 0
                with sync_playwright() as p:
                    browser, page = backfill_results.open_page(p)
                    for m in d['integrity']:
                        nos = m['races'] or backfill_results.broken_race_nos(
                            supabase, m['race_date'], m['venue'])
                        if not nos:
                            print(f"  {m['race_date']} {m['venue']}: already complete")
                            continue
                        recovered += backfill_results.refill_meeting(
                            supabase, page, m['race_date'], m['venue'], nos)
                    browser.close()
                print(f"  [Integrity] {recovered} runner rows recovered")
                if not dry_run:
                    # One attempt per calendar day, whatever the outcome — a card HKJC
                    # has stopped publishing would otherwise be re-scraped every 15 min.
                    tick_gate.mark_attempt(tick_gate.INTEGRITY_MARKER_ID, today)

            failures += not run_phase('Phase 3: refill purged runner rows', _integrity)

        # Runs on every tick, idle ones included. The check itself only writes once
        # the last race is 60 min past the off and is idempotent, so a tick that
        # starts after the window closed catches up without anyone typing --force.
        def _postrace():
            import snapshot_postrace_check as P
            outcome = P.run_for_today(supabase, dry_run=dry_run)
            print(f"  [PostRace] snapshot completeness: {outcome}")

        failures += not run_phase('Phase 4: post-race snapshot completeness', _postrace)

        # Night-before power arm / after-last-race restore (approved option b).
        # Runs after the data phases so an arm failure never blocks collection.
        arm = tick_health.manage_power_for_tick(
            supabase, previous_health.get('arm'), now, dry_run=dry_run)
        if arm and arm.get('state'):
            print(f"  [TickHealth] power arm: state={arm.get('state')} "
                  f"armed_for={arm.get('armed_for')} restore_at={arm.get('restore_at')}")

        return 1 if failures else 0
    except Exception as e:
        failures += 1
        _phase_errors.append(f'unhandled: {e}')
        raise
    finally:
        tick_health.finish(
            supabase, previous_health, now, tick_gate.clock_now(), failures,
            last_error=_phase_errors[-1] if _phase_errors else None,
            window=window, arm=arm, dry_run=dry_run)


def main() -> int:
    parser = argparse.ArgumentParser(description='Local race-day tick')
    parser.add_argument('--dry-run', action='store_true', help='Decide and log, no writes')
    args = parser.parse_args()

    sys.stdout = Tee(sys.stdout, open_log())
    start = datetime.now()
    held = tick_health.hold_awake()
    try:
        return tick(dry_run=args.dry_run)
    finally:
        tick_health.release_awake(held)
        print(f"[TICK] elapsed {(datetime.now() - start).total_seconds():.1f}s\n")
        sys.stdout.flush()


if __name__ == '__main__':
    sys.exit(main())
