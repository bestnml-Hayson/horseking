#!/usr/bin/env python3
"""Snapshot experiment flags (config/snapshot_flags.json).

Stdlib only: tick_gate runs on the bare GitHub runner before any pip install.
Every flag defaults to off, a missing or malformed file changes nothing, and
keys starting with "_" are comments, never flags.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLAGS_PATH = os.path.join(ROOT, 'config', 'snapshot_flags.json')
DEFAULTS = {'exp_close_special_capture': False}


def load_flags(path=None):
    flags = dict(DEFAULTS)
    try:
        with open(path or FLAGS_PATH, encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return flags
    if isinstance(data, dict):
        for key, value in data.items():
            if key.startswith('_'):
                continue
            flags[key] = bool(value)
    return flags


def enabled(name, path=None):
    return bool(load_flags(path).get(name, False))
