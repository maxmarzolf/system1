/** Daily activity as the server sends it, and the small readings Journey's 3D grid takes from it. */

export type DailyWorkSegment = {
  slug: string
  count: number
}

export type DailyWorkDay = {
  date: string
  segments: DailyWorkSegment[]
}

export type DailyWorkActivity = {
  windowStart?: string
  windowEnd: string
  days: DailyWorkDay[]
}

export type DailyWorkAlgorithm = {
  algorithm: string
  slug: string
}

const shortDateFormatter = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' })

/** A compact date, such as "Mar 4". */
export const shortDate = (date: string) => shortDateFormatter.format(new Date(`${date}T12:00:00`))

/** Months counted across years, so neighbouring months always differ by one. */
export const monthIndex = (date: string) => Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7)) - 1

/** The algorithms a day had work in, and its total. */
export const dayWork = (day: DailyWorkDay) => ({
  total: day.segments.reduce((sum, segment) => sum + segment.count, 0),
  slugs: [...new Set(day.segments.filter((segment) => segment.count > 0).map((segment) => segment.slug))],
})
