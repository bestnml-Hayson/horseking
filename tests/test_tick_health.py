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
