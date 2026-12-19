import { describe, expect, it } from 'vitest'
import { shortDate, type DailyWorkActivity } from '../activityGrid'
import {
  HEIGHT_SCALE_FLOOR,
  MAX_COLUMN_HEIGHT,
  MIN_COLUMN_HEIGHT,
  TILE_PITCH,
  columnHeight,
  dailyWorkTerrainLayout,
  filteredTileWork,
  practisedAlgorithms,
  rowDays,
  scoreBucket,
  sectionAt,
  sectionFraction,
  submissionHeat,
} from './terrainLayout'

describe('columnHeight', () => {
  it('keeps unpractised days flat and scales submissions on a damped square-root curve', () => {
    expect(columnHeight(0, 10)).toBe(0)
    expect(columnHeight(-2, 10)).toBe(0)

    const one = columnHeight(1, 16)
    const four = columnHeight(4, 16)
    const sixteen = columnHeight(16, 16)
    expect(one).toBeGreaterThan(MIN_COLUMN_HEIGHT)
    expect(four).toBeGreaterThan(one)
    expect(sixteen).toBeCloseTo(MAX_COLUMN_HEIGHT)
    // Damped curve: 4× the submissions is less than 4× the height above baseline.
    expect((four - MIN_COLUMN_HEIGHT) / (one - MIN_COLUMN_HEIGHT)).toBeCloseTo(2)
  })

  it('uses the scale floor for sparse history and keeps 1-submission days raised next to large peaks', () => {
    expect(columnHeight(1, 1)).toBeCloseTo(columnHeight(1, HEIGHT_SCALE_FLOOR))
    expect(columnHeight(1, 1)).toBeLessThan(MAX_COLUMN_HEIGHT)
    expect(columnHeight(1, 100)).toBeGreaterThan(MIN_COLUMN_HEIGHT)
    expect(columnHeight(100, 100)).toBeCloseTo(MAX_COLUMN_HEIGHT)
  })
})

describe('submissionHeat', () => {
  it('starts at zero for one submission and rises toward one', () => {
    expect(submissionHeat(1)).toBe(0)
    expect(submissionHeat(4)).toBeGreaterThan(submissionHeat(2))
    expect(submissionHeat(20)).toBeGreaterThan(submissionHeat(4))
    expect(submissionHeat(20)).toBeLessThan(1)
  })
})

/** ``count`` consecutive days from ``from``, with submissions on the given day indexes. */
const daysFrom = (from: string, count: number, work: Record<number, DailyWorkActivity['days'][number]['segments']> = {}) =>
  Array.from({ length: count }, (_, index) => {
    const date = new Date(`${from}T12:00:00Z`)
    date.setUTCDate(date.getUTCDate() + index)
    return { date: date.toISOString().slice(0, 10), segments: work[index] ?? [] }
  })

describe('scoreBucket', () => {
  it('rounds down to the ten, keeping 100 for a perfect score', () => {
    expect([0, 9.9, 10, 47, 99.9, 100].map(scoreBucket)).toEqual([0, 0, 10, 40, 90, 100])
    expect([-5, 140].map(scoreBucket)).toEqual([0, 100])
  })
})

describe('sectionAt', () => {
  it('recovers every submission from the position the inspector reports', () => {
    for (const count of [2, 3, 7, 15]) {
      const reported = Array.from({ length: count }, (_, index) => 0.92 - (index / (count - 1)) * 0.77)
      expect(reported.map((fraction) => sectionAt(fraction, count))).toEqual(reported.map((_, index) => index))
    }
    expect(sectionAt(1, 1)).toBe(0)
  })
})

describe('sectionFraction', () => {
  it('centres on the equal section the inspector means, first submission on top', () => {
    expect(sectionFraction(1, 1)).toBe(0.5)
    expect(sectionFraction(0.92, 4)).toBeCloseTo(0.875)
    expect(sectionFraction(0.15, 4)).toBeCloseTo(0.125)
  })
})

describe('rowDays', () => {
  it('picks the row length from 15 to 20 that is closest to a square', () => {
    expect(rowDays(365)).toBe(19)
    expect(rowDays(366)).toBe(19)
    expect(rowDays(15 * 15)).toBe(15)
    expect(rowDays(17 * 17)).toBe(17)
  })

  it('stays inside the range for very short and very long histories', () => {
    expect(rowDays(3)).toBe(15)
    expect(rowDays(2000)).toBe(20)
  })
})

describe('dailyWorkTerrainLayout', () => {
  it('returns an empty layout when there are no days', () => {
    const empty = dailyWorkTerrainLayout({ windowEnd: '2026-03-01', days: [] })
    expect(empty.columnCount).toBe(0)
    expect(empty.rowCount).toBe(0)
    expect(empty.tiles).toEqual([])
    expect(empty.columns).toEqual([])
    expect(empty.maxHeight).toBe(0)
  })

  it('lays a year out in order from the top left, 19 days to a row', () => {
    const days = daysFrom('2025-12-20', 365)
    const layout = dailyWorkTerrainLayout({ windowEnd: days[364].date, days })
    expect([layout.columnCount, layout.rowCount]).toEqual([19, 20])
    expect(layout.width).toBeCloseTo(19 * TILE_PITCH)
    expect(layout.depth).toBeCloseTo(20 * TILE_PITCH)

    // One tile per day in date order, with no square skipped at a month change or at the end.
    expect(layout.tiles.map((tile) => tile.day.date)).toEqual(days.map((day) => day.date))
    layout.tiles.forEach((tile, index) => {
      expect([tile.row, tile.column]).toEqual([Math.floor(index / 19), index % 19])
    })
    const [first, second] = layout.tiles
    expect(first.x).toBe(Math.min(...layout.tiles.map((tile) => tile.x)))
    expect(first.z).toBe(Math.min(...layout.tiles.map((tile) => tile.z)))
    expect(second.x - first.x).toBeCloseTo(TILE_PITCH)
    expect(layout.tiles[19].x).toBe(first.x)
    expect(layout.tiles[19].z - first.z).toBeCloseTo(TILE_PITCH)

    // Dec 31 and Jan 1 sit side by side; only the tint changes.
    expect(layout.tiles[12].column - layout.tiles[11].column).toBe(1)
    expect(layout.tiles[12].tinted).not.toBe(layout.tiles[11].tinted)

    expect(layout.rowLabels).toHaveLength(20)
    expect(layout.rowLabels[1]).toEqual({ z: layout.tiles[19].z, label: shortDate('2026-01-08') })
  })

  it('extrudes practised days into columns', () => {
    const layout = dailyWorkTerrainLayout({
      windowEnd: '2026-03-10',
      days: daysFrom('2026-03-02', 9, {
        0: [{ slug: 'heap', count: 1 }],
        2: [{ slug: 'heap', count: 2 }, { slug: 'trees', count: 3 }],
        7: [{ slug: 'trees', count: 10 }],
      }),
    })
    expect(layout.activeDays).toBe(3)
    expect(layout.totalSubmissions).toBe(16)
    expect(layout.maxCount).toBe(10)
    expect(layout.tiles[1].columnIndex).toBeNull()
    expect(layout.tiles[1].height).toBe(0)
    expect(layout.columns.map((column) => [column.day.date, column.count, column.columnIndex])).toEqual([
      ['2026-03-02', 1, 0],
      ['2026-03-04', 5, 1],
      ['2026-03-09', 10, 2],
    ])
    expect(layout.columns[1].slugs).toEqual(['heap', 'trees'])
    expect(layout.columns[0].height).toBeLessThan(layout.columns[1].height)
    expect(layout.columns[1].height).toBeLessThan(layout.columns[2].height)
    expect(layout.maxHeight).toBeCloseTo(layout.columns[2].height)
  })
})

describe('filteredTileWork and practisedAlgorithms', () => {
  const activity: DailyWorkActivity = {
    windowEnd: '2026-03-04',
    days: [
      { date: '2026-03-02', segments: [{ slug: 'heap', count: 2 }, { slug: 'trees', count: 3 }] },
      { date: '2026-03-03', segments: [] },
      { date: '2026-03-04', segments: [{ slug: 'trees', count: 4 }, { slug: 'custom', count: 1 }] },
    ],
  }

  it('filters a tile to matching algorithms and marks non-matching practised days as dimmed', () => {
    const layout = dailyWorkTerrainLayout(activity)
    // Unfiltered returns full day totals
    expect(filteredTileWork(layout.tiles[0], [])).toEqual({ count: 5, slugs: ['heap', 'trees'], dimmed: false })
    // Mixed day keeps only matching segments
    expect(filteredTileWork(layout.tiles[0], ['heap'])).toEqual({ count: 2, slugs: ['heap'], dimmed: false })
    // Unpractised day stays undimmed
    expect(filteredTileWork(layout.tiles[1], ['heap'])).toEqual({ count: 0, slugs: [], dimmed: false })
    // Practised day without matching algorithm is dimmed
    expect(filteredTileWork(layout.tiles[2], ['heap'])).toEqual({ count: 0, slugs: [], dimmed: true })
  })

  it('lists practised algorithms in catalog order with totals, plus unknown and selected slugs', () => {
    const layout = dailyWorkTerrainLayout(activity)
    const order = [
      { algorithm: 'Binary Search', slug: 'binary-search' },
      { algorithm: 'Trees', slug: 'trees' },
      { algorithm: 'Heap', slug: 'heap' },
    ]
    expect(practisedAlgorithms(layout, order, ['binary-search', 'extra'])).toEqual([
      { slug: 'binary-search', algorithm: 'Binary Search', submissions: 0, days: 0 },
      { slug: 'trees', algorithm: 'Trees', submissions: 7, days: 2 },
      { slug: 'heap', algorithm: 'Heap', submissions: 2, days: 1 },
      { slug: 'custom', algorithm: 'custom', submissions: 1, days: 1 },
      { slug: 'extra', algorithm: 'extra', submissions: 0, days: 0 },
    ])
  })
})
