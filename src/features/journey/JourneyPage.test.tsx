import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import * as THREE from 'three'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { queryClient } from '@/api/client'
import { ThemeProvider } from '@/app/theme'
import JourneyPage from './JourneyPage'
import { competencyTerrain } from '@/test/competency'
import { mockFetch } from '@/test/fetch'

// A WebGL renderer that draws nothing: the scene, camera, controls and raycasting are real three.js.
const renderers: FakeRenderer[] = []
class FakeRenderer {
  domElement = Object.assign(document.createElement('canvas'), {
    setPointerCapture: vi.fn(),
    releasePointerCapture: vi.fn(),
  })
  rendered = 0
  disposed = false
  constructor() {
    renderers.push(this)
  }
  setPixelRatio() {}
  setClearColor() {}
  compile() {}
  setSize() {}
  render() {
    this.rendered += 1
  }
  dispose() {
    this.disposed = true
  }
}

vi.mock('three', async (importOriginal) => {
  const actual = await importOriginal<typeof import('three')>()
  return { ...actual, WebGLRenderer: vi.fn(() => new FakeRenderer()) }
})

const context2d = {
  fillText: vi.fn(),
  measureText: (text: string) => ({ width: text.length * 10 }),
}

let intersections: { index?: number }[] = []

beforeEach(() => {
  queryClient.clear()
  renderers.length = 0
  intersections = []
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(((type: string) =>
    type === '2d' ? context2d : {}) as never)
  vi.spyOn(THREE.Raycaster.prototype, 'intersectObject').mockImplementation(() => intersections as never)
  vi.stubGlobal('IntersectionObserver', class {
    observe() {}
    disconnect() {}
  })
  // Run animation frames on demand, never on their own.
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1280)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(800)
})

const overview = {
  algorithms: [
    { algorithm: 'Heap', slug: 'heap' },
    { algorithm: 'Trees', slug: 'trees' },
  ],
  ghostRepActivity: {
    windowEnd: '2026-03-03',
    days: [
      { date: '2026-03-01', segments: [{ slug: 'heap', count: 1 }] },
      { date: '2026-03-02', segments: [{ slug: 'heap', count: 1 }, { slug: 'trees', count: 2 }] },
      { date: '2026-03-03', segments: [] },
    ],
  },
}

const renderJourney = () =>
  render(
    <ThemeProvider>
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<JourneyPage />} />
          <Route path="/practice" element={<output data-testid="practice" />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  )

const submissions = (url: string) => {
  const params = new URL(url, 'http://x').searchParams
  return { date: params.get('date'), algorithms: params.getAll('algorithm'), submissions: [] }
}

describe('JourneyPage', () => {
  const routes = (overrides: Record<string, unknown> = {}, journeySettings: Record<string, unknown> = { body: { terrainShape: 'rectangular' } }) =>
    mockFetch([
      { match: '/api/coach/provider-default', body: { provider: 'openai' } },
      { match: '/api/catalog/journey-settings', ...journeySettings },
      { match: '/api/history/competency', body: competencyTerrain() },
      { match: '/api/history/submissions', respond: submissions },
      { match: '/api/skill-map-overview', body: overview, ...overrides },
    ])

  it('renders a single full-viewport 3D hologram with algorithm filter and submission HUD', async () => {
    const fetch = routes()
    renderJourney()
    const terrainStage = await screen.findByRole('group', { name: /3D daily work terrain/ })
    expect(document.querySelectorAll('.app-history > section')).toHaveLength(1)
    expect(fetch.calls.find((call) => call.url.includes('skill-map-overview'))?.url).toContain('historyDays=365')

    // Filter to Heap + Trees in the hologram popover, inspect a day in the HUD, then clear filters.
    await userEvent.click(screen.getByRole('button', { name: 'Filter' }))
    const popover = screen.getByRole('group', { name: 'Filter terrain by algorithm' })
    await userEvent.click(within(popover).getByRole('button', { name: /Heap/ }))
    await userEvent.click(within(popover).getByRole('button', { name: /Trees/ }))
    fireEvent.keyDown(document, { key: 'Escape' })

    fireEvent.focus(terrainStage)
    fireEvent.keyDown(terrainStage, { key: 'Enter' })
    expect(await screen.findByRole('complementary', { name: /Submission inspector for/ })).toBeInTheDocument()
    await waitFor(() =>
      expect(fetch.calls.some((call) =>
        call.url.includes('/api/history/submissions')
        && call.url.includes('date=2026-03-02')
        && call.url.includes('algorithm=heap')
        && call.url.includes('algorithm=trees'))).toBe(true),
    )

    await userEvent.click(screen.getByRole('button', { name: 'Remove Trees filter' }))
    expect(screen.queryByRole('button', { name: 'Remove Trees filter' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Remove Heap filter' }))
    expect(screen.queryByRole('button', { name: 'Remove Heap filter' })).toBeNull()

    await userEvent.click(screen.getByRole('button', { name: 'Filter' }))
    await userEvent.click(within(screen.getByRole('group', { name: 'Filter terrain by algorithm' })).getByRole('button', { name: /Heap/ }))
    await userEvent.click(within(screen.getByRole('group', { name: 'Filter terrain by algorithm' })).getByRole('button', { name: 'Clear algorithm filters' }))
    expect(screen.queryByRole('button', { name: 'Remove Heap filter' })).toBeNull()
  })

  it('opens Competency HUD from the dock pill, filters the terrain inline, and transitions into Submission HUD on day click', async () => {
    const fetch = routes()
    renderJourney()
    await screen.findByRole('group', { name: /3D daily work terrain/ })

    // Live Competency pill displays overall score & opens the frosted Competency HUD drawer.
    const pill = await screen.findByRole('button', { name: /Competency\s*83/ })
    await userEvent.click(pill)
    expect(await screen.findByRole('complementary', { name: 'Competency by algorithm' })).toBeInTheDocument()

    // Clicking a practised day in an expanded row closes Competency HUD, isolates Heap, and opens the Submission HUD.
    await userEvent.click(await screen.findByRole('listitem', { name: 'Heap: show details' }))
    await userEvent.click(await screen.findByRole('button', { name: /^Heap · Mar 1 · competency 80.0/ }))
    expect(screen.queryByRole('complementary', { name: 'Competency by algorithm' })).toBeNull()
    expect(await screen.findByRole('complementary', { name: /Submission inspector for Sunday, March 1, 2026/ })).toBeInTheDocument()
    await waitFor(() =>
      expect(fetch.calls.some((call) =>
        call.url.includes('/api/history/submissions')
        && call.url.includes('date=2026-03-01')
        && call.url.includes('algorithm=heap'))).toBe(true),
    )
    expect(screen.getByRole('button', { name: 'Remove Heap filter' })).toBeInTheDocument()
  })

  it('does not open Practice when Enter is pressed on the Journey background', async () => {
    routes()
    renderJourney()
    await screen.findByRole('group', { name: /3D daily work terrain/ })
    fireEvent.keyDown(document.body, { key: 'Enter' })
    expect(screen.queryByTestId('practice')).toBeNull()
  })

  it('reports an unavailable daily work terrain', async () => {
    routes({ status: 500 })
    renderJourney()
    expect(await screen.findByRole('alert')).toHaveTextContent('500')
  })

  it('uses the square terrain layout when configured in Admin settings, and falls back to rectangular on error', async () => {
    routes({}, { body: { terrainShape: 'square' } })
    const { unmount } = renderJourney()
    expect(await screen.findByRole('group', { name: /across 3 days/ })).toBeInTheDocument()
    unmount()

    queryClient.clear()
    routes({}, { status: 500 })
    renderJourney()
    expect(await screen.findByRole('group', { name: /across 1 week/ })).toBeInTheDocument()
  })
})
