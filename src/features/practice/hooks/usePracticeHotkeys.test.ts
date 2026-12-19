import { fireEvent, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { usePracticeHotkeys } from './usePracticeHotkeys'

describe('usePracticeHotkeys', () => {
  const setup = (overrides: Partial<Parameters<typeof usePracticeHotkeys>[0]> = {}) => {
    const handlers = { onSubmitKey: vi.fn(), onContinueKey: vi.fn(() => false), onToggleAiCompletion: vi.fn(), onToggleInline: vi.fn(), onRevealMcqFeedback: vi.fn(() => false) }
    renderHook(() => usePracticeHotkeys({ recallActive: true, inlineAvailable: true, ...handlers, ...overrides }))
    return handlers
  }
  const press = (key: string) => fireEvent.keyDown(window, { key, metaKey: true })

  it('advances a completed card through Mod+Enter', () => {
    const onContinueKey = vi.fn(() => true)
    setup({ onContinueKey })
    press('Enter')
    expect(onContinueKey).toHaveBeenCalledTimes(1)
  })

  it('runs the card action on Mod+Shift+Enter', () => {
    const { onSubmitKey } = setup()
    fireEvent.keyDown(window, { key: 'Enter', metaKey: true, shiftKey: true })
    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true, shiftKey: true })
    expect(onSubmitKey).toHaveBeenCalledTimes(2)
    fireEvent.keyDown(window, { key: 'Enter', shiftKey: true })
    fireEvent.keyDown(window, { key: 'Enter', metaKey: true, shiftKey: true, repeat: true })
    expect(onSubmitKey).toHaveBeenCalledTimes(2)
  })

  it('toggles AI completion and inline feedback during recall', () => {
    const recall = setup()
    press('l')
    const formerGhostKey = new KeyboardEvent('keydown', { key: 'g', metaKey: true, cancelable: true })
    window.dispatchEvent(formerGhostKey)
    press('i')
    expect(recall.onToggleAiCompletion).toHaveBeenCalledTimes(1)
    expect(recall.onToggleInline).toHaveBeenCalledTimes(1)
    expect(recall.onContinueKey).not.toHaveBeenCalled()
    expect(formerGhostKey.defaultPrevented).toBe(false)
  })

  it('leaves inline feedback alone when unavailable (such as Ghost), and everything alone outside recall', () => {
    const ghost = setup({ inlineAvailable: false })
    press('i')
    press('l')
    expect(ghost.onToggleInline).not.toHaveBeenCalled()
    expect(ghost.onToggleAiCompletion).toHaveBeenCalledTimes(1)

    const outsideRecall = setup({ recallActive: false, inlineAvailable: false })
    press('l')
    expect(outsideRecall.onToggleAiCompletion).not.toHaveBeenCalled()
  })

  it('uses Mod+I to reveal MCQ feedback outside recall', () => {
    const onRevealMcqFeedback = vi.fn(() => true)
    const mcq = setup({ recallActive: false, onRevealMcqFeedback })
    press('i')
    expect(onRevealMcqFeedback).toHaveBeenCalledTimes(1)
    expect(mcq.onToggleInline).not.toHaveBeenCalled()
  })
})
