import { useEffect, useEffectEvent } from 'react'
import { matchesHotkey } from '@/shared/lib/hotkeys'
import { INLINE_FEEDBACK_ENABLED } from '../lib/types'

/**
 * The practice card's keyboard shortcuts: Mod+Shift+Enter runs the card's action (start or submit
 * Recall, Ghost and MCQ). Mod+Enter advances a submitted Flow stage or moves to the next
 * standalone MCQ.
 * Card navigation and the flow stage hotkeys live with the session and flow hooks.
 */
export function usePracticeHotkeys({
  onSubmitKey,
  onContinueKey,
  recallActive,
  flowActive,
  onToggleAiCompletion,
  onToggleInline,
  onRevealMcqFeedback,
}: {
  /** Mod+Shift+Enter: run the card's primary action, button or not. */
  onSubmitKey: () => void
  /** Mod+Enter: continue a completed Flow stage or standalone MCQ. */
  onContinueKey: () => boolean
  /** Recall is on screen; the support toggles only apply to it. */
  recallActive: boolean
  /** Inline feedback is fixed by the flow while one runs. */
  flowActive: boolean
  onToggleAiCompletion: () => void
  onToggleInline: () => void
  /** Mod+I reveals the incorrect MCQ feedback after grading. */
  onRevealMcqFeedback: () => boolean
}) {
  const onSubmit = useEffectEvent(() => onSubmitKey())
  const onContinue = useEffectEvent(() => onContinueKey())
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.repeat || event.isComposing || event.altKey || !matchesHotkey(event, 'submit-card')) return
      event.preventDefault()
      event.stopPropagation()
      onSubmit()
    }
    window.addEventListener('keydown', handler, true)
    return () => window.removeEventListener('keydown', handler, true)
  }, [])

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.repeat || event.isComposing || event.altKey || event.shiftKey || !matchesHotkey(event, 'primary-card-action')) return
      if (!onContinue()) return
      event.preventDefault()
      event.stopPropagation()
    }
    window.addEventListener('keydown', handler, true)
    return () => window.removeEventListener('keydown', handler, true)
  }, [])

  const onSupportKey = useEffectEvent((event: KeyboardEvent) => {
    if (!event.repeat && !event.isComposing && !event.altKey && !event.shiftKey && matchesHotkey(event, 'reveal-mcq-feedback') && onRevealMcqFeedback()) {
      event.preventDefault()
      event.stopPropagation()
      return
    }
    if (!recallActive) return
    if (matchesHotkey(event, 'toggle-ai-completion')) {
      event.preventDefault()
      onToggleAiCompletion()
      return
    }
    if (flowActive) return
    if (INLINE_FEEDBACK_ENABLED && matchesHotkey(event, 'toggle-inline-feedback')) {
      event.preventDefault()
      onToggleInline()
    }
  })
  useEffect(() => {
    const handler = (event: KeyboardEvent) => onSupportKey(event)
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])
}
