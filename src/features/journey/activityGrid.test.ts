import { describe, expect, it } from 'vitest'
import { dayWork, monthIndex, shortDate } from './activityGrid'

describe('monthIndex', () => {
  it('moves by one between neighbouring months, across a year too', () => {
    expect(monthIndex('2026-03-31')).toBe(monthIndex('2026-03-01'))
    expect(monthIndex('2027-01-01') - monthIndex('2026-12-31')).toBe(1)
  })
})

describe('shortDate', () => {
  it('names the calendar day without shifting it by time zone', () => {
    expect(shortDate('2026-03-04')).toBe(
      new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(new Date(2026, 2, 4)),
    )
  })
})

describe('dayWork', () => {
  it('totals a day and lists its algorithms once', () => {
    expect(dayWork({ date: 'd', segments: [{ slug: 'heap', count: 2 }, { slug: 'heap', count: 1 }, { slug: 'trie', count: 0 }] }))
      .toEqual({ total: 3, slugs: ['heap'] })
  })
})
