import snapshot_flags as F


def test_flags_default_off_and_missing_or_bad_file_keeps_defaults(tmp_path):
    missing = tmp_path / 'missing.json'
    assert F.enabled('exp_close_special_capture', path=str(missing)) is False
    assert F.load_flags(str(missing)) == F.DEFAULTS

    bad = tmp_path / 'bad.json'
    bad.write_text('not json', encoding='utf-8')
    assert F.load_flags(str(bad)) == F.DEFAULTS
    assert F.enabled('exp_close_special_capture', path=str(bad)) is False


def test_flags_read_file_ignore_comments_and_unknown_names(tmp_path):
    path = tmp_path / 'flags.json'
    path.write_text(
        '{"_comment": "notes", "exp_close_special_capture": true}',
        encoding='utf-8')
    flags = F.load_flags(str(path))
    assert flags['exp_close_special_capture'] is True
    assert '_comment' not in flags
    assert F.enabled('exp_close_special_capture', path=str(path)) is True
    assert F.enabled('exp_not_registered', path=str(path)) is False

    assert F.load_flags()['exp_close_special_capture'] is False
