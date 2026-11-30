from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import odds_snapshot_report as R
import tick_health as T

HKT = ZoneInfo('Asia/Hong_Kong')


def _dt(day, hour, minute):
    base = datetime.strptime(day, '%Y-%m-%d')
    return base.replace(hour=hour, minute=minute, tzinfo=HKT)


def _built(previous, started, finished, failures=0, last_error=None,
           interval_min=15, window=None):
    return T.build_health(previous, started, finished, failures,
                          last_error=last_error, interval_min=interval_min,
                          window=window)


def test_window_from_times_first_off_minus_four_hours_last_off_plus_two():
    window = T.window_from_times(['13:00', '15:30', '22:00'], '2026-11-29')
    assert window[0] == _dt('2026-11-29', 9, 0)
    assert window[1] == _dt('2026-11-30', 0, 0)
    assert T.window_from_times([], '2026-11-29') is None
    assert T.window_from_times(['bad', None], '2026-11-29') is None
    assert T.window_from_times(['13:00'], 'not-a-date') is None


def test_first_tick_has_no_gap_and_no_alert():
    health = _built({}, _dt('2026-11-29', 12, 0), _dt('2026-11-29', 12, 1), failures=0)
    assert health['gap_minutes'] is None
    assert health['max_gap_minutes'] is None
    assert health['consecutive_failures'] == 0
    assert health['outcome'] == 'ok'
    assert health['failures'] == 0
    assert health['duration'] == 60.0
    assert health['last_error'] is None
    assert health['alert'] is False


def test_three_consecutive_failures_alert_and_a_success_resets_the_streak():
    previous = {}
    for round_no in (1, 2, 3):
        started = _dt('2026-11-29', 12 + round_no, 0)
        previous = _built(previous, started, started + timedelta(minutes=1),
                          failures=1, last_error='Phase 2: boom')
        assert previous['consecutive_failures'] == round_no
        assert previous['alert'] is (round_no >= 3)
    assert '連續 3 次 tick 失敗' in previous['alert_reason']
    assert previous['last_error'] == 'Phase 2: boom'
    assert previous['outcome'] == 'failed'

    recovered = _built(previous, _dt('2026-11-29', 16, 0),
                       _dt('2026-11-29', 16, 1), failures=0)
    assert recovered['consecutive_failures'] == 0
    assert recovered['alert'] is False
    assert recovered['alert_reason'] is None
    assert recovered['last_error'] is None


def test_in_window_gap_over_two_intervals_alerts_but_overnight_gap_does_not():
    window = T.window_from_times(['13:00', '22:00'], '2026-11-29')  # 09:00-00:00
    previous = _built({}, _dt('2026-11-29', 12, 29), _dt('2026-11-29', 12, 30))
    stalled = _built(previous, _dt('2026-11-29', 15, 14),
                     _dt('2026-11-29', 15, 15), window=window)
    assert stalled['gap_minutes'] == 164.0
    assert stalled['max_gap_minutes'] == 164.0
    assert stalled['alert'] is True
    assert '斷檔 164 分鐘' in stalled['alert_reason']

    small = _built({}, _dt('2026-11-29', 12, 0), _dt('2026-11-29', 12, 5))
    ok = _built(small, _dt('2026-11-29', 12, 25),
                _dt('2026-11-29', 12, 30), window=window)
    assert ok['gap_minutes'] == 20.0
    assert ok['max_gap_minutes'] == 20.0
    assert ok['alert'] is False

    overnight_prev = _built({}, _dt('2026-11-28', 17, 50), _dt('2026-11-28', 17, 51))
    morning = _built(overnight_prev, _dt('2026-11-29', 8, 31),
                     _dt('2026-11-29', 8, 32), window=window)
    assert morning['gap_minutes'] is not None
    assert morning['max_gap_minutes'] is None
    assert morning['alert'] is False


def test_day_flip_keeps_yesterdays_max_gap_for_the_daily_report():
    window = T.window_from_times(['13:00', '22:00'], '2026-11-29')
    stalled = _built({}, _dt('2026-11-29', 12, 29), _dt('2026-11-29', 12, 30),
                     window=window)
    stalled = _built(stalled, _dt('2026-11-29', 15, 14),
                     _dt('2026-11-29', 15, 15), window=window)
    assert stalled['max_gap_minutes'] == 164.0
    moved = _built(stalled, _dt('2026-11-30', 0, 14), _dt('2026-11-30', 0, 15))
    assert moved['day'] == '2026-11-30'
    assert moved['last_day'] == '2026-11-29'
    assert moved['last_day_max_gap_minutes'] == 164.0
    assert moved['max_gap_minutes'] is None
    line = R.tick_health_summary(moved, '2026-11-30')['line']
    assert '164 分鐘' in line


class _HealthSB:
    def __init__(self, row=None):
        self.row = row
        self.upserts = []

    def table(self, name):
        assert name == 'pipeline_status'
        return self

    def select(self, columns):
        return self

    def eq(self, column, value):
        return self

    def upsert(self, row, **kwargs):
        self.upserts.append(row)
        return self

    def execute(self):
        return type('Resp', (), {'data': [self.row] if self.row else []})()


def test_begin_and_finish_write_start_then_result():
    sb = _HealthSB()
    started = _dt('2026-11-29', 12, 0)
    previous = T.begin(sb, started, window=None)
    assert previous == {}
    assert len(sb.upserts) == 1
    mark = sb.upserts[0]
    assert mark['last_run'] == started.isoformat()
    assert mark['status_json']['outcome'] == 'running'
    assert mark['status_json']['last_tick_started'] == started.isoformat()

    health = T.finish(sb, previous, started, started + timedelta(seconds=40),
                      failures=1, last_error='Phase 1: timeout')
    assert len(sb.upserts) == 2
    stored = sb.upserts[1]['status_json']
    assert stored['outcome'] == 'failed'
    assert stored['consecutive_failures'] == 1
    assert stored['last_error'] == 'Phase 1: timeout'
    assert stored['duration'] == 40.0
    assert health['outcome'] == 'failed'


def test_dry_run_never_writes_health():
    sb = _HealthSB()
    started = _dt('2026-11-29', 12, 0)
    assert T.begin(sb, started, window=None, dry_run=True) == {}
    assert T.finish(sb, {}, started, started, 0, dry_run=True) is None
    assert sb.upserts == []


class _K32:
    def __init__(self):
        self.calls = []

    def SetThreadExecutionState(self, flags):
        self.calls.append(flags)
        return 1


def test_awake_hold_is_windows_only_and_restored():
    api = _K32()
    assert T.hold_awake(kernel32=api, platform='linux') is False
    assert api.calls == []
    assert T.hold_awake(kernel32=api, platform='win32') is True
    assert api.calls == [T.ES_CONTINUOUS | T.ES_SYSTEM_REQUIRED]
    assert T.release_awake(True, kernel32=api) is True
    assert api.calls[-1] == T.ES_CONTINUOUS
    assert T.release_awake(False, kernel32=api) is False
    assert len(api.calls) == 2


def test_tick_health_summary_without_record_tells_operator_to_check_scheduler():
    info = R.tick_health_summary({}, '2026-11-30')
    assert info['record'] is False
    assert info['alert'] is False
    assert '無 `tick_health` 紀錄' in info['line']
    assert 'LastTaskResult' in info['line']


def test_tick_health_summary_never_calls_a_day_without_history_normal():
    info = R.tick_health_summary({
        'day': '2026-11-30', 'last_day': None,
        'last_tick_finished': '2026-11-30T09:26:00+08:00',
        'outcome': 'ok', 'consecutive_failures': 0, 'max_gap_minutes': 0.0,
    }, '2026-11-30')
    assert info['yesterday'] is False
    assert '昨日（2026-11-29）無心跳紀錄' in info['line']
    assert '正常' not in info['line']


def test_tick_health_summary_normal_red_failures_and_red_gap():
    normal = R.tick_health_summary({
        'day': '2026-11-29', 'last_tick_finished': '2026-11-29T23:45:00+08:00',
        'outcome': 'ok', 'duration': 130.5, 'consecutive_failures': 0,
        'gap_minutes': 15.0, 'max_gap_minutes': 29.0,
    }, '2026-11-30')
    assert normal['alert'] is False
    assert '正常' in normal['line']
    assert 'last_tick_finished=2026-11-29T23:45' in normal['line']
    assert 'duration=130s' in normal['line']

    failed = R.tick_health_summary({
        'day': '2026-11-29', 'last_tick_finished': '2026-11-29T23:45:00+08:00',
        'outcome': 'failed', 'consecutive_failures': 3,
        'last_error': 'Phase 2: boom', 'max_gap_minutes': 10.0,
    }, '2026-11-30')
    assert failed['alert'] is True
    assert '標紅' in failed['line']
    assert '連續失敗 3 次' in failed['line']
    assert 'last_error=Phase 2: boom' in failed['line']

    stalled = R.tick_health_summary({
        'day': '2026-11-29', 'last_tick_finished': '2026-11-29T23:45:00+08:00',
        'outcome': 'ok', 'consecutive_failures': 0,
        'max_gap_minutes': 164.0,
    }, '2026-11-30')
    assert stalled['alert'] is True
    assert '164 分鐘' in stalled['line']


def test_render_markdown_includes_tick_health_line():
    md = R.render_markdown(
        {'races': [], 'summary': []},
        {'complete_pre_race_races': 0, 'total_races': 0, 'target': 50,
         'store': 'pipeline_status'},
        'pipeline_status', '2026-11-30',
        tick_health='本地 tick 心跳：正常（gap=15 分鐘）。')
    assert '本地 tick 心跳：正常（gap=15 分鐘）' in md


def test_tick_health_summary_reports_yesterday_tick_success_rate():
    same_day = R.tick_health_summary({
        'day': '2026-11-29', 'last_tick_finished': '2026-11-29T23:45:00+08:00',
        'outcome': 'ok', 'consecutive_failures': 0, 'max_gap_minutes': 10.0,
        'day_ticks': 96, 'day_ok': 94, 'day_failed': 2,
    }, '2026-11-30')
    assert same_day['success_rate'] == 94 / 96
    assert same_day['ticks'] == 96
    assert '成功率=98%（94/96）' in same_day['line']

    flipped = R.tick_health_summary({
        'day': '2026-11-30', 'last_day': '2026-11-29',
        'last_tick_finished': '2026-11-30T00:15:00+08:00',
        'outcome': 'ok', 'consecutive_failures': 0, 'max_gap_minutes': None,
        'last_day_max_gap_minutes': 10.0,
        'last_day_ticks': 40, 'last_day_ok': 38, 'last_day_failed': 2,
        'day_ticks': 1, 'day_ok': 1, 'day_failed': 0,
    }, '2026-11-30')
    assert flipped['success_rate'] == 38 / 40
    assert '成功率=95%（38/40）' in flipped['line']

    legacy = R.tick_health_summary({
        'day': '2026-11-29', 'last_tick_finished': '2026-11-29T23:45:00+08:00',
        'outcome': 'ok', 'consecutive_failures': 0, 'max_gap_minutes': 10.0,
    }, '2026-11-30')
    assert legacy['success_rate'] is None
    assert '成功率=n/a' in legacy['line']


def test_arm_summary_red_when_today_has_races_but_machine_not_armed():
    armed = R.arm_summary({
        'arm': {'state': 'armed', 'armed_for': '2026-12-01',
                'armed_at': '2026-11-30T22:05:00+08:00',
                'restore_at': '2026-12-01T23:30:00+08:00',
                'last_action': 'armed',
                'standby_ac_min': 30, 'hibernate_ac_min': 180},
    }, '2026-12-01', today_has_races=True, tomorrow_has_races=False,
        now=_dt('2026-12-01', 5, 0))
    assert armed['alert'] is False
    assert armed['state'] == 'armed'
    assert '今晚 armed=yes' in armed['line']
    assert 'armed_for=2026-12-01' in armed['line']
    assert 'restore_at=2026-12-01T23:30' in armed['line']

    missing = R.arm_summary({
        'arm': {'state': 'restored', 'armed_for': '2026-11-30',
                'restored_at': '2026-11-30T23:30:00+08:00',
                'restore_at': '2026-11-30T23:30:00+08:00',
                'last_action': 'restored'},
    }, '2026-12-01', today_has_races=True, tomorrow_has_races=False,
        now=_dt('2026-12-01', 5, 0))
    assert missing['alert'] is True
    assert '標紅' in missing['line']
    assert '今日（2026-12-01）有賽事但未 arm' in missing['line']
    assert 'restored_at=2026-11-30T23:30' in missing['line']


def test_arm_summary_tomorrow_races_is_pending_before_22_and_red_after():
    pending = R.arm_summary({'arm': {}}, '2026-12-01',
                            today_has_races=False, tomorrow_has_races=True,
                            now=_dt('2026-12-01', 5, 0))
    assert pending['alert'] is False
    assert '今晚 armed=no' in pending['line']
    assert '明日（2026-12-02）有 races=yes' in pending['line']
    assert '今晚 22:00–23:59 待 arm（未到時段）' in pending['line']

    late = R.arm_summary({'arm': {}}, '2026-12-01',
                         today_has_races=False, tomorrow_has_races=True,
                         now=_dt('2026-12-01', 22, 5))
    assert late['alert'] is True
    assert '明日（2026-12-02）有賽事但已過 22:00 仍未 arm' in late['line']


def test_arm_summary_red_on_failed_arm_or_restore_action():
    failed = R.arm_summary({
        'arm': {'state': 'arm_failed', 'armed_for': '2026-12-02',
                'last_action': 'arm_failed', 'last_error': 'powercfg arm failed'},
    }, '2026-12-01', today_has_races=False, tomorrow_has_races=True,
        now=_dt('2026-12-01', 22, 20))
    assert failed['alert'] is True
    assert 'arm 動作失敗（arm_failed）' in failed['line']
    assert 'last_error=powercfg arm failed' in failed['line']

    restore = R.arm_summary({
        'arm': {'state': 'armed', 'armed_for': '2026-11-30',
                'last_action': 'restore_failed'},
    }, '2026-12-01', today_has_races=False, tomorrow_has_races=False,
        now=_dt('2026-12-01', 5, 0))
    assert restore['alert'] is True
    assert 'restore_failed' in restore['line']


def test_parse_ac_timeout_handles_localized_output_and_zero():
    assert T.parse_ac_timeout('目前 AC 電源設定索引: 0x00000258') == 10
    assert T.parse_ac_timeout('目前 AC 電源設定索引: 0x00002a30') == 180
    assert T.parse_ac_timeout('目前 AC 電源設定索引: 0x00000000') == 0
    assert T.parse_ac_timeout('garbage') is None
    assert T.parse_ac_timeout(None) is None


def test_restore_deadline_is_last_race_plus_two_hours_capped_at_2330():
    assert T.restore_deadline(T.window_from_times(['18:00'], '2026-12-02'),
                              '2026-12-02') == _dt('2026-12-02', 20, 0)
    late = T.window_from_times(['22:45'], '2026-12-02')
    assert T.restore_deadline(late, '2026-12-02') == _dt('2026-12-02', 23, 30)
    assert T.restore_deadline(None, '2026-12-02') == _dt('2026-12-02', 23, 30)


def test_plan_power_arms_extends_and_restores_once():
    tomorrow_window = T.window_from_times(['18:00'], '2026-12-02')
    actions = T.plan_power({}, _dt('2026-12-01', 22, 5), True, tomorrow_window)
    assert [a for a, _ in actions] == ['arm']
    assert actions[0][1]['armed_for'] == '2026-12-02'
    assert actions[0][1]['restore_at'] == _dt('2026-12-02', 20, 0).isoformat()

    armed_tomorrow = {'state': 'armed', 'armed_for': '2026-12-02',
                      'restore_at': '2026-12-02T20:00:00+08:00'}
    assert T.plan_power(armed_tomorrow, _dt('2026-12-01', 22, 20),
                        True, tomorrow_window) == []

    armed_today = {'state': 'armed', 'armed_for': '2026-12-01',
                   'restore_at': '2026-12-01T23:30:00+08:00'}
    actions = T.plan_power(armed_today, _dt('2026-12-01', 22, 20),
                           True, tomorrow_window)
    assert [a for a, _ in actions] == ['extend']
    assert actions[0][1]['armed_for'] == '2026-12-02'

    actions = T.plan_power(armed_today, _dt('2026-12-01', 23, 30), False, None)
    assert [a for a, _ in actions] == ['restore']
    actions = T.plan_power(armed_today, _dt('2026-12-02', 5, 0), False, None)
    assert [a for a, _ in actions] == ['restore']

    assert T.plan_power({}, _dt('2026-12-01', 21, 59), True, tomorrow_window) == []


def _power_runner(calls, query_outputs, fail_change=False):
    def run(args):
        calls.append(args)
        if args[1] == '-query':
            return query_outputs.get(args[-1], '')
        if fail_change:
            raise RuntimeError('access denied')
        return ''
    return run


def test_manage_power_captures_originals_then_restores_them():
    calls = []
    runner = _power_runner(calls, {
        'STANDBYIDLE': '目前 AC 電源設定索引: 0x00000258',
        'HIBERNATEIDLE': '目前 AC 電源設定索引: 0x00000e10',
    })
    now = _dt('2026-12-01', 22, 5)
    arm = T.manage_power({}, now, True,
                         T.window_from_times(['18:00'], '2026-12-02'), run=runner)
    assert arm['state'] == 'armed'
    assert arm['armed_for'] == '2026-12-02'
    assert arm['standby_ac_min'] == 10
    assert arm['hibernate_ac_min'] == 60
    assert ['powercfg', '-change', 'standby-timeout-ac', '0'] in calls
    assert ['powercfg', '-change', 'hibernate-timeout-ac', '0'] in calls

    calls.clear()
    restore_at = datetime.fromisoformat(arm['restore_at'])
    restored = T.manage_power(arm, restore_at, False, None, run=runner)
    assert restored['state'] == 'restored'
    assert restored['last_action'] == 'restored'
    assert ['powercfg', '-change', 'standby-timeout-ac', '10'] in calls
    assert ['powercfg', '-change', 'hibernate-timeout-ac', '60'] in calls


def test_manage_power_keeps_armed_when_restore_fails_and_marks_arm_failed():
    calls = []
    armed = {'state': 'armed', 'armed_for': '2026-11-30',
             'restore_at': '2026-11-30T23:30:00+08:00',
             'standby_ac_min': 30, 'hibernate_ac_min': 180}
    out = T.manage_power(armed, _dt('2026-12-01', 5, 0), False, None,
                         run=_power_runner(calls, {}, fail_change=True))
    assert out['state'] == 'armed'
    assert out['last_action'] == 'restore_failed'
    assert out['last_error'] == 'powercfg restore failed'

    failed = T.manage_power({}, _dt('2026-12-01', 22, 30), True,
                            T.window_from_times(['18:00'], '2026-12-02'),
                            run=_power_runner([], {}, fail_change=True))
    assert failed['state'] == 'arm_failed'
    assert failed['last_action'] == 'arm_failed'
    assert failed['last_error'] == 'powercfg arm failed'
    assert failed['standby_ac_min'] is None


def test_manage_power_dry_run_never_calls_powercfg():
    calls = []
    arm = T.manage_power({}, _dt('2026-12-01', 22, 5), True,
                         T.window_from_times(['18:00'], '2026-12-02'),
                         run=_power_runner(calls, {}), dry_run=True)
    assert calls == []
    assert arm == {}


def test_render_markdown_includes_arm_line():
    md = R.render_markdown(
        {'races': [], 'summary': []},
        {'complete_pre_race_races': 0, 'total_races': 0, 'target': 50,
         'store': 'pipeline_status'},
        'pipeline_status', '2026-12-01',
        arm='電源 arm：今晚 armed=yes，明日（2026-12-02）有 races=no。')
    assert '電源 arm：今晚 armed=yes' in md
