import { describe, expect, it } from 'vitest'
import {
  ALL_CORE_FAMILY_SLUGS,
  CORE_ALGORITHM_FAMILIES,
  loadStoredPracticeDeckTuning,
  PRACTICE_DECK_TUNING_STORAGE_KEY,
} from './practiceDeckTuning'

describe('practice deck tuning', () => {
  it('keeps all families selected for settings saved before the picker existed', () => {
    localStorage.setItem(PRACTICE_DECK_TUNING_STORAGE_KEY, JSON.stringify({ coreFamiliesOnly: true }))
    expect(loadStoredPracticeDeckTuning()).toEqual({ coreFamiliesOnly: true, selectedCoreFamilies: ALL_CORE_FAMILY_SLUGS })
  })

  it('accepts only known families in catalog order', () => {
    localStorage.setItem(PRACTICE_DECK_TUNING_STORAGE_KEY, JSON.stringify({
      coreFamiliesOnly: true,
      selectedCoreFamilies: ['meta', 'graphs', 'graphs', 'two-pointers', 'google'],
    }))
    expect(loadStoredPracticeDeckTuning().selectedCoreFamilies).toEqual(['two-pointers', 'graphs'])
    expect(CORE_ALGORITHM_FAMILIES).toHaveLength(17)
  })
})
