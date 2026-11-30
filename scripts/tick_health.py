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
import locale
import os
import re
import subprocess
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

ARM_START_HOUR = 22
ARM_END_HOUR = 23
RESTORE_LATEST = (23, 30)
DEFAULT_STANDBY_AC_MIN = 30
DEFAULT_HIBERNATE_AC_MIN = 180

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

_POWER_QUERY = {
    'standby_ac_min': ('STANDBYIDLE', 'standby-timeout-ac'),
    'hibernate_ac_min': ('HIBERNATEIDLE', 'hibernate-timeout-ac'),
}
_TIMEOUT_RE = re.compile(r'AC[^0-9]*0x([0-9a-fA-F]+)')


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
                 interval_min=INTERVAL_MIN, window=None, arm=None):
    """Next health record; pure so the red rules stay testable with a fixed clock."""
    prev = dict(previous or {})
    day = started.strftime('%Y-%m-%d')
    same_day = prev.get('day') == day
    previous_finished = (_parse(prev.get('last_tick_finished'))
                         or _parse(prev.get('last_tick_started')))
    gap = (round((started - previous_finished).total_seconds() / 60, 1)
           if previous_finished else None)

    max_gap = prev.get('max_gap_minutes')
    max_at = prev.get('max_gap_at')
    last_day = prev.get('last_day')
    last_day_max = prev.get('last_day_max_gap_minutes')
    last_day_at = prev.get('last_day_max_gap_at')
    day_ticks = prev.get('day_ticks') or 0
    day_ok = prev.get('day_ok') or 0
    day_failed = prev.get('day_failed') or 0
    last_day_ticks = prev.get('last_day_ticks')
    last_day_ok = prev.get('last_day_ok')
    last_day_failed = prev.get('last_day_failed')
    if prev.get('day') and not same_day:
        last_day = prev['day']
        last_day_max = max_gap
        last_day_at = max_at
        last_day_ticks = prev.get('day_ticks')
        last_day_ok = prev.get('day_ok')
        last_day_failed = prev.get('day_failed')
        max_gap, max_at = None, None
        day_ticks = day_ok = day_failed = 0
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
        'day_ticks': day_ticks + 1,
        'day_ok': day_ok + (0 if failures else 1),
        'day_failed': day_failed + (1 if failures else 0),
        'last_day_ticks': last_day_ticks,
        'last_day_ok': last_day_ok,
        'last_day_failed': last_day_failed,
        'interval_min': interval_min,
        'race_day': window is not None,
        'arm': arm if arm is not None else prev.get('arm'),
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


def tomorrow_card(supabase, now):
    """(tomorrow has races, tomorrow's active window) for the night-before arm."""
    date_str = (now + timedelta(days=1)).strftime('%Y-%m-%d')
    try:
        rows = retry_supabase(
            lambda: supabase.table('races').select('race_time')
            .eq('race_date', date_str).execute()).data or []
    except Exception as e:
        print(f'[TickHealth] WARN tomorrow card unreadable: {e}')
        return False, None
    return bool(rows), window_from_times([r.get('race_time') for r in rows], date_str)


def _run_powercfg(args):
    proc = subprocess.run(args, capture_output=True)
    try:
        encoding = locale.getencoding()
    except (AttributeError, ValueError):
        encoding = 'utf-8'
    text = (proc.stdout + proc.stderr).decode(encoding, errors='replace')
    if proc.returncode != 0:
        raise RuntimeError(text.strip()[:200] or f'exit {proc.returncode}')
    return text


def parse_ac_timeout(text):
    """AC idle timeout in minutes from powercfg -query output (any locale)."""
    match = _TIMEOUT_RE.search(text or '')
    if not match:
        return None
    seconds = int(match.group(1), 16)
    return round(seconds / 60) if seconds > 0 else 0


def read_ac_timeouts(run=None):
    runner = run or _run_powercfg
    values = {}
    for key, (alias, _) in _POWER_QUERY.items():
        try:
            values[key] = parse_ac_timeout(
                runner(['powercfg', '-query', 'SCHEME_CURRENT', 'SUB_SLEEP', alias]))
        except Exception as e:
            print(f'[TickHealth] WARN powercfg read {alias}: {e}')
            values[key] = None
    return values


def apply_ac_timeout(setting, minutes, run=None):
    runner = run or _run_powercfg
    try:
        output = runner(['powercfg', '-change', setting, str(int(minutes))])
        print(f'[TickHealth] powercfg -change {setting} {int(minutes)}: '
              f'{(output or "ok").strip()[:120]}')
        return True
    except Exception as e:
        print(f'[TickHealth] WARN powercfg -change {setting} {minutes}: {e}')
        return False


def restore_deadline(window, date_str, latest=RESTORE_LATEST):
    """Last race +2 h, capped at 23:30 HKT on the race date."""
    try:
        day = datetime.strptime(str(date_str)[:10], '%Y-%m-%d')
    except ValueError:
        return None
    cap = day.replace(hour=latest[0], minute=latest[1], tzinfo=HKT)
    if window is None:
        return cap
    return min(window[1], cap)


def plan_power(arm, now, tomorrow_has_races, tomorrow_window):
    """Pure action list: restore first (if due), then arm/extend for tomorrow."""
    arm = dict(arm or {})
    actions = []
    state = arm.get('state')
    if state == 'armed':
        restore_at = _parse(arm.get('restore_at'))
        overdue = bool(arm.get('armed_for')) and arm['armed_for'] < now.strftime('%Y-%m-%d')
        if overdue or (restore_at is not None and now >= restore_at):
            actions.append(('restore', {}))
            state = 'restored'
    if ARM_START_HOUR <= now.hour <= ARM_END_HOUR and tomorrow_has_races:
        tomorrow = (now + timedelta(days=1)).strftime('%Y-%m-%d')
        if not (state == 'armed' and arm.get('armed_for') == tomorrow):
            kind = 'extend' if state == 'armed' else 'arm'
            deadline = restore_deadline(tomorrow_window, tomorrow)
            actions.append((kind, {
                'armed_for': tomorrow,
                'restore_at': deadline.isoformat() if deadline else None,
            }))
    return actions


def manage_power(previous_arm, now, tomorrow_has_races, tomorrow_window,
                 run=None, dry_run=False):
    """Apply the plan; failures stay in the arm record so the report can go red."""
    actions = plan_power(previous_arm, now, tomorrow_has_races, tomorrow_window)
    arm = dict(previous_arm or {})
    if dry_run:
        if actions:
            print(f"[TickHealth] power plan (dry-run): "
                  f"{', '.join(a for a, _ in actions)}")
        return arm
    for kind, detail in actions:
        if kind == 'restore':
            standby = arm.get('standby_ac_min')
            hibernate = arm.get('hibernate_ac_min')
            restore_standby = (standby if standby and standby > 0
                               else DEFAULT_STANDBY_AC_MIN)
            restore_hibernate = (hibernate if hibernate and hibernate > 0
                                 else DEFAULT_HIBERNATE_AC_MIN)
            ok_standby = apply_ac_timeout('standby-timeout-ac', restore_standby, run)
            ok_hibernate = apply_ac_timeout('hibernate-timeout-ac', restore_hibernate, run)
            ok = ok_standby and ok_hibernate
            if ok:
                arm.update({
                    'state': 'restored',
                    'restored_at': now.isoformat(),
                    'last_action': 'restored',
                    'last_error': None,
                })
            else:
                # Stay armed so the next tick retries the restore.
                arm.update({
                    'last_action': 'restore_failed',
                    'last_error': 'powercfg restore failed',
                })
            continue
        if kind in ('arm', 'extend'):
            if not arm.get('standby_ac_min') or not arm.get('hibernate_ac_min'):
                timeouts = read_ac_timeouts(run)
                if not arm.get('standby_ac_min'):
                    arm['standby_ac_min'] = (timeouts.get('standby_ac_min')
                                             if (timeouts.get('standby_ac_min') or 0) > 0
                                             else None)
                if not arm.get('hibernate_ac_min'):
                    arm['hibernate_ac_min'] = (timeouts.get('hibernate_ac_min')
                                               if (timeouts.get('hibernate_ac_min') or 0) > 0
                                               else None)
            ok_standby = apply_ac_timeout('standby-timeout-ac', 0, run)
            ok_hibernate = apply_ac_timeout('hibernate-timeout-ac', 0, run)
            ok = ok_standby and ok_hibernate
            arm.update({
                'state': 'armed' if ok else 'arm_failed',
                'armed_for': detail['armed_for'],
                'armed_at': now.isoformat(),
                'restore_at': detail['restore_at'],
                'last_action': 'armed' if ok else 'arm_failed',
                'last_error': None if ok else 'powercfg arm failed',
            })
    return arm


def manage_power_for_tick(supabase, previous_arm, now, dry_run=False, run=None):
    """Only query the card when arming or restoring is actually possible."""
    state = (previous_arm or {}).get('state')
    in_arm_window = ARM_START_HOUR <= now.hour <= ARM_END_HOUR
    if state != 'armed' and not in_arm_window:
        return previous_arm
    tomorrow_has_races, tomorrow_window = (False, None)
    if in_arm_window:
        tomorrow_has_races, tomorrow_window = tomorrow_card(supabase, now)
    try:
        return manage_power(previous_arm, now, tomorrow_has_races, tomorrow_window,
                            run=run, dry_run=dry_run)
    except Exception as e:
        print(f'[TickHealth] WARN power arm failed: {e}')
        arm = dict(previous_arm or {})
        arm['last_error'] = str(e)[:ERROR_MAX_CHARS]
        return arm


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
           window=None, arm=None, dry_run=False):
    if dry_run:
        return None
    health = build_health(previous, started, finished, failures, last_error,
                          window=window, arm=arm)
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
