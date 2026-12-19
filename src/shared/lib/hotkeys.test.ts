import { describe, expect, it } from 'vitest'
import { getEditorHotkeyKey, getHotkeyDisplayKeys, getHotkeyModifierLabel, getHotkeyReferenceGroups, matchesHotkey } from './hotkeys'

describe('hotkeys', () => {
  const key = (init: KeyboardEventInit) => new KeyboardEvent('keydown', init)

  it('labels the modifier per platform', () => {
    expect(getHotkeyModifierLabel(true)).toBe('⌘')
    expect(getHotkeyDisplayKeys('flow-full-recall', false)).toEqual(['Ctrl + ↑ ↑'])
    expect(getEditorHotkeyKey('indent-outdent')).toBe('Tab')
    expect(() => getEditorHotkeyKey('flow-targeted-ghost' as never)).toThrow('does not define an editor key')
    expect(() => getHotkeyDisplayKeys('nope' as never, true)).toThrow('Unknown hotkey')
  })

  it('matches key, modifier and shift bindings', () => {
    expect(matchesHotkey(key({ key: 'Enter', metaKey: true }), 'start-adaptive-flow')).toBe(true)
    expect(matchesHotkey(key({ key: 'D', metaKey: true }), 'move-pages')).toBe(true)
    expect(matchesHotkey(key({ key: 'a', ctrlKey: true }), 'move-pages')).toBe(true)
    expect(matchesHotkey(key({ key: 'd' }), 'move-pages')).toBe(false)
    expect(matchesHotkey(key({ key: 'w', metaKey: true }), 'flow-targeted-ghost')).toBe(false)
    expect(matchesHotkey(key({ key: 'Enter' }), 'next-targeted-line')).toBe(true)
    expect(matchesHotkey(key({ key: 'Tab', shiftKey: true }), 'indent-outdent')).toBe(true)
    expect(matchesHotkey(key({ key: 'Enter', metaKey: true, shiftKey: true }), 'submit-card')).toBe(true)
    expect(matchesHotkey(key({ key: 'Enter', metaKey: true }), 'submit-card')).toBe(false)
    expect(matchesHotkey(key({ key: 'ArrowLeft', metaKey: true }), 'move-pages')).toBe(false)
    expect(matchesHotkey(key({ key: 'i', metaKey: true }), 'reveal-mcq-feedback')).toBe(true)
    expect(matchesHotkey(key({ key: 'i', ctrlKey: true }), 'reveal-mcq-feedback')).toBe(true)
  })

  it('groups the reference sheet', () => {
    const groups = getHotkeyReferenceGroups(true)
    expect(groups.map((group) => group.title)).toEqual(['Navigation', 'Card modalities', 'Recall and Ghost Reps', 'Editor and coaching'])
    expect(groups[0].hotkeys[0]).toMatchObject({ id: 'move-pages', keys: ['⌘ + A / ⌘ + D'] })
    expect(groups[0].hotkeys.map((hotkey) => hotkey.id)).toEqual(['move-pages', 'start-adaptive-flow'])
    expect(groups.flatMap((group) => group.hotkeys.map((hotkey) => hotkey.id))).not.toContain('toggle-ghost-reps')
    expect(groups[1].hotkeys.slice(0, 4)).toMatchObject([
      { id: 'submit-card', keys: ['⌘', 'Shift', 'Enter'] },
      { id: 'mcq-choice', keys: ['A–D / 1–4'] },
      { id: 'reveal-mcq-feedback', keys: ['⌘', 'I'] },
      { keys: ['⌘ + ↑ ↑'], flowStage: 'recall' },
    ])
  })
})
