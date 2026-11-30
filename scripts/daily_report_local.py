#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Local 05:00 snapshot completeness report (backup for the GitHub cleanup cron).

GitHub Actions has been delivering the 05:00 HKT cron hours late, so the same
report also runs here. Every run appends to logs/daily_report.log; a failure
logs the traceback and exits non-zero, so Task Scheduler's LastTaskResult is
never silently zero.

Usage:
  python scripts/daily_report_local.py
"""
import os
import sys
import traceback
from datetime import datetime

if sys.stdout is None:  # running under pythonw.exe from Task Scheduler
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

sys.path.insert(0, os.path.dirname(__file__))

import odds_snapshot_report as R

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(ROOT, 'logs', 'daily_report.log')
MAX_LOG_BYTES = 512 * 1024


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


def main() -> int:
    log = open_log()
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = Tee(old_out or sys.__stdout__, log)
    sys.stderr = Tee(old_err or sys.__stderr__, log)
    start = datetime.now()
    print(f"[DailyReport] start {start.strftime('%Y-%m-%d %H:%M:%S')}")
    try:
        out, report, progress = R.generate_report()
        print(f"[DailyReport] {len(report['races'])} races, "
              f"complete {progress['complete_pre_race_races']}/{progress['target']} -> {out}")
        return 0
    except Exception as e:
        traceback.print_exc()
        print(f'[DailyReport] FAILED: {e}')
        return 1
    finally:
        print(f'[DailyReport] elapsed {(datetime.now() - start).total_seconds():.1f}s\n')
        sys.stdout, sys.stderr = old_out, old_err
        log.close()


if __name__ == '__main__':
    sys.exit(main())
