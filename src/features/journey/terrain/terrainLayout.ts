/**
 * Lays daily work activity out on the 3D terrain grid: weeks left-to-right along X,
 * weekdays Sunday-to-Saturday along Z, and submission count rising vertically along Y
 * on a gently damped square-root curve. Kept free of three.js for testing.
 */
import {
  activityWeeks,
  dayWork,
  monthLabels,
  type DailyWorkActivity,
  type DailyWorkAlgorithm,
  type DailyWorkDay,
} from '../activityGrid'

export const TILE_PITCH = 0.78
export const MIN_COLUMN_HEIGHT = 0.35
export const MAX_COLUMN_HEIGHT = 6.2
/** Reference ceiling so a sparse year doesn't turn a 1-submission day into a skyscraper. */
export const HEIGHT_SCALE_FLOOR = 16
export const WEEKDAY_ROWS = 7

export type DailyWorkTile = {
  /** Calendar slot index (column * 7 + row). */
  slot: number
  /** Index inside ``columns`` when practised, otherwise null. */
  columnIndex: number | null
  column: number
  row: number
  x: number
  z: number
  day: DailyWorkDay | null
  count: number
  slugs: string[]
  height: number
}

export type DailyWorkTerrainLayout = {
  weeks: (DailyWorkDay | null)[][]
  weekCount: number
  width: number
  depth: number
  maxCount: number
  maxHeight: number
  totalSubmissions: number
  activeDays: number
  tiles: DailyWorkTile[]
  columns: DailyWorkTile[]
  months: { week: number; x: number; label: string }[]
}

/**
 * Gently damped (square-root) vertical height for a day's submission count:
 * unpractised days rest flat on the floor (0); 1–2 submission days stay clearly raised
 * while peak days stand out without dwarfing the rest of the calendar.
 */
export function columnHeight(count: number, maxCount: number): number {
  if (count <= 0) return 0
  const reference = Math.max(maxCount, count, HEIGHT_SCALE_FLOOR)
  const ratio = Math.sqrt(count / reference)
  return MIN_COLUMN_HEIGHT + (MAX_COLUMN_HEIGHT - MIN_COLUMN_HEIGHT) * ratio
}

/**
 * Color-ramp position in [0, 1) for a positive submission count: 1 submission sits at the
 * cool end (0) and each additional submission shifts toward the warm end.
 */
export const submissionHeat = (count: number) => 1 - Math.pow(Math.max(count, 1), -0.75)

/** A submission's 0-100 score rounded down to its ten: 0, 10 … 90, with 100 for a perfect score only. */
export const scoreBucket = (score: number) => Math.min(Math.max(Math.floor(score / 10) * 10, 0), 100)

/**
 * Which section (0 is the first submission, on top) the inspector is showing. The inspector reports a position between 0.92 (first submission) and 0.15 (last); sections are equal
 * slices, so recover which submission it means.
 */
export function sectionAt(sliceFraction: number, sectionCount: number): number {
  const index = Math.round(((0.92 - sliceFraction) / 0.77) * (sectionCount - 1))
  return Math.min(Math.max(index, 0), sectionCount - 1)
}

/** The middle of the section the inspector is showing, as a fraction of the column's height. */
export const sectionFraction = (sliceFraction: number, sectionCount: number) =>
  (sectionCount - sectionAt(sliceFraction, sectionCount) - 0.5) / sectionCount

export type PractisedAlgorithm = {
  slug: string
  algorithm: string
  submissions: number
  days: number
}

export type FilteredTileWork = {
  count: number
  slugs: string[]
  /** True when the day had practice, but none matching the active algorithm filter. */
  dimmed: boolean
}

/**
 * A day's matching submission count and algorithm slugs under an optional algorithm filter.
 * With no algorithms selected, returns the tile's full totals unchanged.
 */
export function filteredTileWork(tile: DailyWorkTile, selectedAlgorithms: readonly string[]): FilteredTileWork {
  if (!tile.day) return { count: 0, slugs: [], dimmed: false }
  if (!selectedAlgorithms.length) return { count: tile.count, slugs: tile.slugs, dimmed: false }
  const allowed = new Set(selectedAlgorithms)
  let count = 0
  const slugs: string[] = []
  for (const segment of tile.day.segments) {
    if (segment.count > 0 && allowed.has(segment.slug)) {
      count += segment.count
      if (!slugs.includes(segment.slug)) slugs.push(segment.slug)
    }
  }
  return { count, slugs, dimmed: tile.count > 0 && count === 0 }
}

/**
 * Practised algorithms across the terrain window in catalog order (plus any selected slug),
 * along with each algorithm's total submissions and active day count.
 */
export function practisedAlgorithms(
  layout: DailyWorkTerrainLayout,
  algorithmOrder: readonly DailyWorkAlgorithm[],
  selectedAlgorithms: readonly string[] = [],
): PractisedAlgorithm[] {
  const stats = new Map<string, { submissions: number; days: number }>()
  for (const tile of layout.columns) {
    const seen = new Set<string>()
    for (const segment of tile.day?.segments ?? []) {
      if (segment.count <= 0) continue
      const entry = stats.get(segment.slug) ?? { submissions: 0, days: 0 }
      entry.submissions += segment.count
      if (!seen.has(segment.slug)) {
        entry.days += 1
        seen.add(segment.slug)
      }
      stats.set(segment.slug, entry)
    }
  }
  const names = new Map(algorithmOrder.map((item) => [item.slug, item.algorithm]))
  const ordered: string[] = []
  for (const item of algorithmOrder) {
    if (stats.has(item.slug) || selectedAlgorithms.includes(item.slug)) ordered.push(item.slug)
  }
  for (const slug of [...stats.keys(), ...selectedAlgorithms]) {
    if (!ordered.includes(slug)) ordered.push(slug)
  }
  return ordered.map((slug) => ({
    slug,
    algorithm: names.get(slug) ?? slug,
    submissions: stats.get(slug)?.submissions ?? 0,
    days: stats.get(slug)?.days ?? 0,
  }))
}

export function dailyWorkTerrainLayout(activity: DailyWorkActivity): DailyWorkTerrainLayout {
  const weeks = activityWeeks(activity.days)
  const weekCount = weeks.length
  if (!weekCount) {
    return {
      weeks,
      weekCount: 0,
      width: 0,
      depth: 0,
      maxCount: 0,
      maxHeight: 0,
      totalSubmissions: 0,
      activeDays: 0,
      tiles: [],
      columns: [],
      months: [],
    }
  }

  let maxCount = 0
  let totalSubmissions = 0
  let activeDays = 0
  const workByDate = new Map<string, { total: number; slugs: string[] }>()
  for (const day of activity.days) {
    const work = dayWork(day)
    workByDate.set(day.date, work)
    if (work.total > 0) {
      activeDays += 1
      totalSubmissions += work.total
      if (work.total > maxCount) maxCount = work.total
    }
  }

  const xOf = (column: number) => (column - (weekCount - 1) / 2) * TILE_PITCH
  const zOf = (row: number) => (row - (WEEKDAY_ROWS - 1) / 2) * TILE_PITCH

  const tiles: DailyWorkTile[] = []
  const columns: DailyWorkTile[] = []
  for (let column = 0; column < weekCount; column += 1) {
    for (let row = 0; row < WEEKDAY_ROWS; row += 1) {
      const slot = column * WEEKDAY_ROWS + row
      const day = weeks[column]?.[row] ?? null
      const work = day ? workByDate.get(day.date) : undefined
      const count = work?.total ?? 0
      const slugs = work?.slugs ?? []
      const height = columnHeight(count, maxCount)
      const columnIndex = count > 0 ? columns.length : null
      const tile: DailyWorkTile = {
        slot,
        columnIndex,
        column,
        row,
        x: xOf(column),
        z: zOf(row),
        day,
        count,
        slugs,
        height,
      }
      tiles.push(tile)
      if (count > 0) columns.push(tile)
    }
  }

  return {
    weeks,
    weekCount,
    width: weekCount * TILE_PITCH,
    depth: WEEKDAY_ROWS * TILE_PITCH,
    maxCount,
    maxHeight: columnHeight(maxCount, maxCount),
    totalSubmissions,
    activeDays,
    tiles,
    columns,
    months: monthLabels(weeks).map(({ week, label }) => ({ week, x: xOf(week), label })),
  }
}
