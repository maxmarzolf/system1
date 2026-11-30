import { act, fireEvent, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { usePracticePanels } from './usePracticePanels'

describe('usePracticePanels', () => {
  it('keeps the related drawer and Ladder separate, and leaves Zen on Escape', () => {
    const { result } = renderHook(() => usePracticePanels({ relatedKey: 'a' }))
    act(() => result.current.toggleRelated())
    expect(result.current.relatedOpen).toBe(true)
    act(() => result.current.toggleLadder('card'))
    expect(result.current).toMatchObject({ relatedOpen: false, ladderCardId: 'card' })
    act(() => result.current.toggleZen())
    expect(result.current.zen).toBe(true)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(result.current.zen).toBe(false)
  })

  it('closes the related drawer when the card changes', () => {
    const { result, rerender } = renderHook(({ relatedKey }) => usePracticePanels({ relatedKey }), {
      initialProps: { relatedKey: 'a' },
    })
    act(() => result.current.toggleRelated())
    expect(result.current.relatedOpen).toBe(true)
    rerender({ relatedKey: 'b' })
    expect(result.current.relatedOpen).toBe(false)
  })
})
