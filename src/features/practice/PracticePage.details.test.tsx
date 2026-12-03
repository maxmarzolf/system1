import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import PracticePage from './PracticePage'
import { ThemeProvider } from '@/app/theme'
import { mockFetch } from '@/test/fetch'
import { queryClient } from '@/api/client'
import { drill, evaluation, flush, mcqCard, pressKey, submitKey, typeCode, type Drill } from '@/test/app'

const SLOW = { timeout: 6000 }

// One card per pattern, each with code the inline notes recognise.
const PATTERN_DRILLS: Drill[] = [
  ['sliding-window', 'def f(nums, k):\n    left = 0\n    counts = {}\n    for right, value in enumerate(nums):\n        counts[value] = counts.get(value, 0) + 1\n        while len(counts) > k:\n            counts[nums[left]] -= 1\n            if counts[nums[left]] == 0:\n                del counts[nums[left]]\n            left += 1\n        best = max(best, right - left + 1)\n    {{missing}}'],
  ['binary-search', 'def f(nums, target):\n    lo, hi = 0, len(nums) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if nums[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    {{missing}}'],
  ['graphs', 'def f(graph, start):\n    seen = {start}\n    q = deque([start])\n    while q:\n        node = q.popleft()\n        for nxt in graph[node]:\n            if nxt not in seen:\n                seen.add(nxt)\n                q.append(nxt)\n    {{missing}}'],
  ['dynamic-programming', 'def f(nums):\n    dp = [0] * (len(nums) + 1)\n    for i in range(len(nums)):\n        take = nums[i] + dp[i - 1]\n        skip = dp[i]\n        dp[i + 1] = max(take, skip)\n    {{missing}}'],
  ['backtracking', 'def f(nums):\n    res = []\n    def backtrack(path):\n        if len(path) == len(nums):\n            res.append(path[:])\n            return\n        for n in nums:\n            path.append(n)\n            backtrack(path)\n            path.pop()\n    backtrack([])\n    {{missing}}'],
  ['union-find', 'def f(n, edges):\n    parent = list(range(n))\n    rank = [0] * n\n    def find(x):\n        while parent[x] != x:\n            x = parent[x]\n        return x\n    {{missing}}'],
  ['heap-priority-queue', 'def f(nums, k):\n    heap = []\n    for n in nums:\n        heapq.heappush(heap, n)\n        if len(heap) > k:\n            heapq.heappop(heap)\n    {{missing}}'],
  ['two-pointers', 'def f(nums):\n    left, right = 0, len(nums) - 1\n    while left < right:\n        left += 1\n        right -= 1\n    {{missing}}'],
  ['prefix-sums', 'def f(nums):\n    prefix = [0]\n    for n in nums:\n        prefix.append(prefix[-1] + n)\n    {{missing}}'],
  ['monotonic-stack', 'def f(nums):\n    stack = []\n    for i, n in enumerate(nums):\n        while stack and nums[stack[-1]] < n:\n            stack.pop()\n        stack.append(i)\n    {{missing}}'],
  ['intervals', 'def f(intervals):\n    intervals.sort()\n    out = [intervals[0]]\n    for start, end in intervals[1:]:\n        out[-1][1] = max(out[-1][1], end)\n    {{missing}}'],
].map(([pattern, solution], index) => drill(`p${index}`, {
  title: `Pattern ${pattern}`,
  tags: ['skill-map', pattern],
  solution,
  missing: 'return res',
}))

function setup(options: { drills?: Drill[]; attempt?: () => unknown; extra?: Parameters<typeof mockFetch>[0] } = {}) {
  const attempts: Record<string, unknown>[] = []
  const fetch = mockFetch([
    ...(options.extra ?? []),
    { match: '/api/coach/provider-default', body: { provider: 'openai' } },
    { match: '/api/catalog/playlists', body: { playlists: [] } },
    { match: '/api/skill-map', body: [] },
    { match: '/api/coach/problem-drills', body: { drills: options.drills ?? [drill('a')], llmUsed: false } },
    { method: 'POST', match: '/api/coach/flow-control', body: {
      stage: 'recall', cycle: 1, nextCardId: null, reason: 'Start with full recall.', focusSignal: null, evidenceCount: 0,
      mastery: { phase: 'establish', proficiency: 0, mastered: false, recentAverage: 0,
        consecutiveSuccesses: 0, successfulModalities: 0, weaknesses: [], modality: {} },
      generationContext: { phase: 'establish', proficiency: 0, weaknessSummary: '', recentAttempts: [] },
    } },
    {
      method: 'POST',
      match: '/api/coach/session-plan',
      body: { headline: 'Next: windows', focusTheme: 'Shrink timing', warmup: 'w', mainSet: 'm', cooldown: 'c', note: 'n', llmUsed: true },
    },
    {
      method: 'POST',
      match: '/api/attempts',
      respond: (_url, init) => {
        attempts.push(JSON.parse(String(init?.body)))
        return options.attempt?.() ?? { saved: true, attemptId: attempts.length, successful: true, evaluation: evaluation(true) }
      },
    },
  ])
  return { attempts, fetch }
}

const renderApp = (path = '/', state?: { startFlow: boolean }) =>
  render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[state ? { pathname: path, state } : path]}>
        <PracticePage />
      </MemoryRouter>
    </ThemeProvider>,
  )

describe('practice: session', () => {
  it('finishes the session and builds a coach plan', async () => {
    const { fetch } = setup()
    renderApp()
    await screen.findByText('TOPIC: Window a')
    submitKey()
    typeCode('def f(nums, k):\n    total = sum(nums[:k])\n    return total')
    submitKey()
    expect(await screen.findByText(/Session complete\. 1 of 1 cards were sound\./, undefined, SLOW)).toBeInTheDocument()
    expect(await screen.findByText('Next: windows')).toBeInTheDocument()
    expect(screen.getByText('Generated by LLM coach + rules.')).toBeInTheDocument()
    expect(fetch.calls.some((call) => call.url.includes('/api/coach/session-plan'))).toBe(true)
  })

  it('lets you revise a missed recall', async () => {
    const { attempts } = setup({
      drills: [drill('a'), drill('b')],
      attempt: () => ({ saved: true, attemptId: 1, successful: false, evaluation: evaluation(false) }),
    })
    renderApp()
    await screen.findByText('TOPIC: Window a')
    submitKey()
    typeCode('x = 1')
    submitKey()
    await screen.findByText('Needs work')
    submitKey() // revise
    typeCode('x = 2')
    submitKey()
    await waitFor(() => expect(attempts.length).toBeGreaterThanOrEqual(1))
  })
})

describe('practice: inline mode', () => {
  it('annotates each pattern while you type', async () => {
    // One deck per pattern: there is no Next card button to walk a longer deck.
    for (const patternDrill of PATTERN_DRILLS) {
      setup({ drills: [patternDrill] })
      const { unmount } = renderApp()
      await screen.findByText(`TOPIC: ${patternDrill.title}`)
      pressKey('i', { metaKey: true })
      submitKey()
      const lines = patternDrill.solution.replace('{{missing}}', 'return res').split('\n')
      for (let count = 1; count <= lines.length; count += 3) typeCode(lines.slice(0, count).join('\n'))
      await flush()
      expect(document.querySelector('.recall-code-editor')).not.toBeNull()
      unmount()
      queryClient.clear()
    }
  }, 30000)
})

describe('practice: multiple choice details', () => {
  it('renders code in questions and explanations', async () => {
    const card = {
      ...mcqCard('code'),
      question: 'What does this print?\n```python\nprint(sum([1, 2]))\n```',
      explanation: 'It adds:\n```python\nsum([1, 2]) == 3\n```',
    }
    setup({
      attempt: () => ({ saved: true, attemptId: 1, successful: false, evaluation: evaluation(false) }),
      extra: [{ method: 'POST', match: '/api/coach/multiple-choice-drills', body: { drills: [card], llmUsed: true } }],
    })
    renderApp()
    await screen.findByText('TOPIC: Window a')
    pressKey('ArrowDown', { metaKey: true })
    pressKey('ArrowDown', { metaKey: true })
    const choices = await screen.findByRole('radiogroup', { name: 'Answer choices' })
    expect(document.body.textContent).toContain('print(sum([1, 2]))')
    await userEvent.click(within(choices).getByText('A stack'))
    submitKey()
    await waitFor(() => expect(document.querySelector('.multiple-choice-option.incorrect')).not.toBeNull())
    pressKey('i', { metaKey: true })
    expect(await screen.findByText(/It adds/, undefined, SLOW)).toBeInTheDocument()
  })

  it('reports MCQ generation failures', async () => {
    setup({ extra: [{ method: 'POST', match: '/api/coach/multiple-choice-drills', status: 503, body: { detail: { message: 'Generator offline' } } }] })
    renderApp()
    await screen.findByText('TOPIC: Window a')
    pressKey('ArrowDown', { metaKey: true })
    pressKey('ArrowDown', { metaKey: true })
    expect((await screen.findAllByText('Generator offline')).length).toBeGreaterThan(0)
  })
})

describe('practice: flow control', () => {
  it('starts from the backend recommendation based on stored attempts', async () => {
    setup({
      extra: [{
        method: 'POST',
        match: '/api/coach/flow-control',
        body: {
          stage: 'ghost', cycle: 1, nextCardId: null, reason: 'Repair the latest weak attempt.', focusSignal: null, evidenceCount: 1,
          mastery: { phase: 'remediate', proficiency: 0, mastered: false, recentAverage: 0,
            consecutiveSuccesses: 0, successfulModalities: 0, weaknesses: ['2 missed code lines'], modality: {} },
          generationContext: { phase: 'remediate', proficiency: 0, weaknessSummary: '2 missed code lines', recentAttempts: [] },
        },
      }],
    })
    renderApp('/practice', { startFlow: true })
    expect(await screen.findByText(/Type only the \d+ targeted lines? from memory/, undefined, SLOW)).toBeInTheDocument()
  })
})
