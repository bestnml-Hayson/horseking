import pytest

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