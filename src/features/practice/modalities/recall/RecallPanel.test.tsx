import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { defaultCodeEditorTuning } from '@/shared/settings/codeEditorTuning'
import RecallPanel from './RecallPanel'
import type { RecallAttempt } from './useRecallAttempt'

vi.mock('@/features/practice/editor/RecallCodeEditor', () => ({
  default: ({ aiCompletionEnabled }: { aiCompletionEnabled: boolean }) =>
    <div data-testid="recall-editor" data-ghost-script={String(aiCompletionEnabled)} />,
}))
vi.mock('./LiveAiCoach', () => ({ default: () => <div data-testid="live-coach" /> }))

const attempt = {
  phase: 'typing', input: 'a = 1', latest: null, minHeight: undefined, error: '', aiCompletionStatus: '',
  editorRef: { current: null }, previewRef: { current: null }, evaluation: null, feedback: null, history: [],
  change: vi.fn(), onEnterKey: vi.fn(), markAiCompletionShown: vi.fn(), setAiCompletionStatus: vi.fn(),
} as unknown as RecallAttempt

const props = {
  hasDeck: true, loading: false, error: '', attempt, target: 'a = 1', theme: 'dark-high-contrast' as const,
  tuning: defaultCodeEditorTuning, ghostReps: false, ghostScriptEnabled: false, ghostStageLines: null,
  inlineEnabled: false, inlineTask: undefined, inFlow: false, locked: false, evaluating: false,
  aiCompletion: { cardId: 'a', cardTitle: 'Card', prompt: 'Recall it', provider: 'openai', historyKey: 'a' },
}

describe('RecallPanel ghost script', () => {
  it('keeps live coaching on when inline suggestions are switched off', () => {
    const { rerender } = render(<RecallPanel {...props} />)
    expect(screen.getByTestId('live-coach')).toBeInTheDocument()
    expect(screen.getByTestId('recall-editor')).toHaveAttribute('data-ghost-script', 'false')

    rerender(<RecallPanel {...props} ghostScriptEnabled />)
    expect(screen.getByTestId('live-coach')).toBeInTheDocument()
    expect(screen.getByTestId('recall-editor')).toHaveAttribute('data-ghost-script', 'true')

    rerender(<RecallPanel {...props} ghostScriptEnabled tuning={{ ...defaultCodeEditorTuning, aiCompletion: false }} />)
    expect(screen.queryByTestId('live-coach')).toBeNull()
    expect(screen.getByTestId('recall-editor')).toHaveAttribute('data-ghost-script', 'false')
  })
})
