from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import snapshot_postrace_check as P

HKT = ZoneInfo('Asia/Hong_Kong')


def _race(no=1, time='16:00', finished=False, date='2026-11-29'):
    return {'race_id': f'ST-{date.replace("-", "")}-{no:02d}', 'race_date': date,
            'venue': 'ST', 'race_no': no, 'race_time': time, 'is_finished': finished}


def _row(bucket, rid, odds=3.0, at='2026-11-29T14:00:00+08:00'):
    return {'race_id': rid, 'horse_id': 'h1', 'odds': odds,
            'available_at': at, 'source': 'pre-race', 'snapshot_type': bucket}


def test_analyse_without_rows_before_off_is_unpriced():
    now = datetime(2026, 11, 29, 9, 41, tzinfo=HKT)
    race = _race(time='13:00')
    entry = P.analyse([race], [], now)[0]
    assert entry['missing'] == list(P.BUCKETS)
    assert set(entry['reason'].values()) == {'未開價'}
    assert entry['complete'] is False


def test_analyse_open_only_before_windows_is_not_due():
    now = datetime(2026, 11, 29, 9, 41, tzinfo=HKT)
    race = _race(time='13:00')
    entry = P.analyse([race], [_row('open', race['race_id'])], now)[0]
    assert entry['present'] == ['open']
    assert entry['missing'] == ['60m', '15m', 'close']
    assert set(entry['reason'].values()) == {'未到時'}


def test_analyse_missing_buckets_after_window_are_scraper_failures():
    now = datetime(2026, 11, 29, 16, 30, tzinfo=HKT)
    race = _race(time='15:30', finished=True)
    entry = P.analyse([race], [_row('open', race['race_id'])], now)[0]
    assert set(entry['reason'].values()) == {'scraper失敗'}
    assert entry['complete'] is False


def test_analyse_without_rows_after_off_is_scraper_failure():
    now = datetime(2026, 11, 29, 16, 30, tzinfo=HKT)
    race = _race(time='15:30', finished=True)
    entry = P.analyse([race], [], now)[0]
    assert set(entry['reason'].values()) == {'scraper失敗'}


def test_analyse_four_buckets_is_complete():
    now = datetime(2026, 11, 29, 16, 30, tzinfo=HKT)
    race = _race(time='15:30', finished=True)
    rows = [_row(b, race['race_id']) for b in P.BUCKETS]
    entry = P.analyse([race], rows, now)[0]
    assert entry['complete'] is True
    assert entry['missing'] == []
    summary = P.summarise([entry])
    assert summary['complete'] == 1
    assert summary['partial'] == 0
    assert summary['reason_counts'] == {}


def test_analyse_ignores_invalid_prices_and_missing_timestamps():
    now = datetime(2026, 11, 29, 16, 30, tzinfo=HKT)
    race = _race(time='15:30', finished=True)
    rows = [_row(b, race['race_id']) for b in P.BUCKETS]
    rows[0]['odds'] = 0.0
    rows[1]['available_at'] = ''
    entry = P.analyse([race], rows, now)[0]
    assert entry['present'] == ['15m', 'close']
    assert entry['missing'] == ['open', '60m']
    assert set(entry['reason'].values()) == {'scraper失敗'}


def test_summarise_counts_missing_buckets_and_reasons():
    now = datetime(2026, 11, 29, 16, 30, tzinfo=HKT)
    done = _race(1, '15:00', finished=True)
    late = _race(2, '15:30', finished=True)
    pre = _race(3, '20:00', finished=False)
    rows = [_row(b, done['race_id']) for b in P.BUCKETS]
    rows += [_row('open', late['race_id'])]
    summary = P.summarise(P.analyse([done, late, pre], rows, now))
    assert summary['races'] == 3
    assert summary['complete'] == 1
    assert summary['partial'] == 2
    assert summary['missing_bucket_counts'] == {'60m': 2, '15m': 2, 'close': 2,
                                                'open': 1}
    assert summary['reason_counts'] == {'scraper失敗': 3, '未開價': 4}


def test_counter_status_matches_increment_and_regression():
    assert P.counter_status(0, 0)['ok'] is True
    up = P.counter_status(2, 3)
    assert up['ok'] is False and up['delta'] == 1 and '應遞增' in up['label']
    down = P.counter_status(3, 2)
    assert down['ok'] is False and '倒退' in down['label']
    missing = P.counter_status(None, 5)
    assert missing['ok'] is False and '未有已存計數' in missing['label']


def test_store_totals_matches_gate_semantics():
    rows = [_row(b, 'R1') for b in P.BUCKETS]
    rows += [_row('open', 'R2')]
    totals = P.store_totals(rows)
    assert totals['complete'] == 1
    assert totals['partial'] == 1
    assert totals['races'] == 2
    assert totals['missing_reason_counts'] == {'缺 60m/15m/close': 1}
    assert totals['target'] == 50


def test_all_settled_waits_for_off_plus_buffer_or_finished():
    now = datetime(2026, 11, 29, 14, 30, tzinfo=HKT)
    race = _race(time='13:00')
    assert P.all_settled([race], now) is True  # past off + 60m even without result
    assert P.all_settled([race], now - timedelta(hours=1)) is False
    assert P.all_settled([_race(time='13:00', finished=True)], now - timedelta(hours=1)) is True
    assert P.all_settled([_race(time=None)], now) is False
    assert P.all_settled([], now) is False


def test_run_for_today_skips_when_already_checked(monkeypatch):
    calls = []
    monkeypatch.setattr(P, 'load_status', lambda sb: {'attempted_date': '2026-11-29'})
    monkeypatch.setattr(P, 'load_races', lambda sb, d: calls.append(d) or [])
    now = datetime(2026, 11, 29, 20, 0, tzinfo=HKT)
    assert P.run_for_today(object(), now=now) == 'already'
    assert calls == []


def test_run_for_today_heartbeats_while_not_settled(monkeypatch):
    beats = []
    monkeypatch.setattr(P, 'load_status', lambda sb: {})
    monkeypatch.setattr(
        P, 'load_races',
        lambda sb, d: [_race(1, '20:00')] if d == '2026-11-29' else [])
    monkeypatch.setattr(
        P, 'write_heartbeat',
        lambda sb, now, date, outcome, base_status=None:
            beats.append((date, outcome)))
    monkeypatch.setattr(P, 'execute', lambda *a, **k: pytest.fail('wrote too early'))
    now = datetime(2026, 11, 29, 12, 0, tzinfo=HKT)
    assert P.run_for_today(object(), now=now) == 'not_settled'
    assert beats == [('2026-11-29', 'not_settled')]


def test_run_for_today_backfills_yesterday_without_manual_force(monkeypatch):
    executed = []
    monkeypatch.setattr(P, 'load_status', lambda sb: {'attempted_date': '2026-11-27'})
    monkeypatch.setattr(
        P, 'load_races',
        lambda sb, d: [] if d == '2026-11-29' else [_race(finished=True, date=d)])
    monkeypatch.setattr(
        P, 'execute',
        lambda sb, date, now, out_dir, dry_run=False, write=True,
        races=None, base_status=None: executed.append(date))
    now = datetime(2026, 11, 29, 9, 0, tzinfo=HKT)
    assert P.run_for_today(object(), now=now) == 'no_races;yesterday:done'
    assert executed == ['2026-11-28']


def test_run_for_today_backfills_yesterday_when_today_not_settled(monkeypatch):
    executed = []
    monkeypatch.setattr(P, 'load_status', lambda sb: {'attempted_date': '2026-11-27'})
    monkeypatch.setattr(
        P, 'load_races',
        lambda sb, d: [_race(1, '20:00')] if d == '2026-11-29'
        else [_race(finished=True, date=d)])
    monkeypatch.setattr(
        P, 'write_heartbeat', lambda *a, **k: None)
    monkeypatch.setattr(
        P, 'execute',
        lambda sb, date, now, out_dir, dry_run=False, write=True,
        races=None, base_status=None: executed.append(date))
    now = datetime(2026, 11, 29, 12, 0, tzinfo=HKT)
    assert P.run_for_today(object(), now=now) == 'not_settled;yesterday:done'
    assert executed == ['2026-11-28']


def test_run_for_today_runs_todays_check_when_settled(monkeypatch):
    executed = []
    monkeypatch.setattr(P, 'load_status', lambda sb: {'attempted_date': '2026-11-28'})
    monkeypatch.setattr(
        P, 'load_races',
        lambda sb, d: [_race(finished=True, date=d)] if d == '2026-11-29' else [])
    monkeypatch.setattr(
        P, 'execute',
        lambda sb, date, now, out_dir, dry_run=False, write=True,
        races=None, base_status=None: executed.append(date))
    now = datetime(2026, 11, 29, 20, 0, tzinfo=HKT)
    assert P.run_for_today(object(), now=now) == 'done'
    assert executed == ['2026-11-29']


class _HeartbeatSB:
    def __init__(self):
        self.rows = []

    def table(self, name):
        assert name == 'pipeline_status'
        return self

    def upsert(self, row, **kwargs):
        self.rows.append(row)
        return self

    def execute(self):
        return type('Resp', (), {'data': []})()


class _StatusSB:
    def __init__(self, row):
        self.row = row

    def table(self, name):
        assert name == 'pipeline_status'
        return self

    def select(self, columns):
        return self

    def eq(self, column, value):
        return self

    def execute(self):
        return type('Resp', (), {'data': [self.row]})()


def test_load_status_prefers_row_last_run_over_stale_embedded_copy():
    sb = _StatusSB({
        'last_run': '2026-11-30T08:37:58+08:00',
        'status_json': {'attempted_date': '2026-11-29',
                        'last_run': '2026-11-29T02:14:00+08:00',
                        'outcome': 'done'},
    })
    status = P.load_status(sb)
    assert status['last_run'] == '2026-11-30T08:37:58+08:00'
    assert status['attempted_date'] == '2026-11-29'


def test_heartbeat_throttles_and_preserves_attempted_date():
    sb = _HeartbeatSB()
    now = datetime(2026, 11, 29, 12, 0, tzinfo=HKT)
    P.write_heartbeat(sb, now, '2026-11-29', 'not_settled',
                      base_status={'attempted_date': '2026-11-28',
                                   'last_run': '2026-11-29T02:14:00+08:00'},
                      min_gap_min=30)
    assert len(sb.rows) == 1
    assert sb.rows[0]['last_run'] == now.isoformat()
    status = sb.rows[0]['status_json']
    assert 'last_run' not in status
    assert status['attempted_date'] == '2026-11-28'
    assert status['heartbeat_outcome'] == 'not_settled'
    assert status['last_checked'] == now.isoformat()

    recent = {'last_checked': (now - timedelta(minutes=5)).isoformat()}
    P.write_heartbeat(sb, now, '2026-11-29', 'not_settled', base_status=recent)
    assert len(sb.rows) == 1

    overdue = {'last_checked': (now - timedelta(minutes=31)).isoformat()}
    P.write_heartbeat(sb, now, '2026-11-29', 'not_settled', base_status=overdue)
    assert len(sb.rows) == 2


def test_persist_strips_embedded_last_run_and_sets_row_column():
    sb = _HeartbeatSB()
    summary = {'date': '2026-11-29', 'generated_at': '2026-11-30T08:37:58+08:00',
               'store': 'pipeline_status', 'today': {'races': 11},
               'counter': {'stored': 0}, 'store_totals': {'complete': 0, 'target': 50}}
    P.persist(sb, summary, 'reports/snapshot_postrace_2026-11-29.md',
              base_status={'attempted_date': '2026-11-28',
                           'last_run': '2026-11-29T02:14:00+08:00'})
    row = sb.rows[0]
    assert row['last_run'] == '2026-11-30T08:37:58+08:00'
    assert 'last_run' not in row['status_json']
    assert row['status_json']['attempted_date'] == '2026-11-29'
