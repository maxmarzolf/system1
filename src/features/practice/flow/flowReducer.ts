/** Browser state for displaying and navigating a flow; adaptive policy comes from the backend. */
import {
  FLOW_LABELS,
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
  | { type: 'focusChanged'; focus: MultipleChoiceSpecimenFocus; adaptedTarget?: string | null }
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
      return state.flow
        ? {
            ...state,
            flow: {
              ...state.flow,
              focus: action.focus,
              ...(action.adaptedTarget !== undefined ? { adaptedTarget: action.adaptedTarget } : {}),
            },
          }
        : state
    case 'stopped':
      return { ...state, flow: null, recommendation: null, recommendationLoading: false,
        recommendationError: '', microDrillAction: EMPTY_FLOW_MICRODRILL_ACTION_STATE }
    case 'microDrillActionChanged':
      return { ...state, microDrillAction: action.state }
  }
}

export type FlowMove = { flow: PracticeFlowState }

/** A new flow run's id (saved with each answer in the flow context). */
export const createRunId = () =>
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `run-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`

export function planFlowStart(card: Flashcard, recommendation: FlowRecommendation, runId: string): FlowMove {
  return {
    flow: {
      anchorCardId: card.id,
      anchorTitle: card.title,
      stage: recommendation.stage,
      cycle: recommendation.cycle,
      step: 0,
      runId,
      focus: initialFlowFocus(card),
      completedAnchorIds: [],
    },
  }
}

/** Advance using the backend's recommendation. */
export function planFlowAdvance(
  flow: PracticeFlowState,
  deck: Flashcard[],
  recommendation: FlowRecommendation,
): FlowMove & { newAnchor: Flashcard | null } {
  const step = flow.step + 1
  const anchor = recommendation.nextCardId ? deck.find((card) => card.id === recommendation.nextCardId) ?? null : null
  if (anchor) {
    return {
      newAnchor: anchor,
      flow: {
        ...flow,
        anchorCardId: anchor.id,
        anchorTitle: anchor.title,
        stage: recommendation.stage,
        cycle: recommendation.cycle,
        step,
        focus: initialFlowFocus(anchor),
        adaptedTarget: null,
        completedAnchorIds: [...flow.completedAnchorIds, flow.anchorCardId],
      },
    }
  }
  return { newAnchor: null, flow: { ...flow, stage: recommendation.stage, cycle: recommendation.cycle, step } }
}

/** Jump the running flow directly to a modality. */
export function planStageJump(
  flow: PracticeFlowState,
  stage: FlowStage,
  focus?: MultipleChoiceSpecimenFocus,
  adaptedTarget?: string | null,
): FlowMove {
  return {
    flow: {
      ...flow,
      stage,
      step: flow.step + 1,
      ...(focus ? { focus } : {}),
      ...(adaptedTarget !== undefined ? { adaptedTarget } : {}),
    },
  }
}

/** Start an adaptive flow on a card directly at a chosen modality. */
export function planFlowAtStage(
  card: Flashcard,
  stage: FlowStage,
  runId: string,
  focus?: MultipleChoiceSpecimenFocus,
  adaptedTarget?: string | null,
): FlowMove {
  return {
    flow: {
      anchorCardId: card.id,
      anchorTitle: card.title,
      stage,
      cycle: 1,
      step: 0,
      runId,
      focus: focus ?? initialFlowFocus(card),
      ...(adaptedTarget !== undefined ? { adaptedTarget } : {}),
      completedAnchorIds: [],
    },
  }
}

/** The Flow panel's one-line status. */
export function flowStatusText(flow: PracticeFlowState | null, mastery: FlowMasterySummary | null, loading: boolean, error = ''): string {
  if (!flow) return loading ? 'Loading prior attempts…' : error || 'Adaptive Flow uses prior results to choose the next modality.'
  const stage = FLOW_LABELS[flow.stage]
  if (!mastery) return `Loading recommendation · ${stage}`
  const phase = mastery.phase === 'mastered' ? 'Mastered' : mastery.phase[0].toUpperCase() + mastery.phase.slice(1)
  return `${phase} · ${mastery.proficiency}% proficiency · evidence across ${mastery.successfulModalities} modalities · ${stage}`
}
