#!/usr/bin/env python3
"""Production smoke test: open the live dashboard and click horses with drift.

Regression target: b5b96b3 (odds-drift points `[ts, odds]` vs `{t, o}`).
Checks, on the production alias:
  1. dashboard renders (race pills + horse table, no "Application error")
  2. clicking a horse opens the detail drawer
  3. the drawer renders the 市場動態 (drift) card for a runner that has drift
  4. zero uncaught page errors and zero console errors (favicon 404 ignored)
Browser is always closed in `finally` so the RaceTick scraper is not disturbed.

Read-only: no DB writes, no model changes. Exit code 1 on any failed assertion.
"""
import argparse
import json
import os
import sys
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

HKT = ZoneInfo('Asia/Hong_Kong')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = 'https://horse-ai-live.vercel.app'
IGNORE_CONSOLE = ('favicon.ico',)

ERROR_BANNER = 'Application error'


def _is_ignored(text: str) -> bool:
    return any(pat in text for pat in IGNORE_CONSOLE)


def _assert(cond, message, failures):
    if not cond:
        failures.append(message)


def run(url: str, race_index: int, out_json: str) -> int:
    failures: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []
    result: dict = {
        'url': url,
        'checked_at': datetime.now(HKT).isoformat(),
        'race_index': race_index,
        'drawer_opened': 0,
        'drift_visible': 0,
        'console_errors': console_errors,
        'page_errors': page_errors,
        'failures': failures,
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1400, 'height': 1000})
        page = context.new_page()

        page.on('console', lambda msg: console_errors.append(msg.text)
                if msg.type == 'error' and not _is_ignored(msg.text) else None)
        page.on('pageerror', lambda exc: page_errors.append(str(exc)))

        try:
            page.goto(url, wait_until='domcontentloaded', timeout=60000)
            page.wait_for_selector('button.race-pill', timeout=60000)
            pills = page.locator('button.race-pill')
            result['race_pills'] = pills.count()
            _assert(pills.count() > 0, 'no race pills rendered', failures)

            if pills.count() > race_index:
                pills.nth(race_index).click()
            page.wait_for_selector('button.horse-name-link', timeout=60000)

            # Open the first horse of the selected race (all tracked runners carry drift today).
            page.locator('button.horse-name-link').first.click()
            page.wait_for_selector('.drawer-panel', state='visible', timeout=30000)
            result['drawer_opened'] += 1
            result['first_horse'] = page.locator('.drawer-title').first.inner_text()

            drawer_text = page.locator('.drawer-panel').first.inner_text()
            has_drift = '市場動態' in drawer_text
            result['drift_visible'] += 1 if has_drift else 0
            _assert(has_drift, 'drawer missing 市場動態 card (drift not rendered)', failures)
            _assert(ERROR_BANNER not in page.content(), 'page shows "Application error"', failures)

            # Close and open a second horse to prove the drawer is repeatable.
            page.locator('.drawer-close').first.click()
            page.wait_for_selector('.drawer-panel', state='detached', timeout=15000)
            links = page.locator('button.horse-name-link')
            if links.count() > 1:
                links.nth(1).click()
                page.wait_for_selector('.drawer-panel', state='visible', timeout=30000)
                result['drawer_opened'] += 1
                if '市場動態' in page.locator('.drawer-panel').first.inner_text():
                    result['drift_visible'] += 1
                _assert(ERROR_BANNER not in page.content(), 'page shows "Application error" after second click', failures)

            shot = os.path.join(ROOT, 'reports', 'prod_smoke_2026-11-29.png')
            page.screenshot(path=shot, full_page=False)
            result['screenshot'] = shot
        except Exception as exc:  # noqa: BLE001 - report, never crash the runner
            failures.append(f'{type(exc).__name__}: {exc}')
            result['traceback'] = traceback.format_exc()
        finally:
            context.close()
            browser.close()

    _assert(not page_errors, f'{len(page_errors)} uncaught page error(s)', failures)
    _assert(not console_errors, f'{len(console_errors)} console error(s)', failures)

    result['ok'] = not failures
    with open(out_json, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: result[k] for k in
                      ('ok', 'race_pills', 'drawer_opened', 'drift_visible',
                       'console_errors', 'page_errors', 'failures')},
                     ensure_ascii=False))
    return 0 if result['ok'] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description='Production smoke test for the horse dashboard')
    parser.add_argument('--url', default=DEFAULT_URL)
    parser.add_argument('--race-index', type=int, default=0, help='0-based race pill index')
    parser.add_argument('--out', default=os.path.join(ROOT, 'reports', 'prod_smoke_2026-11-29.json'))
    args = parser.parse_args()
    return run(args.url, args.race_index, args.out)


if __name__ == '__main__':
    sys.exit(main())
