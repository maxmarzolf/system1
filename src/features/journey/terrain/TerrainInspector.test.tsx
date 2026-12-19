import { createRef } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { queryClient } from '@/api/client'
import { mockFetch } from '@/test/fetch'
import TerrainInspector from './TerrainInspector'

const recallSubmission = {
  id: 101,
  createdAt: '2026-03-03T15:30:00Z',
  modality: 'recall',
  title: 'Heap Push',
  question: 'Implement heap push.\n```python\ndef push(h, x):\n    pass\n```',
  choices: [],
  userAnswer: 'heapq.heappush(h, x)',
  correctAnswer: 'heapq.heappush(h, x)',
  successful: true,
  elapsedMs: 75_000,
  algorithms: [{ slug: 'heap', algorithm: 'Heap' }],
  evaluation: {
    verdict: 'correct',
    score: { overall: 94.5 },
    feedback: 'Clean heap push.',
    signalSpec: { algorithm: 'heap', version: 1 },
    llmTrace: [{ attempt: 1, provider: 'openai', model: 'gpt-4.1', ok: true, latencyMs: 320 }],
    jevTrace: [{ model: 'jev-1', latencyMs: 180, questions: ['q1'], answers: ['yes'] }],
  },
  generationTrace: [],
}

const mcqSubmission = {
  id: 102,
  createdAt: '2026-03-03T16:10:00Z',
  modality: 'mcq',
  title: 'Window Invariant',
  question: 'When does the left pointer advance?',
  choices: [
    { id: 'A', text: 'When the window breaks the constraint', correct: true },
    { id: 'B', text: 'Never', correct: false },
  ],
  userAnswer: 'B. Never',
  correctAnswer: 'A',
  successful: false,
  elapsedMs: 8_000,
  algorithms: [{ slug: 'sliding-window', algorithm: 'Sliding Window' }],
  evaluation: { verdict: 'incorrect', score: { overall: 40 } },
  generationTrace: [],
}

describe('TerrainInspector', () => {
  it('renders day submissions with Summary, Signals, and Model calls tabs and reports column slice changes', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/submissions', body: { date: '2026-03-03', algorithms: [], submissions: [recallSubmission, mcqSubmission] } }])
    const onClose = vi.fn()
    const onSliceChange = vi.fn()
    const panelRef = createRef<HTMLElement>()

    render(
      <TerrainInspector
        date="2026-03-03"
        algorithms={[]}
        algorithmNames={new Map([['heap', 'Heap']])}
        panelRef={panelRef}
        onClose={onClose}
        onSliceChange={onSliceChange}
      />,
    )

    expect(screen.getByText('Loading submissions…')).toBeInTheDocument()
    expect(await screen.findByText('Heap Push')).toBeInTheDocument()
    expect(screen.getByText('1m 15s')).toBeInTheDocument()
    expect(screen.getByText('2 submissions · 1 passed')).toBeInTheDocument()
    // First submission sits near the top of the column.
    expect(onSliceChange).toHaveBeenLastCalledWith(0.92)
    // Summary tab shows answer and expected expanded by default.
    expect(screen.getAllByText('heapq.heappush(h, x)')).toHaveLength(2)

    // Switch to Signals and Model calls tabs.
    await userEvent.click(screen.getByRole('tab', { name: 'Signals' }))
    expect(screen.getByText('Raw evaluation')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: /Model calls\s*2/ }))
    expect(screen.getByText('Grading LLM calls (1)')).toBeInTheDocument()
    expect(screen.getByText('Jev (1)')).toBeInTheDocument()

    // Select the second submission: switches back to Summary and moves the 3D slice down.
    await userEvent.click(screen.getByRole('button', { name: /#2/ }))
    expect(screen.getByText('Window Invariant')).toBeInTheDocument()
    expect(screen.getByText('When the window breaks the constraint')).toBeInTheDocument()
    expect(onSliceChange.mock.calls.at(-1)?.[0]).toBeCloseTo(0.15)

    // Wheel and click events stay contained inside the HUD drawer.
    const wheelSpy = vi.fn()
    window.addEventListener('wheel', wheelSpy)
    fireEvent.wheel(panelRef.current!, { deltaY: 40 })
    window.removeEventListener('wheel', wheelSpy)
    expect(wheelSpy).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: 'Close submission inspector' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('handles empty days (filtered and unfiltered) and request failures', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/submissions', body: { date: '2026-03-04', algorithms: ['heap'], submissions: [] } }])
    const { rerender } = render(
      <TerrainInspector
        date="2026-03-04"
        algorithms={['heap']}
        algorithmNames={new Map([['heap', 'Heap']])}
        panelRef={createRef()}
        onClose={vi.fn()}
        onSliceChange={vi.fn()}
      />,
    )
    expect(await screen.findByText('No Heap submissions on this day.')).toBeInTheDocument()

    queryClient.clear()
    mockFetch([{ match: '/api/history/submissions', status: 500 }])
    rerender(
      <TerrainInspector
        date="2026-03-05"
        algorithms={[]}
        algorithmNames={new Map()}
        panelRef={createRef()}
        onClose={vi.fn()}
        onSliceChange={vi.fn()}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load submissions (500)')
  })

  it('renders empty code answers without an expected block and handles zero elapsed time', async () => {
    queryClient.clear()
    mockFetch([{
      match: '/api/history/submissions',
      body: {
        date: '2026-03-06',
        algorithms: [],
        submissions: [
          {
            ...recallSubmission,
            id: 103,
            userAnswer: '',
            correctAnswer: '',
            elapsedMs: 0,
            question: '',
            evaluation: {},
          },
        ],
      },
    }])
    render(
      <TerrainInspector
        date="2026-03-06"
        algorithms={[]}
        algorithmNames={new Map()}
        panelRef={createRef()}
        onClose={vi.fn()}
        onSliceChange={vi.fn()}
      />,
    )
    expect(await screen.findByText('(empty)')).toBeInTheDocument()
    expect(screen.queryByText('Expected')).toBeNull()
  })
})
