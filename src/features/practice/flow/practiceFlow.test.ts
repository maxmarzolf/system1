import { describe, expect, it } from 'vitest'
import { DEFAULT_FLOW, expandFlow, loadFlowConfig, nextFlowStep, pickRandomStage, saveFlowConfig } from './practiceFlow'

describe('local flow sequencing', () => {
  it('expands blocks and picks random stages within bounds', () => {
    expect(expandFlow([{ stage: 'recall', count: 2 }, { stage: 'ghost', count: 1 }])).toEqual(['recall', 'recall', 'ghost'])
    expect(pickRandomStage(['recall', 'ghost'], () => 0.99)).toBe('ghost')
    expect(pickRandomStage(['recall', 'ghost'], () => 1)).toBe('ghost')
    expect(pickRandomStage([], () => 0)).toBe('recall')
  })

  it('walks custom sequences in cycles', () => {
    const config = { mode: 'custom' as const, blocks: [
      { stage: 'ghost' as const, count: 2 }, { stage: 'multiple-choice' as const, count: 1 },
      { stage: 'microdrill' as const, count: 3 }, { stage: 'recall' as const, count: 2 },
    ], randomStages: [] }
    expect(Array.from({ length: 9 }, (_, index) => nextFlowStep(config, index).stage)).toEqual([
      'ghost', 'ghost', 'multiple-choice', 'microdrill', 'microdrill', 'microdrill', 'recall', 'recall', 'ghost',
    ])
    expect(nextFlowStep(config, 8).cycle).toBe(2)
  })

  it('draws random stages independently', () => {
    const config = { ...DEFAULT_FLOW, mode: 'random' as const, randomStages: ['ghost' as const, 'microdrill' as const] }
    const values = [0, 0.2, 0.9, 0.7, 0.8]
    let draws = 0
    const results = values.map((_, index) => nextFlowStep(config, index, () => values[draws++]).stage)
    expect(results).toEqual(['ghost', 'ghost', 'microdrill', 'microdrill', 'microdrill'])
    expect(draws).toBe(5)
  })

  it('requires backend flow_control for adaptive steps', () => {
    expect(() => nextFlowStep(DEFAULT_FLOW, 0)).toThrow(/flow_control/)
  })
})

describe('stored flow config', () => {
  it('round-trips a valid config', () => {
    const config = { mode: 'custom' as const, blocks: [{ stage: 'mcq' as never, count: 1 }, { stage: 'ghost' as const, count: 3 }], randomStages: [] }
    saveFlowConfig(config)
    expect(loadFlowConfig()).toEqual({ mode: 'custom', blocks: [{ stage: 'ghost', count: 3 }], randomStages: expect.any(Array) })
  })

  it.each([
    ['nothing stored', null], ['bad json', '{'], ['unknown mode', JSON.stringify({ mode: 'chaos' })],
    ['custom with no blocks', JSON.stringify({ mode: 'custom', blocks: [] })],
    ['random with no stages', JSON.stringify({ mode: 'random', randomStages: ['nope'] })],
  ])('falls back to the default for %s', (_name, raw) => {
    if (raw !== null) localStorage.setItem('practice-flow-v1', raw)
    expect(loadFlowConfig()).toBe(DEFAULT_FLOW)
  })

  it('fills in defaults for a random config without blocks', () => {
    localStorage.setItem('practice-flow-v1', JSON.stringify({ mode: 'random', randomStages: ['ghost'] }))
    expect(loadFlowConfig()).toEqual({ mode: 'random', blocks: DEFAULT_FLOW.blocks, randomStages: ['ghost'] })
  })

  it('ignores invalid saved blocks', () => {
    localStorage.setItem('practice-flow-v1', JSON.stringify({ mode: 'custom', blocks: [{ stage: 'unknown', count: 3 }, { stage: 'ghost', count: -1 }] }))
    expect(loadFlowConfig()).toBe(DEFAULT_FLOW)
  })
})
