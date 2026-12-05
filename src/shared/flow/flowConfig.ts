import { MODALITY_LABELS, type Modality } from '@/shared/modality'

export const FLOW_STAGES = ['recall', 'ghost', 'multiple-choice', 'microdrill'] as const
export type FlowStage = typeof FLOW_STAGES[number]
/** The modalities a flow can run (the ladder runs on its own). */
export type SubmissionModality = Exclude<Modality, 'ladder'>
export const STAGE_MODALITY: Record<FlowStage, SubmissionModality> = {
  recall: 'total-recall', ghost: 'ghost-rep', 'multiple-choice': 'mcq', microdrill: 'microdrill',
}
export const FLOW_LABELS = Object.fromEntries(
  FLOW_STAGES.map((stage) => [stage, MODALITY_LABELS[STAGE_MODALITY[stage]]]),
) as Record<FlowStage, string>
export const MODALITY_STAGE: Record<SubmissionModality, FlowStage> = {
  'total-recall': 'recall', 'ghost-rep': 'ghost', mcq: 'multiple-choice', microdrill: 'microdrill',
}

export type FlowBlock = { stage: FlowStage; count: number }
export type FlowConfig = { mode: 'adaptive' | 'custom' | 'random'; blocks: FlowBlock[]; randomStages: FlowStage[] }
export const DEFAULT_FLOW: FlowConfig = {
  mode: 'adaptive',
  blocks: [{ stage: 'recall', count: 1 }, { stage: 'ghost', count: 2 }, { stage: 'multiple-choice', count: 1 }, { stage: 'microdrill', count: 1 }],
  randomStages: [...FLOW_STAGES],
}

const STORAGE_KEY = 'practice-flow-v1'

export const expandFlow = (blocks: FlowBlock[]): FlowStage[] => blocks.flatMap(({ stage, count }) => Array.from({ length: count }, () => stage))
export const pickRandomStage = (stages: FlowStage[], random = Math.random): FlowStage => stages[Math.min(stages.length - 1, Math.floor(random() * stages.length))] ?? 'recall'

/** The stages whose modality is switched off on /admin. */
export const disabledStages = (disabledModalities: readonly string[]): FlowStage[] =>
  FLOW_STAGES.filter((stage) => disabledModalities.includes(STAGE_MODALITY[stage]))

/**
 * The flow without switched-off stages: custom blocks and random stages drop them. When nothing
 * would be left, every enabled stage is used instead (and the flow cannot run if none is).
 */
export function applyAvailability(config: FlowConfig, disabled: readonly FlowStage[]): FlowConfig {
  if (disabled.length === 0) return config
  const enabled = FLOW_STAGES.filter((stage) => !disabled.includes(stage))
  const blocks = config.blocks.filter((block) => !disabled.includes(block.stage))
  const randomStages = config.randomStages.filter((stage) => !disabled.includes(stage))
  return {
    ...config,
    blocks: blocks.length ? blocks : enabled.map((stage) => ({ stage, count: 1 })),
    randomStages: randomStages.length ? randomStages : enabled,
  }
}

export function loadFlowConfig(): FlowConfig {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null')
    if (!value || !['adaptive', 'custom', 'random'].includes(value.mode)) return DEFAULT_FLOW
    const blocks = Array.isArray(value.blocks) ? value.blocks.filter((b: FlowBlock) => b && FLOW_STAGES.includes(b.stage) && Number.isInteger(b.count) && b.count >= 1 && b.count <= 20).slice(0, 20) : []
    const randomStages = FLOW_STAGES.filter(stage => value.randomStages?.includes(stage))
    if ((value.mode === 'custom' && blocks.length === 0) || (value.mode === 'random' && randomStages.length === 0)) return DEFAULT_FLOW
    return { mode: value.mode, blocks: blocks.length ? blocks : DEFAULT_FLOW.blocks, randomStages: randomStages.length ? randomStages : [...FLOW_STAGES] }
  } catch { return DEFAULT_FLOW }
}
export function saveFlowConfig(config: FlowConfig) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(config)) } catch { /* Flow remains usable without storage. */ }
}
