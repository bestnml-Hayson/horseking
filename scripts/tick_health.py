#!/usr/bin/env python3
"""Local tick health heartbeat (tick reliability, approved 2026-11-30).

Task Scheduler cannot report a run that never started, so this module only
describes ticks that did start: outcome, failures, duration, and the gap since
the previous finish. A gap is only judged on race days and only when both
ticks fall inside the card's active window (first off -4 h to last off +2 h),
so overnight sleep never raises a false alarm. The daily 05:00 report turns
red on >=3 consecutive failures or an in-window gap > 2x the 15-minute
interval.

Writes exactly one pipeline_status row (`tick_health`); never touches model
output, odds, weights or flags.
"""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
from common import retry_supabase

HKT = ZoneInfo('Asia/Hong_Kong')
HEALTH_ID = 'tick_health'
FAIL_THRESHOLD = 3
INTERVAL_MIN = 15
WINDOW_LEAD_HOURS = 4
WINDOW_TAIL_HOURS = 2
ERROR_MAX_CHARS = 300

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _parse(value):
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=HKT)


def window_from_times(times, date_str):
    """Race-day active window from the card's off times; None without any."""
    stamps = []
    try:
        day = datetime.strptime(str(date_str)[:10], '%Y-%m-%d')
    except ValueError:
        return None
    for text in times or []:
        try:
            hour, minute = (int(x) for x in str(text).split(':')[:2])
        except (TypeError, ValueError):
            continue
        stamps.append(day.replace(hour=hour, minute=minute, tzinfo=HKT))
    if not stamps:
        return None
    return (min(stamps) - timedelta(hours=WINDOW_LEAD_HOURS),
            max(stamps) + timedelta(hours=WINDOW_TAIL_HOURS))


def _in_window(previous_finished, started, window):
    if window is None or previous_finished is None or started is None:
        return False
    return window[0] <= previous_finished <= window[1] and window[0] <= started <= window[1]


def build_health(previous, started, finished, failures, last_error=None,
                 interval_min=INTERVAL_MIN, window=None):
    """Next health record; pure so the red rules stay testable with a fixed clock."""
    prev = dict(previous or {})
    day = started.strftime('%Y-%m-%d')
    previous_finished = (_parse(prev.get('last_tick_finished'))
                         or _parse(prev.get('last_tick_started')))
    gap = (round((started - previous_finished).total_seconds() / 60, 1)
           if previous_finished else None)

    max_gap = prev.get('max_gap_minutes')
    max_at = prev.get('max_gap_at')
    last_day = prev.get('last_day')
    last_day_max = prev.get('last_day_max_gap_minutes')
    last_day_at = prev.get('last_day_max_gap_at')
    if prev.get('day') and prev.get('day') != day:
        last_day = prev['day']
        last_day_max = max_gap
        last_day_at = max_at
        max_gap, max_at = None, None
    if _in_window(previous_finished, started, window) and gap is not None:
        if max_gap is None or gap > max_gap:
            max_gap, max_at = gap, started.isoformat()

    consecutive = (prev.get('consecutive_failures') or 0) + 1 if failures else 0
    reasons = []
    if consecutive >= FAIL_THRESHOLD:
        reasons.append(f'連續 {consecutive} 次 tick 失敗')
    if max_gap is not None and max_gap > 2 * interval_min:
        reasons.append(f'賽日心跳斷檔 {max_gap:.0f} 分鐘（>2×{interval_min}）')

    return {
        'day': day,
        'last_tick_started': started.isoformat(),
        'last_tick_finished': finished.isoformat(),
        'outcome': 'ok' if not failures else 'failed',
        'failures': failures,
        'duration': round((finished - started).total_seconds(), 1),
        'consecutive_failures': consecutive,
        'last_error': (str(last_error)[:ERROR_MAX_CHARS]
                       if failures and last_error else None),
        'gap_minutes': gap,
        'max_gap_minutes': max_gap,
        'max_gap_at': max_at,
        'last_day': last_day,
        'last_day_max_gap_minutes': last_day_max,
        'last_day_max_gap_at': last_day_at,
        'interval_min': interval_min,
        'race_day': window is not None,
        'alert': bool(reasons),
        'alert_reason': '；'.join(reasons) or None,
        'updated_at': finished.isoformat(),
    }


def load_health(supabase):
    try:
        resp = retry_supabase(
            lambda: supabase.table('pipeline_status').select('status_json')
            .eq('id', HEALTH_ID).execute())
        rows = resp.data or []
        return dict(rows[0].get('status_json') or {}) if rows else {}
    except Exception as e:
        print(f'[TickHealth] WARN health unreadable: {e}')
        return {}


def save_health(supabase, health, now):
    try:
        retry_supabase(lambda: supabase.table('pipeline_status').upsert({
            'id': HEALTH_ID,
            'last_run': now.isoformat(),
            'status_json': health,
        }, on_conflict='id').execute())
    except Exception as e:
        print(f'[TickHealth] WARN health not persisted: {e}')


def race_window(supabase, date_str):
    try:
        rows = retry_supabase(
            lambda: supabase.table('races').select('race_time')
            .eq('race_date', date_str).execute()).data or []
    except Exception as e:
        print(f'[TickHealth] WARN race times unreadable: {e}')
        return None
    return window_from_times([r.get('race_time') for r in rows], date_str)


def begin(supabase, started, window, dry_run=False):
    """Stamp the start so a killed process still leaves evidence; returns prior state."""
    previous = load_health(supabase)
    if dry_run:
        return previous
    marked = dict(previous)
    marked.update({
        'day': started.strftime('%Y-%m-%d'),
        'last_tick_started': started.isoformat(),
        'outcome': 'running',
        'race_day': window is not None,
        'updated_at': started.isoformat(),
    })
    save_health(supabase, marked, started)
    return previous


def finish(supabase, previous, started, finished, failures, last_error=None,
           window=None, dry_run=False):
    if dry_run:
        return None
    health = build_health(previous, started, finished, failures, last_error,
                          window=window)
    save_health(supabase, health, finished)
    if health['alert']:
        print(f"[TickHealth] ALERT: {health['alert_reason']}")
    return health


def hold_awake(kernel32=None, platform=None):
    """Keep Windows from sleeping while the tick runs; release in a finally."""
    if (platform or sys.platform) != 'win32':
        return False
    try:
        api = kernel32
        if api is None:
            import ctypes
            api = ctypes.windll.kernel32
        if api.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
            return True
        print('[TickHealth] SetThreadExecutionState refused')
    except Exception as e:
        print(f'[TickHealth] SetThreadExecutionState failed: {e}')
    return False


def release_awake(held, kernel32=None):
    if not held:
        return False
    try:
        api = kernel32
        if api is None:
            import ctypes
            api = ctypes.windll.kernel32
        api.SetThreadExecutionState(ES_CONTINUOUS)
        return True
    except Exception as e:
        print(f'[TickHealth] SetThreadExecutionState restore failed: {e}')
        return False
