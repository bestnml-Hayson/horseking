import pytest
from types import SimpleNamespace

import backfill_missing_fields as B

HTML = '''<html><body><table>
<tr><td>名次</td><td>馬號</td><td>馬名</td><td>頭馬距離</td><td>完成時間</td></tr>
<tr><td>1</td><td>3</td><td>A</td><td>---</td><td>1:08.53</td></tr>
<tr><td>2</td><td>1</td><td>B</td><td>1-1/2</td><td>1:08.77</td></tr>
<tr><td>3</td><td>2</td><td>C</td><td>SH</td><td>1:08.80</td></tr>
<tr><td>4</td><td>4</td><td>D</td><td>3</td><td>1:09.10</td></tr>
</table></body></html>'''


def test_parse_page_reads_times_and_margins():
    page, meta = B.parse_page(HTML)
    assert meta is None
    assert page[3]['pos'] == 1
    assert page[3]['time'] == pytest.approx(68.53)
    assert page[3]['margin'] == 0.0
    assert page[1]['margin'] == pytest.approx(1.5)
    assert page[2]['margin'] == pytest.approx(0.1)


def test_parse_page_reports_missing_columns():
    page, meta = B.parse_page(HTML.replace('完成時間', '時間'))
    assert page is None
    assert meta['reason'] == 'format_missing'
    assert meta['columns'] == ['完成時間']


def test_parse_page_without_results_table():
    page, meta = B.parse_page('<html><body><table><tr><td>x</td></tr></table></body></html>')
    assert page is None
    assert meta['reason'] == 'no_table'


def test_classify_fills_only_null_fields():
    page, _ = B.parse_page(HTML)
    rows = [
        {'runner_id': 'r3', 'horse_no': 3, 'finish_position': 1,
         'finish_time': 68.53, 'margin': None},
        {'runner_id': 'r1', 'horse_no': 1, 'finish_position': 2,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r2', 'horse_no': 2, 'finish_position': 3,
         'finish_time': None, 'margin': 0.2},
        {'runner_id': 'r4', 'horse_no': 4, 'finish_position': 4,
         'finish_time': None, 'margin': None},
    ]
    patches, reasons = B.classify_race(rows, page)
    assert patches['r3'] == {'margin': 0.0}
    assert patches['r1'] == {'finish_time': pytest.approx(68.77), 'margin': pytest.approx(1.5)}
    assert patches['r2'] == {'finish_time': pytest.approx(68.8)}
    assert patches['r4'] == {'finish_time': pytest.approx(69.1), 'margin': pytest.approx(3.0)}
    assert not reasons


def test_classify_official_missing_when_page_blank():
    html = '''<html><body><table>
<tr><td>名次</td><td>馬號</td><td>馬名</td><td>頭馬距離</td><td>完成時間</td></tr>
<tr><td>1</td><td>3</td><td>A</td><td>---</td><td>1:08.53</td></tr>
<tr><td>2</td><td>1</td><td>B</td><td>-</td><td>-</td></tr>
<tr><td>3</td><td>2</td><td>C</td><td>-</td><td>1:08.80</td></tr>
<tr><td>4</td><td>4</td><td>D</td><td>3</td><td>1:09.10</td></tr>
</table></body></html>'''
    page, _ = B.parse_page(html)
    rows = [
        {'runner_id': 'r3', 'horse_no': 3, 'finish_position': 1,
         'finish_time': 68.53, 'margin': 0.0},
        {'runner_id': 'r1', 'horse_no': 1, 'finish_position': 2,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r2', 'horse_no': 2, 'finish_position': 3,
         'finish_time': 68.8, 'margin': None},
        {'runner_id': 'r4', 'horse_no': 4, 'finish_position': 4,
         'finish_time': 69.1, 'margin': 3.0},
    ]
    patches, reasons = B.classify_race(rows, page)
    assert patches == {}
    assert reasons['official_missing_time'] == 1
    assert reasons['official_missing_margin'] == 2


def test_classify_position_mismatch_discards_race():
    page, _ = B.parse_page(HTML)
    rows = [
        {'runner_id': 'r3', 'horse_no': 3, 'finish_position': 4,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r1', 'horse_no': 1, 'finish_position': 3,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r2', 'horse_no': 2, 'finish_position': 2,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r4', 'horse_no': 4, 'finish_position': 1,
         'finish_time': None, 'margin': None},
    ]
    patches, reasons = B.classify_race(rows, page)
    assert patches == {}
    assert any(key.startswith('mismatch') for key in reasons)


class _FakeQuery:
    def __init__(self, log, table):
        self.log = log
        self.table_name = table

    def update(self, patch):
        self.log.append(('update', self.table_name, dict(patch)))
        return self

    def eq(self, column, value):
        self.log.append(('eq', column, value))
        return self

    def execute(self):
        self.log.append(('execute',))
        return None


class _FakeSupabase:
    def __init__(self):
        self.log = []

    def table(self, name):
        return _FakeQuery(self.log, name)


def test_apply_updates_is_update_only():
    sb = _FakeSupabase()
    ok, failed = B.apply_updates(sb, [('r1', {'margin': 1.5})], workers=1)
    assert (ok, failed) == (1, 0)
    assert [entry[0] for entry in sb.log] == ['update', 'eq', 'execute']
    assert sb.log[0][1] == 'race_runners'
    assert sb.log[1] == ('eq', 'runner_id', 'r1')


def test_apply_updates_empty_is_noop():
    sb = _FakeSupabase()
    assert B.apply_updates(sb, [], workers=2) == (0, 0)
    assert sb.log == []


def test_apply_updates_retries_then_reports_failure(monkeypatch):
    attempts = []

    class _FailingQuery:
        def update(self, patch):
            return self

        def eq(self, column, value):
            return self

        def execute(self):
            attempts.append(1)
            raise RuntimeError('boom')

    class _FailingSupabase:
        def table(self, name):
            return _FailingQuery()

    monkeypatch.setattr(B.time, 'sleep', lambda seconds: None)
    ok, failed = B.apply_updates(_FailingSupabase(), [('r1', {'margin': 1.0})], workers=1)
    assert (ok, failed) == (0, 1)
    assert len(attempts) == 4


def test_rerun_skips_races_already_filled():
    page, _ = B.parse_page(HTML)
    race_meta = {
        'R1': {'race_id': 'R1', 'race_date': '2025-10-01', 'venue': 'ST', 'race_no': 1},
    }
    rows = [
        {'runner_id': 'r3', 'race_id': 'R1', 'horse_no': 3, 'finish_position': 1,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r1', 'race_id': 'R1', 'horse_no': 1, 'finish_position': 2,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r2', 'race_id': 'R1', 'horse_no': 2, 'finish_position': 3,
         'finish_time': None, 'margin': None},
        {'runner_id': 'r4', 'race_id': 'R1', 'horse_no': 4, 'finish_position': 4,
         'finish_time': None, 'margin': None},
    ]
    args = SimpleNamespace(venue=None, start=None, end=None, order='newest', max_races=0)
    assert len(B.select_races(race_meta, rows, args)) == 1

    patches, _ = B.classify_race(rows, page)
    assert patches
    for row in rows:  # emulate the DB write landing
        row.update(patches[row['runner_id']])

    assert B.select_races(race_meta, rows, args) == []
    assert B.classify_race(rows, page)[0] == {}


def test_report_shows_failed_and_remaining_nulls():
    payload = {
        'generated_at': '2026-11-29T09:00:00+08:00',
        'scope': {'start': None, 'end': None, 'venue': None, 'order': 'newest',
                  'max_races': 0, 'dry_run': False},
        'by_month': {},
        'totals': {'races': 0, 'importer_gap': 0, 'official_missing': 0,
                   'format_missing': 0, 'fetch_error': 0,
                   'patched_time': 0, 'patched_margin': 0},
        'applied_rows': 2,
        'failed_rows': 1,
        'remaining_nulls': {'finish_time': 3, 'margin': 4},
        'coverage_before': {},
        'coverage_after': {},
    }
    text = B.build_report(payload)
    assert '失敗 1 列' in text
    assert 'finish_time 3 列' in text
    assert 'margin 4 列' in text