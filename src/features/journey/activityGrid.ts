/**
 * Daily activity as the server sends it, and the calendar/date readings Journey's 3D terrain takes from it
 * (weeks × weekdays for the rectangular grid, and row dates / month tinting for the square grid).
 */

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

const weekday = (date: string) => new Date(`${date}T12:00:00`).getDay()
const monthFormatter = new Intl.DateTimeFormat(undefined, { month: 'short' })
const shortDateFormatter = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' })

/** Weeks of seven slots, Sunday to Saturday; ``null`` before the first day and after the last. */
export function activityWeeks(days: DailyWorkDay[]): (DailyWorkDay | null)[][] {
  if (!days.length) return []
  const slots: (DailyWorkDay | null)[] = [...Array(weekday(days[0].date)).fill(null), ...days]
  while (slots.length % 7) slots.push(null)
  return Array.from({ length: slots.length / 7 }, (_, index) => slots.slice(index * 7, index * 7 + 7))
}

/** A label for each week that starts a new month (the first week only if a full label fits). */
export function monthLabels(weeks: (DailyWorkDay | null)[][]): { week: number; label: string }[] {
  const labels: { week: number; label: string }[] = []
  let previous = ''
  weeks.forEach((week, index) => {
    const first = week.find((day): day is DailyWorkDay => day !== null)
    if (!first) return
    const month = first.date.slice(0, 7)
    if (month !== previous) {
      // A partial first week too close to the next month would crowd its label.
      if (index > 0 || weeks.length < 3 || weeks[2]?.find(Boolean)?.date.slice(0, 7) === month) {
        labels.push({ week: index, label: monthFormatter.format(new Date(`${first.date}T12:00:00`)) })
      }
      previous = month
    }
  })
  return labels
}

/** A compact date, such as "Mar 4". */
export const shortDate = (date: string) => shortDateFormatter.format(new Date(`${date}T12:00:00`))

/** Months counted across years, so neighbouring months always differ by one. */
export const monthIndex = (date: string) => Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7)) - 1

/** The algorithms a day had work in, and its total. */
export const dayWork = (day: DailyWorkDay) => ({
  total: day.segments.reduce((sum, segment) => sum + segment.count, 0),
  slugs: [...new Set(day.segments.filter((segment) => segment.count > 0).map((segment) => segment.slug))],
})
