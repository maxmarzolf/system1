import { describe, expect, it } from 'vitest'
import { canContinueFlow, resolvePrimaryAction, type PrimaryActionState } from './primaryAction'
import { EMPTY_FLOW_MICRODRILL_ACTION_STATE } from './types'

describe('resolvePrimaryAction and canContinueFlow', () => {
  const base: PrimaryActionState = {
    ladderActive: false,
    flowStage: 'recall',
    microDrill: EMPTY_FLOW_MICRODRILL_ACTION_STATE,
    hasDeck: true,
    practiceMode: 'recall',
    mainPhase: 'preview',
    stageSubmitted: false,
    coachLoading: false,
    mcqSubmitted: false,
    mcqSelected: false,
    mcqGrading: false,
    hasAnsweredCurrent: false,
    sessionFinished: false,
    latestSubmittedWasGhostRep: false,
    recallEvaluationPending: false,
    recallInputEmpty: false,
    mainCloseEnough: false,
  }
  const act = (overrides: Partial<PrimaryActionState>) => resolvePrimaryAction({ ...base, ...overrides })
  const cont = (overrides: Partial<PrimaryActionState>) => canContinueFlow({ ...base, ...overrides })

  it('has nothing to press on the ladder or without a deck', () => {
    expect(act({ ladderActive: true })).toBeNull()
    expect(act({ hasDeck: false })).toBeNull()
    expect(cont({ ladderActive: true, mainPhase: 'submitted' })).toBe(false)
    expect(cont({ hasDeck: false, mainPhase: 'submitted' })).toBe(false)
    expect(cont({ flowStage: null, mainPhase: 'submitted' })).toBe(false)
  })

  it('walks recall and ghost submit/repeat/revise actions even inside an active flow', () => {
    expect(act({})).toMatchObject({ kind: 'recall-start', disabled: false })
    expect(act({ mainPhase: 'typing', recallInputEmpty: true })).toMatchObject({ kind: 'recall-submit', disabled: true })
    expect(act({ mainPhase: 'submitted' })).toMatchObject({ kind: 'recall-revise' })
    expect(act({ mainPhase: 'submitted', mainCloseEnough: true })).toBeNull()
    expect(act({ flowStage: 'ghost', mainPhase: 'submitted', latestSubmittedWasGhostRep: true })).toMatchObject({ kind: 'ghost-repeat' })
  })

  it('submits a multiple-choice answer once one is selected, then leaves submit idle', () => {
    expect(act({ flowStage: 'multiple-choice', practiceMode: 'multiple-choice' })).toMatchObject({ kind: 'mcq-submit', disabled: true })
    expect(act({ flowStage: 'multiple-choice', practiceMode: 'multiple-choice', mcqSelected: true, mcqGrading: true })).toMatchObject({ label: 'Grading…', disabled: true })
    expect(act({ flowStage: 'multiple-choice', practiceMode: 'multiple-choice', mcqSubmitted: true })).toBeNull()
  })

  it('allows continuing the flow after any submitted stage, including during repeated ghost reps', () => {
    expect(cont({ flowStage: 'recall', mainPhase: 'typing' })).toBe(false)
    expect(cont({ flowStage: 'recall', mainPhase: 'submitted', coachLoading: true })).toBe(false)
    expect(cont({ flowStage: 'recall', mainPhase: 'submitted' })).toBe(true)
    expect(cont({ flowStage: 'ghost', mainPhase: 'submitted', latestSubmittedWasGhostRep: true })).toBe(true)
    expect(cont({ flowStage: 'ghost', mainPhase: 'typing', stageSubmitted: true })).toBe(true)
    expect(cont({ flowStage: 'multiple-choice', practiceMode: 'multiple-choice', mcqSubmitted: false })).toBe(false)
    expect(cont({ flowStage: 'multiple-choice', practiceMode: 'multiple-choice', mcqSubmitted: true })).toBe(true)
  })

  it('follows the microdrill card, even without a deck', () => {
    const drill = { ...EMPTY_FLOW_MICRODRILL_ACTION_STATE, ready: true, complete: true }
    expect(act({ flowStage: 'microdrill', hasDeck: false, microDrill: drill })).toMatchObject({ kind: 'microdrill-submit', disabled: false })
    expect(act({ flowStage: 'microdrill', microDrill: { ...drill, saving: true } })?.disabled).toBe(true)
    expect(act({ flowStage: 'microdrill', microDrill: { ...drill, submitted: true } })).toBeNull()
    expect(cont({ flowStage: 'microdrill', hasDeck: false, microDrill: drill })).toBe(false)
    expect(cont({ flowStage: 'microdrill', hasDeck: false, microDrill: { ...drill, submitted: true } })).toBe(true)
  })
})
