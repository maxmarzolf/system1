import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import PracticePage from './PracticePage'
import { ThemeProvider } from '@/app/theme'
import { mockFetch } from '@/test/fetch'
import { drill, evaluation, mcqCard, pressKey, submitKey, typeCode } from '@/test/app'

const SLOW = { timeout: 6000 }

const expectQuestionPanel = () => {
  expect(document.querySelector('.question_panel .question_label')).toHaveTextContent('Question')
  expect(document.querySelector('.prompt-surface-panel, .prompt-section-label')).toBeNull()
}

function setup(attempt: (body: Record<string, unknown>) => boolean) {
  const attempts: Record<string, unknown>[] = []
  const fetch = mockFetch([
    { match: '/api/coach/provider-default', body: { provider: 'openai' } },
    { match: '/api/catalog/playlists', body: { playlists: [] } },
    { match: '/api/skill-map', body: [] },
    { match: '/api/coach/problem-drills', body: { drills: [drill('a'), drill('b')], llmUsed: false } },
    { method: 'POST', match: '/api/coach/multiple-choice-drills', body: { drills: [mcqCard('1'), mcqCard('2')], llmUsed: true } },
    {
      method: 'POST',
      match: '/api/coach/micro-drill',
      body: { prompt: 'Fill the window', language: 'python', template: 'total = ___\nreturn total', answers: ['sum(nums[:k])'] },
    },
    {
      method: 'POST', match: '/api/coach/flow-control',
      respond: (_url, init) => {
        const request = JSON.parse(String(init?.body)) as { step: number }
        const latest = attempts.at(-1)
        const lastModality = String(latest?.modality ?? '')
        const stage = !latest ? 'recall' : ({ 'total-recall': 'ghost', 'ghost-rep': 'microdrill', mcq: 'microdrill', microdrill: 'recall' } as Record<string, string>)[lastModality] ?? 'recall'
        return {
          stage, cycle: Math.floor(request.step / 4) + 1, nextCardId: null,
          reason: 'Test recommendation', focusSignal: null, evidenceCount: attempts.length,
          mastery: { phase: latest ? 'remediate' : 'establish', proficiency: 0, mastered: false,
            recentAverage: 0, consecutiveSuccesses: 0, successfulModalities: 0, weaknesses: [], modality: {} },
          generationContext: { phase: latest ? 'remediate' : 'establish', proficiency: 0, weaknessSummary: '', recentAttempts: [] },
        }
      },
    },
    {
      method: 'POST',
      match: '/api/attempts',
      respond: (_url, init) => {
        const body = JSON.parse(String(init?.body))
        attempts.push(body)
        const successful = attempt(body)
        return { saved: true, attemptId: attempts.length, successful, evaluation: evaluation(successful) }
      },
    },
  ])
  render(
    <ThemeProvider>
      <MemoryRouter initialEntries={['/practice']}>
        <PracticePage />
      </MemoryRouter>
    </ThemeProvider>,
  )
  return { attempts, fetch }
}

const continueFlow = () => {
  expect(screen.queryByRole('button', { name: /^(Next|Continue to the next modality)$/ })).toBeNull()
  expect(document.querySelector('.card-control-button-flow-next')).toBeNull()
  pressKey('Enter', { metaKey: true })
}
const continueRecallOrGhostFlow = async () => {
  await waitFor(() => expect(document.querySelector('.recall-submit-summary:not(.recall-submit-summary-loading)')).not.toBeNull(), SLOW)
  continueFlow()
}

describe('practice flow', () => {
  it('lets modality hotkeys override an adaptive Flow, then follows Coach on Continue', async () => {
    const { attempts } = setup(() => false)
    await screen.findByText('Type the full algorithm from memory', undefined, SLOW)

    pressKey('ArrowRight', { metaKey: true })
    pressKey('ArrowRight', { metaKey: true })
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/, undefined, SLOW)).toBeInTheDocument()

    pressKey('ArrowDown', { metaKey: true })
    pressKey('ArrowDown', { metaKey: true })
    expect(await screen.findByRole('radiogroup', { name: 'Answer choices' }, SLOW)).toBeInTheDocument()

    pressKey('ArrowLeft', { metaKey: true })
    pressKey('ArrowLeft', { metaKey: true })
    expect(await screen.findByText('Fill the window', undefined, SLOW)).toBeInTheDocument()

    pressKey('ArrowUp', { metaKey: true })
    pressKey('ArrowUp', { metaKey: true })
    await screen.findByText('Type the full algorithm from memory', undefined, SLOW)
    typeCode('def f(nums, k):\n    return 0')
    submitKey()
    await waitFor(() => expect(attempts[0]).toMatchObject({
      modality: 'total-recall', signals: { flow: { anchorCardId: 'a', stage: 'recall' } },
    }), SLOW)
    await continueRecallOrGhostFlow()
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/, undefined, SLOW)).toBeInTheDocument()
  }, 30000)

  it('adapts from a recall miss to ghost reps, a microdrill and an MCQ', async () => {
    localStorage.setItem('practice-flow-v1', JSON.stringify({
      mode: 'custom', blocks: [{ stage: 'multiple-choice', count: 1 }], randomStages: ['multiple-choice'],
    }))
    const { attempts, fetch } = setup(() => false)
    await waitFor(() => expect(screen.getByLabelText('Question type')).toHaveTextContent('Total Recall'))

    // Recall, missed.
    await screen.findByText('Type the full algorithm from memory', undefined, SLOW)
    expectQuestionPanel()
    await waitFor(() => expect(document.querySelector('.cm-editor')).not.toBeNull(), SLOW)
    typeCode('def f(nums, k):\n    return 0')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(1))
    await continueRecallOrGhostFlow()

    // Ghost reps on the missed lines.
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/, undefined, SLOW)).toBeInTheDocument()
    expectQuestionPanel()
    await waitFor(() => expect(document.querySelector('.cm-recall-ghost-text')).toHaveTextContent('total = sum(nums[:k])'))
    typeCode('def f(nums, k):\n    total = sum(nums[:k])\n    return total')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(2))
    expect(attempts[1]).toMatchObject({ modality: 'ghost-rep' })
    await continueRecallOrGhostFlow()

    // Microdrill: fill the blank.
    expect(await screen.findByText('Fill the window', undefined, SLOW)).toBeInTheDocument()
    expectQuestionPanel()
    expect(screen.queryByRole('button', { name: 'Submit' })).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Blank 1, line 1'), { target: { value: 'sum(nums[:k])' } })
    expect(screen.queryByLabelText('Flow configuration')).toBeNull()
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(3), SLOW)
    expect(attempts[2]).toMatchObject({ modality: 'microdrill' })
    expect(fetch.calls.some((call) => call.url.includes('/api/coach/micro-drill'))).toBe(true)
    continueFlow()

    // The direct modality keys also work inside a running flow.
    pressKey('ArrowUp', { metaKey: true })
    pressKey('ArrowUp', { metaKey: true })
    expect(screen.getByLabelText('Question type')).toHaveTextContent('Total Recall')
    pressKey('ArrowRight', { metaKey: true })
    pressKey('ArrowRight', { metaKey: true })
    expect(screen.getByLabelText('Question type')).toHaveTextContent('Ghost')
    expect(document.querySelector('.flow-coach-transition')).toBeNull()
  }, 30000)

  it('starts a Flow directly in MCQ and follows the adaptive recommendation', async () => {
    const { attempts } = setup(() => true)
    await screen.findByText('Type the full algorithm from memory', undefined, SLOW)
    pressKey('ArrowDown', { metaKey: true })
    pressKey('ArrowDown', { metaKey: true })
    const choices = await screen.findByRole('radiogroup', { name: 'Answer choices' }, SLOW)
    expectQuestionPanel()
    await userEvent.click(within(choices).getByText('A min-heap of size k'))
    submitKey()
    await waitFor(() => expect(attempts[0]).toMatchObject({ modality: 'mcq', selectedChoiceId: 'A' }), SLOW)
    await waitFor(() => expect(document.querySelector('.mcq-feedback-correct')).not.toBeNull())
    expect(screen.queryByText('Press Cmd/Ctrl+Enter to continue.')).toBeNull()
    submitKey()
    expect(document.querySelector('.mcq-feedback-correct')).not.toBeNull()
    continueFlow()
    expect(await screen.findByText('Fill the window', undefined, SLOW)).toBeInTheDocument()
  }, 30000)

  it('lets you submit multiple ghost reps in a row inside a Flow, then continues the Flow on Mod+Enter', async () => {
    const { attempts } = setup(() => true)
    await screen.findByText('Type the full algorithm from memory', undefined, SLOW)

    pressKey('ArrowRight', { metaKey: true })
    pressKey('ArrowRight', { metaKey: true })
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/, undefined, SLOW)).toBeInTheDocument()

    // Submit Ghost Rep #1.
    typeCode('def f(nums, k):\n    total = sum(nums[:k])\n    return total')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(1), SLOW)
    await waitFor(() => expect(document.querySelector('.recall-submit-summary:not(.recall-submit-summary-loading)')).not.toBeNull(), SLOW)
    expect(attempts[0]).toMatchObject({ modality: 'ghost-rep', signals: { flow: { anchorCardId: 'a', stage: 'ghost' } } })

    // Press Mod+Shift+Enter again to repeat another Ghost Rep without leaving the Flow.
    submitKey()
    await waitFor(() => expect(document.querySelector('.recall-submit-summary')).toBeNull(), SLOW)
    typeCode('def f(nums, k):\n    total = sum(nums[:k])\n    return total')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(2), SLOW)
    await waitFor(() => expect(document.querySelector('.recall-submit-summary:not(.recall-submit-summary-loading)')).not.toBeNull(), SLOW)
    expect(attempts[1]).toMatchObject({ modality: 'ghost-rep', signals: { flow: { anchorCardId: 'a', stage: 'ghost' } } })

    // Pressing Mod+Enter (Continue practice) advances the Flow via Coach.
    continueFlow()
    expect(await screen.findByText('Fill the window', undefined, SLOW)).toBeInTheDocument()
  }, 30000)
})
