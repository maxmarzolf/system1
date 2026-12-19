import type { FlowStage } from '../flow/practiceFlow'
import type { FlowMicroDrillPrimaryActionState, PracticeMode } from './types'

/** What the card's submit key (Mod+Shift+Enter) does; the page maps each kind to its handler. */
export type PrimaryActionKind =
  | 'microdrill-submit'
  | 'mcq-submit'
  | 'recall-start'
  | 'recall-submit'
  | 'ghost-repeat'
  | 'recall-revise'

export type PrimaryAction = { kind: PrimaryActionKind; label: string; disabled: boolean }

export type PrimaryActionState = {
  ladderActive: boolean
  flowStage: FlowStage | null
  /** The microdrill card's own state, already matched to the current rep. */
  microDrill: FlowMicroDrillPrimaryActionState
  hasDeck: boolean
  practiceMode: PracticeMode
  mainPhase: 'preview' | 'typing' | 'submitted'
  /** At least one Recall or Ghost rep has already been submitted on the current Flow stage. */
  stageSubmitted?: boolean
  coachLoading: boolean
  mcqSubmitted: boolean
  mcqSelected: boolean
  mcqGrading: boolean
  hasAnsweredCurrent: boolean
  sessionFinished: boolean
  latestSubmittedWasGhostRep: boolean
  recallEvaluationPending: boolean
  recallInputEmpty: boolean
  mainCloseEnough: boolean
}

/**
 * The submit/repeat/revise action for the current card (Mod+Shift+Enter), or null when there is nothing to submit.
 * Advancing an active Flow is handled separately by ``canContinueFlow`` (Mod+Enter), so submitted Ghost reps can
 * repeat as many times as desired without blocking Flow progression.
 */
export function resolvePrimaryAction(state: PrimaryActionState): PrimaryAction | null {
  if (state.ladderActive) return null
  if (state.flowStage === 'microdrill') {
    const drill = state.microDrill
    if (drill.submitted) return null
    return { kind: 'microdrill-submit', label: 'Submit', disabled: !drill.ready || !drill.complete || drill.saving }
  }
  if (!state.hasDeck) return null
  if (state.practiceMode === 'multiple-choice') {
    if (state.mcqSubmitted) return null
    return {
      kind: 'mcq-submit',
      label: state.mcqGrading ? 'Grading…' : 'Submit',
      disabled: !state.mcqSelected || state.hasAnsweredCurrent || state.sessionFinished || state.mcqGrading,
    }
  }
  if (state.mainPhase === 'preview') {
    return { kind: 'recall-start', label: 'Start', disabled: state.hasAnsweredCurrent || state.sessionFinished }
  }
  if (state.mainPhase === 'typing') {
    return { kind: 'recall-submit', label: 'Submit', disabled: state.recallEvaluationPending || state.recallInputEmpty }
  }
  if (state.latestSubmittedWasGhostRep) return { kind: 'ghost-repeat', label: 'Submit', disabled: state.sessionFinished }
  if (!state.mainCloseEnough) return { kind: 'recall-revise', label: 'Submit', disabled: state.sessionFinished }
  return null
}

/** Whether Mod+Enter (Continue practice) can advance the active Flow to Coach's next recommended stage. */
export function canContinueFlow(state: PrimaryActionState): boolean {
  if (state.ladderActive || state.flowStage === null) return false
  if (state.flowStage === 'microdrill') return state.microDrill.submitted
  if (!state.hasDeck) return false
  if (state.flowStage === 'multiple-choice') return state.mcqSubmitted
  return (state.mainPhase === 'submitted' || Boolean(state.stageSubmitted)) && !state.coachLoading
}
