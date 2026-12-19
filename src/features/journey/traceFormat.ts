/** Loose-record access and formatting shared by the submission detail views. */

export type LooseRecord = Record<string, unknown>

export const asRecord = (value: unknown): LooseRecord =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as LooseRecord : {}

export const asRecords = (value: unknown): LooseRecord[] =>
  Array.isArray(value) ? value.filter((item): item is LooseRecord => Boolean(item) && typeof item === 'object' && !Array.isArray(item)) : []

export const formatLatency = (value: unknown) =>
  typeof value === 'number' ? (value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${value} ms`) : null

export const formatElapsed = (elapsedMs: number) => {
  if (!elapsedMs) return ''
  const seconds = Math.round(elapsedMs / 1000)
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`
}

export const overallScore = (evaluation: Record<string, unknown>) => {
  const score = evaluation.score
  const overall = score && typeof score === 'object' ? (score as Record<string, unknown>).overall : undefined
  return typeof overall === 'number' ? overall : null
}
