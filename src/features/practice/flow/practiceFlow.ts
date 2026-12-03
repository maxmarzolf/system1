import type { components } from '@/api/schema'
import { expandFlow, pickRandomStage, type FlowConfig } from '@/shared/flow/flowConfig'
export * from '@/shared/flow/flowConfig'

/** Adaptive inference is owned by backend/app/services/flow_control.py. */
export type FlowMasterySummary = components['schemas']['FlowMasterySummary']
export type FlowGenerationContext = components['schemas']['FlowGenerationContext']
export type FlowRecommendation = components['schemas']['FlowControlResponse']

/** Custom and random modes are local sequences; adaptive mode asks flow_control. */
export function nextFlowStep(config: FlowConfig, step: number, random = Math.random) {
  if (config.mode === 'adaptive') throw new Error('Adaptive steps must come from flow_control')
  const sequence = expandFlow(config.blocks)
  return {
    stage: config.mode === 'random' ? pickRandomStage(config.randomStages, random) : sequence[step % sequence.length] ?? 'recall',
    cycle: config.mode === 'random' ? 1 : Math.floor(step / Math.max(sequence.length, 1)) + 1,
  }
}
