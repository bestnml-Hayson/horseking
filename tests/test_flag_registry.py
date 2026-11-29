import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, 'config', 'model_profiles.json')
FLAGS = os.path.join(ROOT, 'FLAGS.md')


def _config():
    with open(CONFIG, encoding='utf-8') as fh:
        return json.load(fh)


def _flags_text():
    with open(FLAGS, encoding='utf-8') as fh:
        return fh.read()


def test_every_exp_profile_is_listed_in_flags_md():
    cfg = _config()
    text = _flags_text()
    exp_profiles = sorted(k for k in cfg['profiles'] if k.startswith('exp_'))
    assert exp_profiles, 'config has no exp_* profiles'
    missing = [name for name in exp_profiles if f'`{name}`' not in text]
    assert missing == [], f'exp_* profiles missing from FLAGS.md: {missing}'
