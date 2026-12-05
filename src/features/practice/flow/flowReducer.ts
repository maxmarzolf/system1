/** Browser state for displaying and navigating a flow; adaptive policy comes from the backend. */
import {
  FLOW_LABELS,
  expandFlow,
  nextFlowStep,
  type FlowConfig,
  type FlowMasterySummary,
  type FlowRecommendation,
  type FlowStage,
} from './practiceFlow'
import { initialFlowFocus } from '../lib/lineReview'
import {
  EMPTY_FLOW_MICRODRILL_ACTION_STATE,
  type Flashcard,
  type FlowMicroDrillPrimaryActionState,
  type MultipleChoiceSpecimenFocus,
  type PracticeFlowState,
} from '../lib/types'

export type FlowState = {
  flow: PracticeFlowState | null
  recommendation: FlowRecommendation | null
  recommendationLoading: boolean
  recommendationError: string
  microDrillAction: FlowMicroDrillPrimaryActionState
}

export const initialFlowState: FlowState = {
  flow: null,
  recommendation: null,
  recommendationLoading: false,
  recommendationError: '',
  microDrillAction: EMPTY_FLOW_MICRODRILL_ACTION_STATE,
}

export const FLOW_RECOMMENDATION_UNAVAILABLE = 'Flow recommendation unavailable; try again.'

export type FlowAction =
  | { type: 'recommendationRequested' }
  | { type: 'recommendationLoaded'; recommendation: FlowRecommendation }
  | { type: 'recommendationFailed' }
  | { type: 'flowChanged'; flow: PracticeFlowState }
  | { type: 'focusChanged'; focus: MultipleChoiceSpecimenFocus }
  | { type: 'stopped' }
  | { type: 'microDrillActionChanged'; state: FlowMicroDrillPrimaryActionState }

export function flowReducer(state: FlowState, action: FlowAction): FlowState {
  switch (action.type) {
    case 'recommendationRequested':
      return { ...state, recommendationLoading: true, recommendationError: '' }
    case 'recommendationLoaded':
      return { ...state, recommendationLoading: false, recommendation: action.recommendation }
    case 'recommendationFailed':
      return { ...state, recommendationLoading: false, recommendationError: FLOW_RECOMMENDATION_UNAVAILABLE }
    case 'flowChanged':
      return { ...state, flow: action.flow, microDrillAction: EMPTY_FLOW_MICRODRILL_ACTION_STATE }
    case 'focusChanged':
      return state.flow ? { ...state, flow: { ...state.flow, focus: action.focus } } : state
    case 'stopped':
      return { ...state, flow: null, recommendation: null, recommendationLoading: false,
        recommendationError: '', microDrillAction: EMPTY_FLOW_MICRODRILL_ACTION_STATE }
    case 'microDrillActionChanged':
      return { ...state, microDrillAction: action.state }
  }
}

export type FlowMove = { flow: PracticeFlowState }

/** Begin a flow with its first local step or the backend's adaptive recommendation. */
/** A new flow run's id (saved with each answer in the flow context). */
export const createRunId = () =>
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `run-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`

export function planFlowStart(config: FlowConfig, card: Flashcard, recommendation: FlowRecommendation | null, runId: string, random = Math.random): FlowMove {
  if (config.mode === 'adaptive' && !recommendation) throw new Error('Adaptive recommendation is required')
  const first = config.mode === 'adaptive' ? recommendation! : nextFlowStep(config, 0, random)
  return {
    flow: {
      anchorCardId: card.id,
      anchorTitle: card.title,
      stage: first.stage,
      cycle: first.cycle,
      config: structuredClone(config),
      step: 0,
      runId,
      focus: initialFlowFocus(card),
      completedAnchorIds: [],
    },
  }
}

/** Advance using backend adaptive inference, or the local custom/random sequence. */
export function planFlowAdvance(
  flow: PracticeFlowState,
  deck: Flashcard[],
  recommendation: FlowRecommendation | null,
  random = Math.random,
): FlowMove & { newAnchor: Flashcard | null } {
  const step = flow.step + 1
  if (flow.config.mode === 'adaptive' && !recommendation) throw new Error('Adaptive recommendation is required')
  const anchor = recommendation?.nextCardId ? deck.find((card) => card.id === recommendation.nextCardId) ?? null : null
  if (anchor) {
    return {
      newAnchor: anchor,
      flow: {
        ...flow,
        anchorCardId: anchor.id,
        anchorTitle: anchor.title,
        stage: recommendation!.stage,
        cycle: recommendation!.cycle,
        step,
        focus: initialFlowFocus(anchor),
        completedAnchorIds: [...flow.completedAnchorIds, flow.anchorCardId],
      },
    }
  }
  const next = flow.config.mode === 'adaptive' ? recommendation! : nextFlowStep(flow.config, step, random)
  return { newAnchor: null, flow: { ...flow, stage: next.stage, cycle: next.cycle, step } }
}

/** Jump the running flow directly to a modality. */
export function planStageJump(flow: PracticeFlowState, stage: FlowStage): FlowMove {
  return { flow: { ...flow, stage, step: flow.step + 1 } }
}

/** Start an adaptive flow on a card directly at a chosen modality. */
export function planFlowAtStage(config: FlowConfig, card: Flashcard, stage: FlowStage, runId: string): FlowMove {
  const adaptive: FlowConfig = { ...structuredClone(config), mode: 'adaptive' }
  return {
    flow: {
      anchorCardId: card.id,
      anchorTitle: card.title,
      stage,
      cycle: 1,
      config: adaptive,
      step: 0,
      runId,
      focus: initialFlowFocus(card),
      completedAnchorIds: [],
    },
  }
}

/** The Flow panel's one-line status. */
export function flowStatusText(flow: PracticeFlowState | null, mastery: FlowMasterySummary | null, loading: boolean, error = ''): string {
  if (!flow) return loading ? 'Loading prior attempts…' : error || 'Choose Adaptive to sequence from prior results and cross-modality weaknesses.'
  const stage = FLOW_LABELS[flow.stage]
  if (flow.config.mode === 'adaptive') {
    if (!mastery) return `Loading recommendation · ${stage}`
    const phase = mastery.phase === 'mastered' ? 'Mastered' : mastery.phase[0].toUpperCase() + mastery.phase.slice(1)
    return `${phase} · ${mastery.proficiency}% proficiency · evidence across ${mastery.successfulModalities} modalities · ${stage}`
  }
  if (flow.config.mode === 'random') return `Rep ${flow.step + 1} · ${stage}. The next modality is chosen when you continue.`
  const length = expandFlow(flow.config.blocks).length
  return `Cycle ${flow.cycle} · Rep ${flow.step % length + 1} of ${length} · ${stage}`
}
