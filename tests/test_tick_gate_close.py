from datetime import datetime
from zoneinfo import ZoneInfo

import tick_gate as G

HKT = ZoneInfo('Asia/Hong_Kong')


def _race(race_id, hhmm, day='2026-12-01'):
    hour, minute = hhmm
    return {'race_id': race_id, 'race_date': day, 'venue': 'ST', 'race_no': 1,
            'race_time': f'{hour:02d}:{minute:02d}'}


def _now(hour=15, minute=0):
    return datetime(2026, 12, 1, hour, minute, tzinfo=HKT)


def test_close_capture_candidates_are_inside_the_six_minute_window():
    races = [
        _race('R-06', (15, 6)),
        _race('R-07', (15, 7)),
        _race('R-00', (15, 0)),
        _race('R-59', (14, 59)),
        _race('R-03', (15, 3)),
        {'race_id': 'R-notime'},
        _race('R-05', (15, 5), day='2026-12-02'),
    ]
    assert G.close_capture_candidates(races, _now()) == ['R-06', 'R-03']
    assert G.close_capture_candidates(races, _now(), captured=['R-06']) == ['R-03']
    assert G.close_capture_candidates([], _now()) == []


def test_record_close_capture_shadows_then_spends_once_per_race(monkeypatch):
    writes = []
    state = {}
    monkeypatch.setattr(G, 'close_capture_state', lambda: dict(state))
    monkeypatch.setattr(G, 'write_status',
                        lambda marker_id, payload: writes.append((marker_id, payload)))

    G.record_close_capture('2026-12-01', ['R1'], live=False)
    marker_id, payload = writes[-1]
    assert marker_id == G.CLOSE_MARKER_ID
    assert payload['date'] == '2026-12-01'
    assert payload['shadow'] == ['R1']
    assert payload['captured'] == []
    assert payload['shadow_mode'] is True

    state.clear()
    state.update(payload)
    G.record_close_capture('2026-12-01', ['R1', 'R2'], live=True)
    payload = writes[-1][1]
    assert payload['shadow'] == ['R1', 'R2']
    assert payload['captured'] == ['R1', 'R2']
    assert payload['shadow_mode'] is False

    state.clear()
    state.update({'date': '2026-11-30', 'captured': ['R9'], 'shadow': ['R9']})
    G.record_close_capture('2026-12-01', ['R9'], live=True)
    payload = writes[-1][1]
    assert payload['date'] == '2026-12-01'
    assert payload['captured'] == ['R9']
    assert payload['shadow'] == ['R9']


def _fake_fetch(now, close_state):
    race = _race('ST-20261201-01', (15, 5))

    def fetch(path):
        if path.startswith('races?select=race_id,race_date,venue,race_no,race_time'):
            return [race]
        if path.startswith('races?select=race_id&race_date=gte'):
            return [{'race_id': 'future'}]
        if path.startswith('races?select=race_id,race_date,venue,race_no&race_date=gte'):
            return []
        if path.startswith('race_runners?select=race_id,win_odds'):
            return [{'race_id': race['race_id'], 'win_odds': 3.0}]
        if path.startswith('pipeline_status?select=last_run&id=eq.odds_drift'):
            return [{'last_run': now.isoformat()}]
        if f'id=eq.{G.CLOSE_MARKER_ID}' in path:
            return [{'status_json': close_state}] if close_state else []
        if 'id=eq.tick_integrity_backfill' in path:
            return []
        raise AssertionError(f'unexpected fetch: {path}')

    return fetch


def test_decide_forces_odds_for_close_capture_only_when_flag_is_live(monkeypatch):
    now = _now()
    monkeypatch.setattr(G, 'fetch', _fake_fetch(now, {}))

    monkeypatch.setattr(G.snapshot_flags, 'enabled', lambda name: False)
    shadow = G.decide(now, '2026-12-01')
    assert shadow['close_captures'] == ['ST-20261201-01']
    assert shadow['close_live'] is False
    assert shadow['odds'] is False
    assert '1 close (shadow)' in shadow['reason']

    monkeypatch.setattr(G.snapshot_flags, 'enabled', lambda name: True)
    live = G.decide(now, '2026-12-01')
    assert live['close_captures'] == ['ST-20261201-01']
    assert live['close_live'] is True
    assert live['odds'] is True
    assert '1 close (live)' in live['reason']


def test_decide_close_capture_is_once_per_race_per_day(monkeypatch):
    now = _now()
    state = {'date': '2026-12-01', 'captured': ['ST-20261201-01'],
             'shadow': ['ST-20261201-01']}
    monkeypatch.setattr(G, 'fetch', _fake_fetch(now, state))
    monkeypatch.setattr(G.snapshot_flags, 'enabled', lambda name: True)
    d = G.decide(now, '2026-12-01')
    assert d['close_captures'] == []
    assert d['close_live'] is False
    assert d['odds'] is False
