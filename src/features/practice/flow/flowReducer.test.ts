import { describe, expect, it } from 'vitest'
import type { FlowConfig, FlowRecommendation } from './practiceFlow'
import {
  FLOW_RECOMMENDATION_UNAVAILABLE, flowReducer, flowStatusText, initialFlowState,
  planFlowAdvance, planFlowAtStage, planFlowStart, planStageJump,
} from './flowReducer'
import { EMPTY_FLOW_MICRODRILL_ACTION_STATE, emptySkillMapCard, type Flashcard } from '../lib/types'

const card = (id: string): Flashcard => ({ ...emptySkillMapCard, id, title: `Card ${id}`, solution: 'a = 1\nb = 2' })
const custom: FlowConfig = { mode: 'custom', blocks: [{ stage: 'recall', count: 1 }, { stage: 'multiple-choice', count: 1 }], randomStages: ['recall'] }
const adaptive: FlowConfig = { ...custom, mode: 'adaptive' }
const recommendation: FlowRecommendation = {
  stage: 'ghost', cycle: 1, nextCardId: null, reason: 'Repair the latest weak attempt.', focusSignal: 'Decision order', evidenceCount: 1,
  mastery: { phase: 'remediate', proficiency: 25, mastered: false, recentAverage: 40, consecutiveSuccesses: 0,
    successfulModalities: 0, weaknesses: ['Decision order'], modality: {} },
  generationContext: { phase: 'remediate', proficiency: 25, weaknessSummary: 'Decision order', recentAttempts: [] },
}

describe('flowReducer', () => {
  const started = flowReducer(initialFlowState, { type: 'flowChanged', flow: planFlowStart(custom, card('a'), null, 'run-1').flow })

  it('holds a backend recommendation or reports it unavailable', () => {
    let state = flowReducer(initialFlowState, { type: 'recommendationRequested' })
    expect(state).toMatchObject({ recommendationLoading: true, recommendationError: '' })
    state = flowReducer(state, { type: 'recommendationLoaded', recommendation })
    expect(state.recommendation).toBe(recommendation)
    expect(flowReducer(state, { type: 'recommendationFailed' })).toMatchObject({ recommendationLoading: false, recommendationError: FLOW_RECOMMENDATION_UNAVAILABLE })
  })

  it('changes stage directly and clears the previous microdrill action', () => {
    const withDrill = flowReducer(started, { type: 'microDrillActionChanged', state: { ...EMPTY_FLOW_MICRODRILL_ACTION_STATE, ready: true } })
    const next = flowReducer(withDrill, { type: 'flowChanged', flow: planStageJump(started.flow!, 'ghost').flow })
    expect(next).toMatchObject({ flow: { stage: 'ghost', step: 1 }, microDrillAction: EMPTY_FLOW_MICRODRILL_ACTION_STATE })
  })

  it('updates the targeted lines only inside a flow, and stops cleanly', () => {
    const focus = { sequenceStage: 'recall' as const, focusSummary: 'Missed b', missedLines: [] }
    expect(flowReducer(started, { type: 'focusChanged', focus }).flow?.focus).toBe(focus)
    expect(flowReducer(initialFlowState, { type: 'focusChanged', focus })).toBe(initialFlowState)
    expect(flowReducer(started, { type: 'stopped' })).toMatchObject({ flow: null, microDrillAction: EMPTY_FLOW_MICRODRILL_ACTION_STATE })
  })
})

describe('flow planning', () => {
  it('starts a custom flow at its first block', () => {
    const { flow } = planFlowStart(custom, card('a'), null, 'run')
    expect(flow).toMatchObject({ stage: 'recall', cycle: 1, completedAnchorIds: [] })
    expect(flow.focus.missedLines.map((line) => line.lineNumber)).toEqual([1, 2])
  })

  it('uses the backend recommendation for adaptive stages and the next card', () => {
    const { flow } = planFlowStart(adaptive, card('a'), recommendation, 'run')
    expect(flow.stage).toBe('ghost')
    const move = planFlowAdvance(flow, [card('a'), card('b')], { ...recommendation, stage: 'recall', cycle: 2, nextCardId: 'b' })
    expect(move.newAnchor?.id).toBe('b')
    expect(move.flow).toMatchObject({ anchorCardId: 'b', stage: 'recall', cycle: 2, step: 1, completedAnchorIds: ['a'] })
  })

  it('advances custom flows locally and supports direct jumps', () => {
    const { flow } = planFlowStart(custom, card('a'), null, 'run')
    expect(planFlowAdvance(flow, [card('a'), card('b')], null).flow.stage).toBe('multiple-choice')
    expect(planStageJump(flow, 'microdrill').flow).toMatchObject({ stage: 'microdrill', step: 1 })
    expect(planFlowAtStage(custom, card('a'), 'multiple-choice', 'run').flow.config.mode).toBe('adaptive')
  })
})

describe('flowStatusText', () => {
  it('describes each mode and exposes a recommendation error', () => {
    expect(flowStatusText(null, null, true)).toBe('Loading prior attempts…')
    expect(flowStatusText(null, null, false, FLOW_RECOMMENDATION_UNAVAILABLE)).toBe(FLOW_RECOMMENDATION_UNAVAILABLE)
    const { flow } = planFlowStart(custom, card('a'), null, 'run')
    expect(flowStatusText(flow, null, false)).toBe('Cycle 1 · Rep 1 of 2 · Total Recall')
    expect(flowStatusText({ ...flow, config: { ...custom, mode: 'random' } }, null, false)).toMatch(/^Rep 1 · /)
    expect(flowStatusText({ ...flow, config: adaptive }, recommendation.mastery, false)).toMatch(/25% proficiency · evidence across 0 modalities/)
  })
})
