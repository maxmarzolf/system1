import { FLOW_STAGES, STAGE_MODALITY, MODALITY_STAGE, expandFlow, pickRandomStage, type FlowConfig, type FlowStage, type SubmissionModality } from '@/shared/flow/flowConfig'
export * from '@/shared/flow/flowConfig'
export type FlowAttempt = {
  attemptId?: number | null
  interactionId?: string
  anchorCardId: string
  modality: SubmissionModality
  successful: boolean
  score: number
  elapsedMs: number
  missedLineCount: number
  weaknesses: string[]
  question: string
  createdAt?: string
}
export type FlowPhase = 'establish' | 'remediate' | 'consolidate' | 'challenge' | 'mastered'
export type FlowModalitySummary = { attempts: number; successes: number; latestScore: number; bestScore: number }
export type FlowMasterySummary = {
  phase: FlowPhase
  proficiency: number
  mastered: boolean
  recentAverage: number
  consecutiveSuccesses: number
  successfulModalities: number
  weaknesses: string[]
  modality: Record<SubmissionModality, FlowModalitySummary>
}
export type FlowGenerationContext = {
  phase: FlowPhase
  proficiency: number
  weaknessSummary: string
  recentAttempts: Array<{
    modality: SubmissionModality
    successful: boolean
    score: number
    weakness: string
    question: string
  }>
}

const MODALITIES = Object.values(STAGE_MODALITY) as SubmissionModality[]

const boundedScore = (value: number) => Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0
const emptyModalitySummary = (): Record<SubmissionModality, FlowModalitySummary> => ({
  'total-recall': { attempts: 0, successes: 0, latestScore: 0, bestScore: 0 },
  'ghost-rep': { attempts: 0, successes: 0, latestScore: 0, bestScore: 0 },
  mcq: { attempts: 0, successes: 0, latestScore: 0, bestScore: 0 },
  microdrill: { attempts: 0, successes: 0, latestScore: 0, bestScore: 0 },
})

export function summarizeFlowMastery(history: FlowAttempt[]): FlowMasterySummary {
  const recent = history.slice(-8)
  const modality = emptyModalitySummary()
  recent.forEach((attempt) => {
    const bucket = modality[attempt.modality]
    const score = boundedScore(attempt.score)
    bucket.attempts += 1
    bucket.successes += attempt.successful ? 1 : 0
    bucket.latestScore = score
    bucket.bestScore = Math.max(bucket.bestScore, score)
  })
  const outcomeWindow = recent.slice(-4)
  const recentAverage = outcomeWindow.length
    ? outcomeWindow.reduce((sum, attempt) => sum + boundedScore(attempt.score), 0) / outcomeWindow.length
    : 0
  let consecutiveSuccesses = 0
  for (let index = recent.length - 1; index >= 0 && recent[index].successful; index -= 1) consecutiveSuccesses += 1
  const successfulModalities = MODALITIES.filter((name) => modality[name].successes > 0).length
  const latestRecall = [...recent].reverse().find((attempt) => attempt.modality === 'total-recall')
  const weaknessCounts = new Map<string, number>()
  ;[...recent].reverse().forEach((attempt) => attempt.weaknesses.forEach((weakness) => {
    const normalized = weakness.trim()
    if (normalized) weaknessCounts.set(normalized, (weaknessCounts.get(normalized) ?? 0) + 1)
  }))
  const weaknesses = [...weaknessCounts.entries()]
    .sort((left, right) => right[1] - left[1])
    .slice(0, 4)
    .map(([weakness]) => weakness)

  const coverageScore = successfulModalities / MODALITIES.length
  const streakScore = Math.min(consecutiveSuccesses, 3) / 3
  const proficiency = Math.round(Math.min(100, recentAverage * 0.55 + coverageScore * 25 + streakScore * 20))
  const proficient = recent.length >= 4
    && recentAverage >= 80
    && consecutiveSuccesses >= 2
    && successfulModalities >= 3
    && Boolean(latestRecall?.successful)
  const mastered = recent.length >= 6
    && recentAverage >= 88
    && consecutiveSuccesses >= 3
    && modality['total-recall'].successes > 0
    && modality.mcq.successes > 0
    && modality.microdrill.successes > 0
    && Boolean(latestRecall?.successful && latestRecall.score >= 85)
  const latest = recent[recent.length - 1]
  const phase: FlowPhase = mastered
    ? 'mastered'
    : latest && (!latest.successful || latest.score < 65 || latest.missedLineCount > 0)
      ? 'remediate'
      : proficient
        ? 'challenge'
        : recent.length < 2
          ? 'establish'
          : 'consolidate'

  return {
    phase,
    proficiency,
    mastered,
    recentAverage: Math.round(recentAverage * 10) / 10,
    consecutiveSuccesses,
    successfulModalities,
    weaknesses,
    modality,
  }
}

export function buildFlowGenerationContext(history: FlowAttempt[]): FlowGenerationContext {
  const summary = summarizeFlowMastery(history)
  return {
    phase: summary.phase,
    proficiency: summary.proficiency,
    weaknessSummary: summary.weaknesses.join('; '),
    recentAttempts: history.slice(-6).reverse().map((attempt) => ({
      modality: attempt.modality,
      successful: attempt.successful,
      score: boundedScore(attempt.score),
      weakness: attempt.weaknesses[0] ?? '',
      question: attempt.question.slice(0, 240),
    })),
  }
}

export function mergeFlowAttempts(current: FlowAttempt[], incoming: FlowAttempt[]): FlowAttempt[] {
  const merged = [...current]
  incoming.forEach((attempt) => {
    const key = attempt.attemptId ? `attempt:${attempt.attemptId}` : attempt.interactionId ? `interaction:${attempt.interactionId}` : ''
    const existingIndex = key
      ? merged.findIndex((candidate) => (candidate.attemptId ? `attempt:${candidate.attemptId}` : candidate.interactionId ? `interaction:${candidate.interactionId}` : '') === key)
      : -1
    if (existingIndex >= 0) merged[existingIndex] = attempt
    else merged.push(attempt)
  })
  return merged.slice(-40)
}

export function adaptiveNextFlowStep(history: FlowAttempt[], step: number): { stage: FlowStage; cycle: number } {
  const summary = summarizeFlowMastery(history)
  const cycle = Math.floor(step / FLOW_STAGES.length) + 1
  if (history.length === 0) return { stage: 'recall', cycle }

  const latest = history[history.length - 1]
  if (!latest.successful || latest.score < 65 || latest.missedLineCount > 0) {
    const remediation: Record<SubmissionModality, FlowStage> = {
      'total-recall': 'ghost',
      'ghost-rep': 'microdrill',
      mcq: 'microdrill',
      microdrill: 'recall',
    }
    return { stage: remediation[latest.modality], cycle }
  }

  const unproven = (['mcq', 'microdrill', 'total-recall'] as SubmissionModality[])
    .find((modality) => summary.modality[modality].successes === 0)
  if (unproven) return { stage: MODALITY_STAGE[unproven], cycle }

  const progression: Record<SubmissionModality, FlowStage> = {
    'total-recall': 'multiple-choice',
    'ghost-rep': 'multiple-choice',
    mcq: 'microdrill',
    microdrill: summary.phase === 'challenge' ? 'multiple-choice' : 'recall',
  }
  return { stage: progression[latest.modality], cycle }
}

export function nextFlowStep(config: FlowConfig, step: number, random = Math.random, history: FlowAttempt[] = []) {
  if (config.mode === 'adaptive') return adaptiveNextFlowStep(history, step)
  const sequence = expandFlow(config.blocks)
  return {
    stage: config.mode === 'random' ? pickRandomStage(config.randomStages, random) : sequence[step % sequence.length] ?? 'recall',
    cycle: config.mode === 'random' ? 1 : Math.floor(step / Math.max(sequence.length, 1)) + 1,
  }
}
