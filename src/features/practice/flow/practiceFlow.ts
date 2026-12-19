import type { components } from '@/api/schema'
import { MODALITY_LABELS, type Modality } from '@/shared/modality'

export const FLOW_STAGES = ['recall', 'ghost', 'multiple-choice', 'microdrill'] as const
export type FlowStage = typeof FLOW_STAGES[number]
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
export const disabledStages = (disabledModalities: readonly string[]): FlowStage[] =>
  FLOW_STAGES.filter((stage) => disabledModalities.includes(STAGE_MODALITY[stage]))

/** Adaptive inference is owned by backend/app/services/flow_control.py. */
export type FlowMasterySummary = components['schemas']['FlowMasterySummary']
export type FlowGenerationContext = components['schemas']['FlowGenerationContext']
export type FlowRecommendation = components['schemas']['FlowControlResponse']
