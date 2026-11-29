import test from 'node:test'
import assert from 'node:assert/strict'

import { normalizeDriftPoints, normalizeOddsDriftRunners } from '../lib/supabase-client'

test('array-form points from odds_injection.py become {t, o}', () => {
  assert.deepEqual(
    normalizeDriftPoints([[1732800000, 5.4], [1732800900, 4.8]]),
    [{ t: 1732800000, o: 5.4 }, { t: 1732800900, o: 4.8 }],
  )
})

test('object-form points pass through unchanged', () => {
  assert.deepEqual(
    normalizeDriftPoints([{ t: 1, o: 2.5 }]),
    [{ t: 1, o: 2.5 }],
  )
})

test('mixed and malformed points are filtered without throwing', () => {
  assert.deepEqual(
    normalizeDriftPoints([[1, 3], { t: 2, o: 4 }, [3], ['a', 5], null, 'x', { t: null, o: 1 }]),
    [{ t: 1, o: 3 }, { t: 2, o: 4 }],
  )
  assert.deepEqual(normalizeDriftPoints(undefined), [])
  assert.deepEqual(normalizeDriftPoints('bad'), [])
})

test('runners keep open/last and gain normalized points', () => {
  const map = normalizeOddsDriftRunners({
    R001: { open: 5.0, last: 4.2, open_at: 'a', last_at: 'b', points: [[1, 5.0], [2, 4.2]] },
  })
  const entry = map.get('R001')
  assert.ok(entry)
  assert.equal(entry.open, 5.0)
  assert.equal(entry.last, 4.2)
  assert.equal(entry.open_at, 'a')
  assert.deepEqual(entry.points, [{ t: 1, o: 5.0 }, { t: 2, o: 4.2 }])
})

test('runners without numeric open/last are dropped', () => {
  const map = normalizeOddsDriftRunners({
    ok: { open: 2, last: 3, points: [] },
    missing: { points: [] },
    nulls: { open: null, last: null },
    stringy: { open: '2', last: '3' },
  })
  assert.deepEqual([...map.keys()], ['ok'])
  assert.deepEqual([...normalizeOddsDriftRunners(null).keys()], [])
})
