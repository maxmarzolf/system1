import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'
import PracticePage from './PracticePage'
import { ThemeProvider } from '@/app/theme'
import { mockFetch, type FetchMock } from '@/test/fetch'
import { queryClient } from '@/api/client'
import { queryKeys } from '@/api/queries'
import { drill, evaluation, flush, lastEditor, mcqCard, pressKey, submitKey, typeCode } from '@/test/app'
import { PRACTICE_DECK_TUNING_STORAGE_KEY } from '@/shared/settings/practiceDeckTuning'

type Options = {
  attempt?: (body: Record<string, unknown>) => unknown
  attemptStatus?: number
  drillsStatus?: number
  flowStage?: 'recall' | 'ghost' | 'multiple-choice' | 'microdrill'
  extra?: Parameters<typeof mockFetch>[0]
}

let fetch: FetchMock
let attempts: Record<string, unknown>[]

function setup(options: Options = {}) {
  attempts = []
  fetch = mockFetch([
    ...(options.extra ?? []),
    { match: '/api/coach/provider-default', body: { provider: 'openai' } },
    { match: '/api/catalog/playlists', body: { playlists: [] } },
    { match: '/api/skill-map', body: [] },
    { match: '/api/coach/problem-drills', status: options.drillsStatus ?? 200, body: { drills: [drill('a'), drill('b'), drill('c')], llmUsed: false } },
    { match: '/api/coach/playlist-drills/', body: { drills: [drill('p1', { title: 'Playlist card' })], llmUsed: false } },
    { method: 'POST', match: '/api/coach/skill-map-drills', body: { drills: [drill('g1', { title: 'Generated card' })], llmUsed: true } },
    { method: 'POST', match: '/api/coach/multiple-choice-drills', body: { drills: [mcqCard('1'), mcqCard('2')], llmUsed: true } },
    { method: 'POST', match: '/api/coach/flow-control', body: {
      stage: options.flowStage ?? 'recall', cycle: 1, nextCardId: null, reason: 'Start with full recall.', focusSignal: null, evidenceCount: 0,
      mastery: { phase: 'establish', proficiency: 0, mastered: false, recentAverage: 0,
        consecutiveSuccesses: 0, successfulModalities: 0, weaknesses: [], modality: {} },
      generationContext: { phase: 'establish', proficiency: 0, weaknessSummary: '', recentAttempts: [] },
    } },
    {
      method: 'POST',
      match: '/api/attempts',
      status: options.attemptStatus ?? 201,
      respond: (_url, init) => {
        const body = JSON.parse(String(init?.body))
        attempts.push(body)
        return options.attempt?.(body) ?? { saved: true, attemptId: attempts.length, successful: false, evaluation: evaluation(false) }
      },
    },
  ])
}

const renderApp = (path = '/practice') =>
  render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <PracticePage />
      </MemoryRouter>
    </ThemeProvider>,
  )

beforeEach(() => setup())

describe('practice: recall', () => {
  it('loads a deck, starts an adaptive Flow immediately, and submits a recall rep', async () => {
    renderApp()
    expect(await screen.findByText('TOPIC: Window a')).toBeInTheDocument()
    expect(fetch.calls.some((call) => call.url.includes('/api/coach/problem-drills?count=10'))).toBe(true)
    expect(await screen.findByText('Type the full algorithm from memory')).toBeInTheDocument()
    typeCode('def f(nums, k):\n    return 0')
    submitKey()
    expect(await screen.findByText('Needs work')).toBeInTheDocument()
    expect(attempts[0]).toMatchObject({
      cardId: 'a',
      userAnswer: 'def f(nums, k):\n    return 0',
      modality: 'total-recall',
      signals: { flow: { anchorCardId: 'a', stage: 'recall', step: 0 } },
    })
  })

  it('uses the Tune random deck restriction when starting adaptive Flow', async () => {
    localStorage.setItem(PRACTICE_DECK_TUNING_STORAGE_KEY, JSON.stringify({ coreFamiliesOnly: true, selectedCoreFamilies: ['graphs', 'two-pointers'] }))
    renderApp()
    await waitFor(() => expect(fetch.calls.some(({ url }) => url.includes('/api/coach/problem-drills?count=10&coreFamiliesOnly=true'))).toBe(true))
    const deckRequest = new URL(fetch.calls.find(({ url }) => url.includes('/api/coach/problem-drills?count=10'))!.url)
    expect(deckRequest.searchParams.getAll('family')).toEqual(['two-pointers', 'graphs'])
    expect(await screen.findByText('TOPIC: Window a')).toBeInTheDocument()
    expect(fetch.calls.some(({ url }) => url.includes('/api/coach/flow-control'))).toBe(true)
  })

  it('starts an adaptive Flow at Coach\'s recommended stage on any arrival', async () => {
    setup({ flowStage: 'ghost' })
    renderApp()
    expect(await screen.findByText('TOPIC: Window a')).toBeInTheDocument()
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/)).toBeInTheDocument()
    expect(screen.getByLabelText('Question type')).toHaveTextContent('Ghost')
    await waitFor(() => expect(document.activeElement).toBe(lastEditor().contentDOM))
    expect(fetch.calls.some((call) => call.url.includes('/api/coach/flow-control'))).toBe(true)
    typeCode('def f(nums, k):\n    return 0')
    submitKey()
    await waitFor(() => expect(attempts[0]).toMatchObject({
      modality: 'ghost-rep',
      signals: { flow: { anchorCardId: 'a', stage: 'ghost', step: 0 } },
    }))
  })

  it('records a sound answer', async () => {
    setup({ attempt: () => ({ saved: true, attemptId: 1, successful: true, evaluation: evaluation(true) }) })
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    typeCode('def f(nums, k):\n    total = sum(nums[:k])\n    return total')
    submitKey()
    expect(await screen.findByText('Sound')).toBeInTheDocument()
  })

  it('shows when feedback could not be generated', async () => {
    setup({
      attempt: () => ({
        saved: true,
        attemptId: 1,
        successful: false,
        evaluation: evaluation(false),
        feedbackUnavailable: { code: 'provider_timeout', message: 'Claude timed out.', provider: 'claude' },
      }),
    })
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    typeCode('x = 1')
    submitKey()
    const panel = await screen.findByLabelText('Submission feedback unavailable')
    expect(within(panel).getByText(/Claude timed out/)).toBeInTheDocument()
  })

  it('shows why the server rejected an attempt instead of hiding it', async () => {
    setup({
      attemptStatus: 422,
      attempt: () => ({ detail: [{ loc: ['body', 'cardId'], msg: 'String should have at least 1 character' }] }),
    })
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    typeCode('x = 1')
    submitKey()
    expect(
      await screen.findByText('Your rep could not be saved: Invalid request: cardId: String should have at least 1 character'),
    ).toBeInTheDocument()
  })

  it('keeps the generic message when the server is down', async () => {
    setup({ attemptStatus: 503, attempt: () => ({ detail: 'down' }) })
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    typeCode('x = 1')
    submitKey()
    expect(await screen.findByText('Your rep could not be saved. Submit again to continue.')).toBeInTheDocument()
  })

  it('keeps the practice card free of controls', async () => {
    renderApp()
    await screen.findByText('TOPIC: Window a')
    expect(screen.queryByRole('button', { name: /Previous card|Next card|Start|Submit/ })).toBeNull()
    expect(document.querySelector('.card-control-bar')).toBeNull()
    expect(document.querySelector('.card-header')).toBeNull()
  })

  it('explains a deck that will not load', async () => {
    setup({
      drillsStatus: 500,
      extra: [{ method: 'POST', match: '/api/coach/skill-map-drills', status: 503, body: { detail: { message: 'No model provider is configured.' } } }],
    })
    renderApp()
    expect((await screen.findAllByText('No model provider is configured.')).length).toBeGreaterThan(0)
  })
})

const questionType = () => screen.getByLabelText('Question type')
const modeKey = (key: 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight') => {
  pressKey(key, { metaKey: true })
  pressKey(key, { metaKey: true })
}

describe('practice: question type', () => {
  it('has no card toolbar, and shows the question type in the navbar', async () => {
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    expect(screen.queryByRole('group', { name: 'Practice mode' })).toBeNull()
    expect(screen.queryByRole('button', { name: /card controls|Ghost Reps|MCQ/ })).toBeNull()
    expect(document.querySelector('.mcq-session-meta')).toBeNull()
    expect(questionType()).toHaveTextContent('Total Recall')
  })

  it('selects each modality with its double-tapped Cmd + arrow inside the active Flow', async () => {
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    pressKey('ArrowDown', { metaKey: true })
    expect(questionType()).toHaveTextContent('Total Recall')
    pressKey('ArrowDown', { metaKey: true })
    expect(questionType()).toHaveTextContent('MCQ')
    expect(await screen.findByRole('radiogroup', { name: 'Answer choices' })).toBeInTheDocument()
    modeKey('ArrowRight')
    expect(questionType()).toHaveTextContent('Ghost')
    modeKey('ArrowUp')
    expect(questionType()).toHaveTextContent('Total Recall')
    modeKey('ArrowLeft')
    await waitFor(() => expect(questionType()).toHaveTextContent('Microdrill'))
  })

  it('skips modalities switched off on /admin', async () => {
    const off = (disabledModalities: string[]) => setup({ extra: [{ match: '/api/catalog/practice-settings', body: {
      mcqQuestionCount: 5, playlistOrder: 'mastery', ghostScriptEnabled: true,
      disabledModalities, disabledAlgorithms: [],
    } }] })
    off(['ghost-rep'])
    const first = renderApp()
    await screen.findByText('Type the full algorithm from memory')
    await waitFor(() => expect(queryClient.getQueryData(queryKeys.practiceSettings)).toBeTruthy())
    modeKey('ArrowRight')
    expect(questionType()).toHaveTextContent('Total Recall')
    first.unmount()
    queryClient.clear()

    // The recommended stage is off: Practice moves the Flow to the first stage still on.
    off(['total-recall'])
    const second = renderApp()
    await screen.findByText('TOPIC: Window a')
    await waitFor(() => expect(questionType()).toHaveTextContent('Ghost'))
    second.unmount()
    queryClient.clear()

    // Every flow modality is off: show the status notice instead of starting a Flow.
    off(['total-recall', 'ghost-rep', 'mcq', 'microdrill'])
    renderApp()
    expect(await screen.findByText(/switched off in \/admin/)).toBeInTheDocument()
  })

  it('starts a Flow automatically without adding configuration controls to the card', async () => {
    renderApp('/practice')
    await screen.findByText('Type the full algorithm from memory')
    expect(screen.queryByLabelText('Flow configuration')).toBeNull()
    expect(document.querySelector('.card-control-bar')).toBeNull()
  })

  it('explains when an adaptive recommendation cannot be loaded', async () => {
    setup({ extra: [{ method: 'POST', match: '/api/coach/flow-control', status: 503, body: { detail: 'Unavailable' } }] })
    renderApp('/practice')
    expect(await screen.findByRole('alert')).toHaveTextContent('Flow recommendation unavailable; try again.')
  })

  it('runs Ghost Reps inside the active Flow and lets you submit repeated reps', async () => {
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    modeKey('ArrowRight')
    expect(questionType()).toHaveTextContent('Ghost')
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/)).toBeInTheDocument()
    typeCode('def f(nums, k):\n    total = sum(nums[:k])')
    submitKey()
    await waitFor(() => expect(attempts[0]).toMatchObject({
      modality: 'ghost-rep',
      signals: { flow: { anchorCardId: 'a', stage: 'ghost' } },
    }))
    // Submitting again starts another Ghost Rep instead of leaving the Flow.
    submitKey()
    typeCode('def f(nums, k):\n    total = sum(nums[:k])')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(2))
    expect(attempts[1]).toMatchObject({ modality: 'ghost-rep', signals: { flow: { anchorCardId: 'a', stage: 'ghost' } } })
  })

  it('responds to keyboard shortcuts', async () => {
    renderApp()
    expect(await screen.findByText('Type the full algorithm from memory')).toBeInTheDocument()
    pressKey('g', { metaKey: true })
    pressKey('l', { metaKey: true })
    pressKey('i', { metaKey: true })
    pressKey('ArrowRight', { metaKey: true })
    pressKey('ArrowRight', { metaKey: true })
    await flush(50)
  })
})

describe('practice: multiple choice', () => {
  it('generates questions inside the Flow and records the chosen answer', async () => {
    setup({ attempt: (body) => ({ saved: true, attemptId: 1, successful: body.selectedChoiceId === 'A', evaluation: evaluation(body.selectedChoiceId === 'A') }) })
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    modeKey('ArrowDown')
    const choices = await screen.findByRole('radiogroup', { name: 'Answer choices' })
    expect(fetch.calls.some((call) => call.url.includes('/api/coach/multiple-choice-drills'))).toBe(true)
    expect(screen.queryByRole('button', { name: /Submit/ })).toBeNull()
    pressKey('2') // second answer
    expect(within(choices).getByRole('radio', { name: /A sorted list/ })).toHaveAttribute('aria-checked', 'true')
    pressKey('a') // first answer
    expect(within(choices).getByRole('radio', { name: /A min-heap of size k/ })).toHaveAttribute('aria-checked', 'true')
    submitKey()
    await waitFor(() => expect(attempts[0]).toMatchObject({
      selectedChoiceId: 'A',
      signals: { flow: { anchorCardId: 'a', stage: 'multiple-choice' } },
    }))
  })

  it('advances the Flow with Mod+Enter after a graded MCQ', async () => {
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    modeKey('ArrowDown')
    await screen.findByText('Which structure keeps the top k? (1)')
    pressKey('a')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(1))
    expect(screen.queryByText('Press Cmd/Ctrl+Enter to continue.')).toBeNull()
    const flowCallsBefore = fetch.calls.filter((call) => call.url.includes('/api/coach/flow-control')).length
    pressKey('Enter', { metaKey: true })
    await waitFor(() => expect(fetch.calls.filter((call) => call.url.includes('/api/coach/flow-control')).length).toBeGreaterThan(flowCallsBefore))
    expect(await screen.findByText('Type the full algorithm from memory')).toBeInTheDocument()
  })

  it('reveals incorrect MCQ feedback only with Mod+I and resets it on the next MCQ stage', async () => {
    setup({ flowStage: 'multiple-choice' })
    renderApp()
    await screen.findByText('Which structure keeps the top k? (1)')
    pressKey('b')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(1))
    await waitFor(() => expect(document.querySelector('.multiple-choice-option.incorrect')).not.toBeNull())
    expect(document.querySelector('.mcq-feedback-incorrect')).toBeNull()
    expect(screen.queryByText('Press Cmd/Ctrl+Enter to continue.')).toBeNull()

    pressKey('i', { ctrlKey: true })
    expect(document.querySelector('.mcq-feedback-incorrect')).not.toBeNull()
    expect(screen.getByText('The heap evicts the smallest.')).toBeInTheDocument()

    pressKey('Enter', { metaKey: true })
    await waitFor(() => expect(document.querySelector('.mcq-feedback-incorrect')).toBeNull())
    await screen.findByText('Which structure keeps the top k? (1)')
    pressKey('b')
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(2))
    await waitFor(() => expect(document.querySelector('.multiple-choice-option.incorrect')).not.toBeNull())
    expect(document.querySelector('.mcq-feedback-incorrect')).toBeNull()
  })

  it('shows why the server would not grade an answer', async () => {
    setup({
      attemptStatus: 422,
      attempt: () => ({ detail: { code: 'mcq_unknown_problem', message: "Unknown multiple-choice problem '1'." } }),
    })
    renderApp()
    await screen.findByText('Type the full algorithm from memory')
    modeKey('ArrowDown')
    const choices = await screen.findByRole('radiogroup', { name: 'Answer choices' })
    await userEvent.click(within(choices).getByText('A min-heap of size k'))
    submitKey()
    expect(
      await screen.findByText("Your answer could not be graded: Unknown multiple-choice problem '1'."),
    ).toBeInTheDocument()
  })
})

describe('practice: deck sources', () => {
  const playlists = {
    playlists: [
      { slug: 'blind', title: 'Blind', description: '', staticDeck: true, questions: [{ title: 'Two Sum', coreShape: 'Hash Map', methods: [] }] },
      { slug: 'live', title: 'Live', description: '', questions: [{ title: 'Three Sum', coreShape: 'Two Pointers', methods: ['sort'] }] },
    ],
  }
  const sse = (...titles: string[]) =>
    titles.map((title, index) => `event: drill\ndata: ${JSON.stringify({ index, total: titles.length, drill: drill(`s${index}`, { title }) })}\n\n`).join('')
    + 'event: done\ndata: {"count": 1}\n\n'

  it('loads a static playlist from the URL', async () => {
    setup({ extra: [{ match: '/api/catalog/playlists', body: playlists }] })
    renderApp('/practice?playlist=blind')
    expect(await screen.findByText('TOPIC: Playlist card')).toBeInTheDocument()
  })

  it('streams a generated playlist', async () => {
    setup({
      extra: [
        { match: '/api/catalog/playlists', body: playlists },
        { method: 'POST', match: '/api/coach/skill-map-drills-stream', text: sse('Streamed card') },
      ],
    })
    renderApp('/practice?playlist=live')
    expect(await screen.findByText('TOPIC: Streamed card')).toBeInTheDocument()
  })

  it('falls back to a single request when streaming fails', async () => {
    setup({
      extra: [
        { match: '/api/catalog/playlists', body: playlists },
        { method: 'POST', match: '/api/coach/skill-map-drills-stream', text: 'event: error\ndata: {"message": "boom"}\n\n' },
      ],
    })
    renderApp('/practice?playlist=live')
    expect(await screen.findByText('TOPIC: Generated card')).toBeInTheDocument()
  })

  it('reports an unavailable static playlist', async () => {
    setup({
      extra: [
        { match: '/api/catalog/playlists', body: playlists },
        { match: '/api/coach/playlist-drills/', status: 500 },
      ],
    })
    renderApp('/practice?playlist=blind')
    expect((await screen.findAllByText('Static playlist is unavailable right now.')).length).toBeGreaterThan(0)
  })

  it('focuses a pattern from a focusPattern link and starts a Flow on that algorithm', async () => {
    setup({ extra: [{ match: '/api/skill-map', body: [{ algorithm: 'Sliding Window', skills: ['expand', 'shrink'] }] }] })
    renderApp('/practice?focusPattern=sliding-window')
    await screen.findByText('Type the full algorithm from memory')
    expect(questionType()).toHaveTextContent('Total Recall')
    expect(fetch.calls.some((call) => call.url.includes('/api/coach/flow-control'))).toBe(true)
  })

  it('focuses a tag', async () => {
    renderApp('/practice?focusTag=heap')
    expect(await screen.findByText('TOPIC: Window a')).toBeInTheDocument()
    expect(fetch.calls.some((call) => call.url.includes('tag=heap'))).toBe(true)
  })
})
