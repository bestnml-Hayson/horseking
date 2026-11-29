from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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
