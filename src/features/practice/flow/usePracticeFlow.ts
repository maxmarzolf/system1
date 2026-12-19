import { useCallback, useReducer, useRef } from 'react'
import { api, unwrap } from '@/api/client'
import { type FlowGenerationContext, type FlowRecommendation, type FlowStage } from './practiceFlow'
import {
  createRunId,
  flowReducer,
  flowStatusText,
  initialFlowState,
  planFlowAdvance,
  planFlowAtStage,
  planFlowStart,
  planStageJump,
  type FlowMove,
} from './flowReducer'
import { type Flashcard, type FlowMicroDrillPrimaryActionState, type MultipleChoiceSpecimenFocus } from '../lib/types'

const EMPTY_GENERATION_CONTEXT: FlowGenerationContext = {
  phase: 'establish', proficiency: 0, weaknessSummary: '', recentAttempts: [],
}

/** The browser stores the current flow; backend flow_control owns its inference. */
export function usePracticeFlowState() {
  const [state, dispatch] = useReducer(flowReducer, initialFlowState)
  const versionRef = useRef(0)

  const { flow, recommendation } = state
  const mastery = recommendation?.mastery ?? null
  const generationContext = recommendation?.generationContext ?? EMPTY_GENERATION_CONTEXT

  const loadRecommendation = async (anchorCardId: string, step: number, cycle: number, deck: Flashcard[], completedAnchorIds: string[]) => {
    dispatch({ type: 'recommendationRequested' })
    try {
      const result = await api.POST('/api/coach/flow-control', {
        body: { anchorCardId, step, cycle, deckCardIds: deck.map((card) => card.id), completedAnchorIds },
      })
      return unwrap(result, 'Unable to load flow recommendation') as FlowRecommendation
    } catch {
      return null
    }
  }

  /** The flow context saved with each submission. */
  const signals = (): Record<string, unknown> | undefined => flow
    ? {
        runId: flow.runId,
        anchorCardId: flow.anchorCardId,
        anchorTitle: flow.anchorTitle,
        stage: flow.stage,
        step: flow.step,
        cycle: flow.cycle,
        phase: mastery?.phase ?? 'establish',
        proficiency: mastery?.proficiency ?? 0,
        successfulModalities: mastery?.successfulModalities ?? 0,
        weaknessSummary: mastery?.weaknesses.join('; ') ?? '',
        completedAnchorCount: flow.completedAnchorIds.length,
      }
    : undefined

  const setMicroDrillAction = useCallback(
    (microDrill: FlowMicroDrillPrimaryActionState) => dispatch({ type: 'microDrillActionChanged', state: microDrill }),
    [],
  )
  const setFocus = (focus: MultipleChoiceSpecimenFocus, adaptedTarget?: string | null) =>
    dispatch({ type: 'focusChanged', focus, ...(adaptedTarget !== undefined ? { adaptedTarget } : {}) })

  return { ...state, state, dispatch, versionRef, mastery, generationContext, loadRecommendation, signals, setMicroDrillAction, setFocus }
}

export type PracticeFlowStateApi = ReturnType<typeof usePracticeFlowState>
export type FlowChange = 'start' | 'move' | 'stop'

/** Starting, advancing, switching and stopping a flow without an intermediate card. */
export function usePracticeFlowControls(
  flowState: PracticeFlowStateApi,
  options: {
    card: Flashcard
    deck: Flashcard[]
    canStart: boolean
    onChange: (change: FlowChange) => void
  },
) {
  const { flow, dispatch, versionRef, loadRecommendation } = flowState
  const { card, deck, canStart, onChange } = options

  const apply = (move: FlowMove, change: FlowChange) => {
    dispatch({ type: 'flowChanged', flow: move.flow })
    onChange(change)
  }
  const loaded = (recommendation: FlowRecommendation | null) => dispatch(recommendation
    ? { type: 'recommendationLoaded', recommendation }
    : { type: 'recommendationFailed' })

  const start = async () => {
    const started = ++versionRef.current
    if (!canStart) return
    const recommendation = await loadRecommendation(card.id, 0, 0, deck, [])
    if (versionRef.current !== started) return
    loaded(recommendation)
    if (!recommendation) return
    apply(planFlowStart(card, recommendation, createRunId()), 'start')
  }

  const stop = () => {
    versionRef.current += 1
    dispatch({ type: 'stopped' })
    onChange('stop')
  }

  const advance = async () => {
    if (!flow) return
    const advanced = ++versionRef.current
    const recommendation = await loadRecommendation(flow.anchorCardId, flow.step + 1, flow.cycle, deck, flow.completedAnchorIds)
    if (versionRef.current !== advanced) return
    loaded(recommendation)
    if (!recommendation) return
    apply(planFlowAdvance(flow, deck, recommendation), 'move')
  }

  const activateStage = async (stage: FlowStage, focus?: MultipleChoiceSpecimenFocus, adaptedTarget?: string | null) => {
    if (!canStart || flow?.stage === stage) return
    const activated = ++versionRef.current
    if (flow) {
      apply(planStageJump(flow, stage, focus, adaptedTarget), 'move')
      // A direct jump keeps the selected card and stage, but refreshes its evidence.
      const recommendation = await loadRecommendation(flow.anchorCardId, 0, flow.cycle, deck, flow.completedAnchorIds)
      if (versionRef.current === activated) loaded(recommendation)
      return
    }
    const recommendation = await loadRecommendation(card.id, 0, 0, deck, [])
    if (versionRef.current !== activated) return
    loaded(recommendation)
    if (!recommendation) return
    apply(planFlowAtStage(card, stage, createRunId(), focus, adaptedTarget), 'start')
  }

  return { start, stop, advance, activateStage, statusText: flowStatusText(flow, flowState.mastery, flowState.recommendationLoading, flowState.recommendationError) }
}
