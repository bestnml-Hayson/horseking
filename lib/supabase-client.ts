import { createBrowserClient } from '@supabase/ssr'
import type { Race, RaceRunner, ModelPrediction, Horse, HorseDetail, RaceRow } from './types'

function getSupabase() {
  return createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
  )
}

function getHKTDate(): string {
  const now = new Date()
  const hktStr = now.toLocaleDateString('en-CA', { timeZone: 'Asia/Hong_Kong' })
  return hktStr
}

export async function fetchLatestRaces(): Promise<Race[]> {
  const supabase = getSupabase()
  const today = getHKTDate()
  console.log(`[fetchLatestRaces] today = ${today}`)

  // Priority 1: Find today/future races with runners (fully populated)
  const { data: allCandidateRaces, error: candidateError } = await supabase
    .from('races')
    .select('race_id, race_date, venue, race_time')
    .gte('race_date', today)
    .order('race_date', { ascending: true })
    .order('race_no', { ascending: true })

  if (candidateError) {
    console.error('[fetchLatestRaces] candidate query error:', candidateError)
    throw candidateError
  }

  console.log(`[fetchLatestRaces] races >= ${today}: ${allCandidateRaces?.length ?? 0} found`)
  if (allCandidateRaces && allCandidateRaces.length > 0) {
    console.log(`[fetchLatestRaces] first 3 candidates:`, allCandidateRaces.slice(0, 3).map(r => `${r.race_id} (${r.race_date} ${r.venue})`))
  }

  // Check which future races have runners
  let targetDate: string | null = null
  let targetVenue: string | null = null

  if (allCandidateRaces && allCandidateRaces.length > 0) {
    const raceIds = allCandidateRaces.map(r => r.race_id)
    const { data: existingRunners, error: runnersError } = await supabase
      .from('race_runners')
      .select('race_id')
      .in('race_id', raceIds)

    if (runnersError) {
      console.error('[fetchLatestRaces] runner check error:', runnersError)
    }

    const validRaceIds = new Set(existingRunners?.map(r => r.race_id) ?? [])
    console.log(`[fetchLatestRaces] runners found for ${validRaceIds.size} of ${raceIds.length} candidate races`)

    // Find first future race date with runners
    for (const race of allCandidateRaces) {
      if (validRaceIds.has(race.race_id)) {
        targetDate = race.race_date
        targetVenue = race.venue
        break
      }
    }

    // Priority 2: If no runners yet, still return future races (runners may be populating)
    if (!targetDate) {
      console.log(`[fetchLatestRaces] No runners for future races yet, using first available future race day`)
      const firstFutureRace = allCandidateRaces[0]
      targetDate = firstFutureRace.race_date
      targetVenue = firstFutureRace.venue
    }
  }

  // Priority 3: Only fall back to past races if NO future races exist at all
  if (!targetDate) {
    console.log(`[fetchLatestRaces] No future races found, looking for most recent past race`)
    const { data: recentRaces } = await supabase
      .from('races')
      .select('race_id, race_date, venue, race_time, is_finished')
      .lte('race_date', today)
      .order('race_date', { ascending: false })
      .limit(30)

    if (recentRaces && recentRaces.length > 0) {
      const uniqueDates = Array.from(new Set(recentRaces.map(r => `${r.race_date}|${r.venue}`)))
      console.log(`[fetchLatestRaces] checking ${uniqueDates.length} recent date/venue combos`)
      for (const dv of uniqueDates) {
        const [d, v] = dv.split('|')
        const dayRaces = recentRaces.filter(r => r.race_date === d && r.venue === v)
        const dayRaceIds = dayRaces.map(r => r.race_id)
        const { data: existingRunners } = await supabase
          .from('race_runners')
          .select('race_id')
          .in('race_id', dayRaceIds)
        const validIds = new Set(existingRunners?.map(r => r.race_id) ?? [])
        if (validIds.size > 0) {
          targetDate = d
          targetVenue = v
          break
        }
      }
    }
  }

  if (!targetDate || !targetVenue) {
    console.warn('[fetchLatestRaces] No races with runners found')
    return []
  }

  console.log(`[fetchLatestRaces] Locking to ${targetDate} ${targetVenue}`)

  const { data, error } = await supabase
    .from('races')
    .select('*')
    .eq('race_date', targetDate)
    .eq('venue', targetVenue)
    .order('race_no', { ascending: true })

  if (error) {
    console.error('[fetchLatestRaces] races query error:', error)
    throw error
  }
  console.log(`[fetchLatestRaces] Found ${data?.length ?? 0} races at ${targetVenue}`)
  return data ?? []
}

export async function fetchRaceRunners(raceId: string): Promise<RaceRunner[]> {
  const supabase = getSupabase()
  const { data, error } = await supabase
    .from('race_runners')
    .select('*')
    .eq('race_id', raceId)
    .order('horse_no', { ascending: true })

  if (error) {
    console.error('[fetchRaceRunners] error:', error)
    throw error
  }
  return data ?? []
}

export async function fetchPredictions(raceId: string): Promise<ModelPrediction[]> {
  const supabase = getSupabase()
  const { data, error } = await supabase
    .from('model_predictions')
    .select('*')
    .eq('race_id', raceId)

  if (error) {
    console.error('[fetchPredictions] error:', error)
    throw error
  }
  return data ?? []
}

export async function fetchHorses(horseIds: string[]): Promise<Horse[]> {
  if (horseIds.length === 0) return []
  const supabase = getSupabase()
  const { data, error } = await supabase
    .from('horses')
    .select('horse_id, horse_name, country')
    .in('horse_id', horseIds)

  if (error) {
    console.error('[fetchHorses] error:', error)
    throw error
  }
  return data ?? []
}

export async function fetchHorseDetail(horseId: string): Promise<HorseDetail | null> {
  const supabase = getSupabase()

  const { data: horse, error: horseError } = await supabase
    .from('horses')
    .select('horse_id, horse_name, country')
    .eq('horse_id', horseId)
    .single()

  if (horseError || !horse) return null

  const { data: results, error: resultsError } = await supabase
    .from('race_results')
    .select('*')
    .eq('horse_no', horseId)
    .order('race_date', { ascending: false })
    .limit(20)

  if (resultsError) {
    console.error('[fetchHorseDetail] race_results error:', resultsError)
  }

  const raceHistory = (results ?? []).map((r) => {
    const row = r as unknown as { race_id: string; race_date: string | null; venue: string | null; track_course: string | null; race_no: number | null; distance: number | null; going: string | null; finish_position: number | null; horse_no: number; win_odds: number | null; jockey: string | null; trainer: string | null }
    return {
      race_id: row.race_id,
      race_date: row.race_date ?? null,
      venue: row.venue ?? null,
      track_course: row.track_course ?? null,
      race_no: row.race_no ?? null,
      distance: row.distance ?? null,
      going: row.going ?? null,
      finish_position: row.finish_position ?? null,
      horse_no: row.horse_no,
      win_odds: row.win_odds,
      jockey: row.jockey,
      trainer: row.trainer,
      weight_carried: null,
      draw: null,
      finish_time: null,
      form_history: null,
      official_rating: null,
      jockey_win_rate: null,
      trainer_win_rate: null,
      rest_days: null,
      recent_form_score: null,
      declared_weight: null,
    }
  })

  const totalStarts = raceHistory.length
  const totalWins = raceHistory.filter(r => r.finish_position === 1).length
  const top3Count = raceHistory.filter(r => r.finish_position != null && r.finish_position <= 3).length

  const recentForm = raceHistory.slice(0, 6).map(r => r.finish_position).filter((p): p is number => p != null)

  return {
    horse_id: horse.horse_id,
    horse_name: horse.horse_name,
    country: horse.country,
    recent_form: recentForm,
    race_history: raceHistory,
    total_starts: totalStarts,
    total_wins: totalWins,
    total_places: 0,
    total_shows: 0,
    total_fourth: 0,
    win_rate: totalStarts > 0 ? (totalWins / totalStarts) * 100 : 0,
    top3_rate: totalStarts > 0 ? (top3Count / totalStarts) * 100 : 0,
    top4_rate: 0,
    avg_odds: 0,
    venue_stats: [],
    best_distance: null,
    jockey_partners: [],
  }
}

/** A `!inner` embed on a to-one FK returns an object, not an array. */
function unwrapEmbed<T>(value: T | T[] | null | undefined): T | null {
  if (value == null) return null
  return Array.isArray(value) ? value[0] ?? null : value
}

/**
 * Fetch recent finish positions from race_runners for a batch of horse IDs.
 * Returns Map<horseId, formString> where formString is dash-separated positions (e.g. "6-7-3-9-9-5").
 * Uses race_runners table which has horse_id (horse code) and finish_position.
 * Filters out future races and null/invalid finish positions.
 */
export async function fetchRecentForm(horseIds: string[]): Promise<Map<string, string>> {
  if (horseIds.length === 0) return new Map()
  const supabase = getSupabase()
  const formMap = new Map<string, string>()

  const today = getHKTDate()

  const batchSize = 50
  for (let i = 0; i < horseIds.length; i += batchSize) {
    const batch = horseIds.slice(i, i + batchSize)
    // Ordering on the embedded `races` table is rejected by this PostgREST
    // (PGRST100), so the starts are dated and sorted here instead.
    // max-rows=1000 clamps limit() no matter what it says, so page by offset —
    // an unpaged batch lost roughly two thirds of every horse's starts.
    const collected: unknown[] = []
    for (let from = 0; ; from += 1000) {
      const { data, error } = await supabase
        .from('race_runners')
        .select('horse_id, finish_position, race_id, races!inner(race_date)')
        .in('horse_id', batch)
        .lt('races.race_date', today)
        .order('runner_id')
        .range(from, from + 999)

      if (error) {
        console.error('[fetchRecentForm] error:', error)
        break
      }
      const rows = data ?? []
      collected.push(...rows)
      if (rows.length < 1000) break
    }

    const grouped = new Map<string, Array<{ race_date: string; finish_position: number }>>()
    for (const r of collected) {
      const row = r as { horse_id: string; finish_position: number | null; race_id: string; races: { race_date: string } | Array<{ race_date: string }> | null }
      const raceDate = unwrapEmbed(row.races)?.race_date
      if (raceDate == null) continue
      if (row.finish_position != null && row.finish_position > 0 && row.finish_position <= 20) {
        const starts = grouped.get(row.horse_id) ?? []
        starts.push({ race_date: raceDate, finish_position: row.finish_position })
        grouped.set(row.horse_id, starts)
      }
    }

    for (const [horseId, starts] of Array.from(grouped.entries())) {
      const top6 = starts
        .sort((a, b) => b.race_date.localeCompare(a.race_date))
        .slice(0, 6)
        .map(s => s.finish_position)
      formMap.set(horseId, top6.join('-'))
    }
  }

  return formMap
}

export interface HorseRaceRecord {
  venue: string
  distance: number
  finish_position: number
  race_date: string
  class_level: string
  running_positions: string | null
  official_rating: number | null
  actual_weight: number | null
}

export async function fetchHorseRaceHistory(horseIds: string[]): Promise<Map<string, HorseRaceRecord[]>> {
  const historyMap = new Map<string, HorseRaceRecord[]>()
  if (horseIds.length === 0) return historyMap

  const supabase = getSupabase()
  const batchSize = 50
  for (let i = 0; i < horseIds.length; i += batchSize) {
    const batch = horseIds.slice(i, i + batchSize)

    // The server clamps every request to 1000 rows regardless of limit(), so a
    // 50-horse batch silently lost most of its history. Page by offset instead.
    for (let from = 0; ; from += 1000) {
      const { data, error } = await supabase
        .from('race_runners')
        .select('horse_id, finish_position, official_rating, actual_weight, sectional_times, races!inner(race_date, venue, distance, class_level)')
        .in('horse_id', batch)
        .not('finish_position', 'is', 'null')
        .order('runner_id')
        .range(from, from + 999)

      if (error) {
        console.error('[fetchHorseRaceHistory] error:', error)
        break
      }

      const rows = (data ?? []) as Array<{
        horse_id: string
        finish_position: number | null
        official_rating: number | null
        actual_weight: number | null
        sectional_times: string | null
        races: { race_date: string; venue: string; distance: number | null; class_level: string | null }
          | Array<{ race_date: string; venue: string; distance: number | null; class_level: string | null }>
          | null
      }>

      for (const row of rows) {
        if (row.finish_position == null || row.finish_position <= 0) continue
        const race = unwrapEmbed(row.races)
        if (!race?.venue || !race?.distance) continue

        const entry: HorseRaceRecord = {
          venue: race.venue,
          distance: race.distance,
          finish_position: row.finish_position,
          race_date: race.race_date,
          class_level: race.class_level ?? '',
          running_positions: row.sectional_times ?? null,
          official_rating: row.official_rating,
          actual_weight: row.actual_weight,
        }

        const existing = historyMap.get(row.horse_id) ?? []
        existing.push(entry)
        historyMap.set(row.horse_id, existing)
      }

      if (rows.length < 1000) break
    }
  }

  historyMap.forEach(records => {
    records.sort((a, b) => b.race_date.localeCompare(a.race_date))
  })

  return historyMap
}

export async function fetchAllRaceData(races: Race[]): Promise<Map<string, RaceRow[]>> {
  const result = new Map<string, RaceRow[]>()
  if (races.length === 0) return result

  const supabase = getSupabase()
  const raceIds = races.map(r => r.race_id)

  const [runnersRes, predictionsRes] = await Promise.all([
    supabase.from('race_runners').select('*').in('race_id', raceIds).order('horse_no', { ascending: true }),
    supabase.from('model_predictions').select('*').in('race_id', raceIds),
  ])

  const allRunners = runnersRes.data ?? []
  const allPredictions = predictionsRes.data ?? []

  const horseIds = Array.from(new Set(allRunners.map(r => r.horse_id)))
  const horses = await fetchHorses(horseIds)
  const horseMap = new Map(horses.map(h => [h.horse_id, h]))

  const predMap = new Map<string, ModelPrediction>()
  for (const p of allPredictions) {
    predMap.set(p.runner_id, p)
  }

  for (const race of races) {
    const runners = allRunners.filter(r => r.race_id === race.race_id)
    const rows: RaceRow[] = runners.map(r => ({
      ...r,
      horse_name: horseMap.get(r.horse_id)?.horse_name ?? r.horse_id,
      prediction: predMap.get(r.runner_id) ?? null,
    }))
    result.set(race.race_id, rows)
  }

  return result
}

export interface OddsDriftPoint {
  t: number
  o: number
}

export interface OddsDriftEntry {
  open: number
  last: number
  open_at?: string
  last_at?: string
  points: OddsDriftPoint[]
}

/**
 * odds_injection.py writes `points` as compact `[timestamp, odds]` pairs while
 * the UI renders `{t, o}` objects; accept both shapes so the drawer cannot
 * crash on a payload-format mismatch.
 */
export function normalizeDriftPoints(raw: unknown): OddsDriftPoint[] {
  if (!Array.isArray(raw)) return []
  const points: OddsDriftPoint[] = []
  for (const item of raw) {
    if (Array.isArray(item)) {
      const [t, o] = item as unknown[]
      if (typeof t === 'number' && typeof o === 'number' && Number.isFinite(t) && Number.isFinite(o)) {
        points.push({ t, o })
      }
      continue
    }
    if (item && typeof item === 'object') {
      const { t, o } = item as Partial<OddsDriftPoint>
      if (typeof t === 'number' && typeof o === 'number' && Number.isFinite(t) && Number.isFinite(o)) {
        points.push({ t, o })
      }
    }
  }
  return points
}

export function normalizeOddsDriftRunners(raw: unknown): Map<string, OddsDriftEntry> {
  const map = new Map<string, OddsDriftEntry>()
  if (!raw || typeof raw !== 'object') return map
  for (const [runnerId, value] of Object.entries(raw as Record<string, unknown>)) {
    if (!value || typeof value !== 'object') continue
    const entry = value as Partial<OddsDriftEntry> & { points?: unknown }
    if (typeof entry.open !== 'number' || typeof entry.last !== 'number') continue
    if (!Number.isFinite(entry.open) || !Number.isFinite(entry.last)) continue
    map.set(runnerId, {
      open: entry.open,
      last: entry.last,
      open_at: entry.open_at,
      last_at: entry.last_at,
      points: normalizeDriftPoints(entry.points),
    })
  }
  return map
}

/** Opening vs latest price, collected by scripts/odds_injection.py on every tick. */
export async function fetchOddsDrift(raceId: string): Promise<Map<string, OddsDriftEntry>> {
  try {
    const res = await fetch(`/api/odds-drift?raceId=${encodeURIComponent(raceId)}`, { cache: 'no-store' })
    if (!res.ok) return new Map()
    const json = await res.json()
    return normalizeOddsDriftRunners(json?.runners)
  } catch (e) {
    console.error('[fetchOddsDrift] error:', e)
    return new Map()
  }
}
