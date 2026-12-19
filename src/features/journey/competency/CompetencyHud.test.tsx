import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import CompetencyHud, { CompetencyPill } from './CompetencyHud'
import { competencyFill, dayTicks, daysAgo, practiceHref, rankedAlgorithms, standingOf } from './competencyDisplay'
import { competencyAlgorithm, competencyCell, competencyTerrain } from '@/test/competency'
import { mockFetch } from '@/test/fetch'
import { queryClient } from '@/api/client'
import { queryKeys } from '@/api/queries'

function Practice() {
  const location = useLocation()
  return <output data-testid="practice">{location.search}</output>
}

const renderHud = (
  props: Partial<Parameters<typeof CompetencyHud>[0]> = {},
) => {
  const onSelect = props.onSelect ?? vi.fn()
  const onClose = props.onClose ?? vi.fn()
  const view = render(
    <MemoryRouter>
      <Routes>
        <Route
          path="/"
          element={(
            <CompetencyHud
              onSelect={onSelect}
              onClose={onClose}
              selectedAlgorithms={props.selectedAlgorithms}
              onToggleAlgorithm={props.onToggleAlgorithm}
            />
          )}
        />
        <Route path="/practice" element={<Practice />} />
      </Routes>
    </MemoryRouter>,
  )
  return { onSelect, onClose, ...view }
}

describe('competency display helpers', () => {
  it('ranks weakest first, names standings, and colours from error through warning to accent', () => {
    expect(rankedAlgorithms(competencyTerrain()).map((algorithm) => algorithm.slug)).toEqual(['heap', 'sliding-window'])
    const tied = { ...competencyTerrain(), algorithms: [competencyAlgorithm({ slug: 'b', name: 'B', competency: 5 }), competencyAlgorithm({ slug: 'a', name: 'A', competency: 5 })] }
    expect(rankedAlgorithms(tied).map((algorithm) => algorithm.name)).toEqual(['A', 'B'])
    expect(standingOf('review')).toBe('review')
    expect(standingOf('anything')).toBe('learn')
    expect(competencyFill(0)).toBe('color-mix(in srgb, var(--hc-warning) 0%, var(--hc-error))')
    expect(competencyFill(75)).toBe('color-mix(in srgb, var(--hc-accent) 50%, var(--hc-warning))')
    expect(competencyFill(150)).toContain('var(--hc-accent) 100%')
    expect([daysAgo(0), daysAgo(1), daysAgo(9)]).toEqual(['today', 'yesterday', '9 days ago'])
    expect(dayTicks(0)).toEqual([])
    expect(dayTicks(3)).toEqual([0, 1, 2])
    expect(dayTicks(101)).toEqual([0, 25, 50, 75, 100])
    expect(practiceHref({ slug: 'heap' })).toBe('/practice?focusPattern=heap')
  })
})

describe('CompetencyPill', () => {
  it('displays live overall score, trend, and free-fall alert and toggles the HUD', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: competencyTerrain() }])
    const onToggle = vi.fn()
    render(<CompetencyPill open={false} onToggle={onToggle} />)
    const button = screen.getByRole('button', { name: /Competency/ })
    expect(await within(button).findByText('83')).toBeInTheDocument()
    expect(within(button).getByText('Improving')).toBeInTheDocument()
    expect(within(button).getByLabelText('1 decaying past threshold')).toHaveTextContent('!')
    await userEvent.click(button)
    expect(onToggle).toHaveBeenCalledTimes(1)
  })
})

describe('CompetencyHud', () => {
  it('lists algorithms weakest first with why, the trend, filter toggle, and a way to practise', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: competencyTerrain() }])
    const onToggleAlgorithm = vi.fn()
    const { onClose } = renderHud({ selectedAlgorithms: ['heap'], onToggleAlgorithm })
    expect(screen.getByText('Loading competency…')).toBeInTheDocument()
    const list = await screen.findByRole('list', { name: 'Competency today, weakest first' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows.map((row) => row.querySelector('strong')?.textContent)).toEqual(['!Heap', 'Sliding Window with a very long name', 'Trees'])
    expect(within(rows[0]).getByText('Review')).toHaveAttribute('data-tip', expect.stringContaining('has faded'))
    expect(within(rows[0]).getByRole('meter', { name: 'Heap competency' })).toHaveAttribute('aria-valuenow', '76.8')
    expect(within(rows[0]).getByRole('meter', { name: 'Heap competency' }).textContent).toBe('')
    expect(rows[0]).toHaveTextContent(/last 80 on Mar 1 · 2 days ago · 2 answers/)
    expect(within(rows[0]).getByRole('img', { name: 'Heap: the last 3 days of competency' }).querySelectorAll('circle')).toHaveLength(1)
    expect(within(rows[1]).getByText('Strong')).toBeInTheDocument()
    expect(screen.getByText('fade 2%/day')).toBeInTheDocument()

    // Inline 3D terrain filter button does not expand the row.
    const filterHeap = within(rows[0]).getByRole('button', { name: 'Filter terrain to Heap' })
    expect(filterHeap).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(filterHeap)
    expect(onToggleAlgorithm).toHaveBeenCalledWith('heap')
    expect(rows[0]).toHaveAttribute('aria-expanded', 'false')

    await userEvent.click(screen.getByRole('button', { name: 'Close competency panel' }))
    expect(onClose).toHaveBeenCalledTimes(1)

    await userEvent.click(within(rows[0]).getByRole('button', { name: 'Practise Heap' }))
    expect(await screen.findByTestId('practice')).toHaveTextContent('?focusPattern=heap')
  })

  it('disables Practise for an algorithm switched off on /admin', async () => {
    queryClient.clear()
    mockFetch([
      { match: '/api/history/competency', body: competencyTerrain() },
      { match: '/api/catalog/practice-settings', body: {
        mcqQuestionCount: 5, playlistOrder: 'mastery', ghostScriptEnabled: true,
        disabledModalities: [], disabledAlgorithms: ['heap'],
      } },
    ])
    queryClient.removeQueries({ queryKey: queryKeys.practiceSettings })
    renderHud()
    const list = await screen.findByRole('list', { name: 'Competency today, weakest first' })
    const off = await within(list).findByRole('button', { name: 'Heap is switched off in /admin.' })
    expect(off).toBeDisabled()
    expect(within(list).getByRole('button', { name: 'Practise Trees' })).toBeEnabled()
    queryClient.removeQueries({ queryKey: queryKeys.practiceSettings })
  })

  it('puts an overall row above the list with its whole history', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: competencyTerrain() }])
    renderHud()
    const overall = await screen.findByRole('meter', { name: 'Overall competency' })
    expect(overall).toHaveAttribute('aria-valuenow', '83.4')
    expect(overall.textContent).toBe('')
    const row = overall.closest('.competency-overall') as HTMLElement
    expect(row).toHaveTextContent('Overall')
    expect(row).toHaveTextContent('83')
    expect(row.closest('ol')).toBeNull()
    const graph = within(row).getByRole('img', { name: 'Overall competency from Mar 1 to Mar 3' })
    expect(graph.querySelector('polyline')?.getAttribute('points')?.split(' ')).toHaveLength(3)
    expect(within(row).getByText('Improving')).toHaveClass('competency-chip-strong')
    expect(within(row).getByText('Improving')).toHaveAttribute('data-tip', 'Up 3.4 points over the last week.')
  })

  it.each([
    ['regressing', -5.2, 'Regressing', 'competency-chip-learn', 'Down 5.2 points over the last week.'],
    ['maintaining', 0, 'Maintaining', 'competency-chip-review', 'No change over the last week.'],
    ['maintaining', null, 'Maintaining', 'competency-chip-review', 'No change over the last week.'],
  ])('labels a %s week', async (trend, weekChange, label, chip, tip) => {
    queryClient.clear()
    const terrain = competencyTerrain()
    terrain.overall = { ...terrain.overall, trend, weekChange }
    mockFetch([{ match: '/api/history/competency', body: terrain }])
    renderHud()
    const badge = await screen.findByText(label)
    expect(badge).toHaveClass(chip)
    expect(badge).toHaveAttribute('data-tip', tip)
  })

  it('shows no trend label when the server sends none', async () => {
    queryClient.clear()
    const terrain = competencyTerrain()
    terrain.overall = { ...terrain.overall, trend: 'sideways' }
    mockFetch([{ match: '/api/history/competency', body: terrain }])
    renderHud()
    await screen.findByRole('meter', { name: 'Overall competency' })
    expect(screen.queryByText(/Improving|Maintaining|Regressing/)).toBeNull()
  })

  it('shows only the last 30 days in the collapsed preview', async () => {
    queryClient.clear()
    const terrain = competencyTerrain()
    const days = Array.from({ length: 40 }, (_, index) => `2026-02-${String(index + 1).padStart(2, '0')}`)
    terrain.cells = [...days.map((date) => competencyCell('sliding-window', date, 50, false)), ...terrain.cells]
    mockFetch([{ match: '/api/history/competency', body: terrain }])
    renderHud()
    expect(await screen.findByRole('img', { name: 'Sliding Window with a very long name: the last 30 days of competency' })).toBeInTheDocument()
  })

  it('has no overall row before any answer', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: { ...competencyTerrain(), overall: { competency: null, weekChange: null, trend: null, days: [] } } }])
    renderHud()
    await screen.findByRole('list', { name: 'Competency today, weakest first' })
    expect(screen.queryByRole('meter', { name: 'Overall competency' })).toBeNull()
  })

  it('flags free fall and never-practised algorithms', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: competencyTerrain() }])
    renderHud()
    const list = await screen.findByRole('list', { name: 'Competency today, weakest first' })
    const rows = within(list).getAllByRole('listitem')
    expect(within(rows[0]).getByLabelText('Decaying for more than 10 days.')).toHaveTextContent('!')
    expect(within(rows[0]).getByLabelText('Decaying for more than 10 days.')).toHaveAttribute('data-tip', 'Decaying for more than 10 days.')
    expect(within(rows[1]).queryByText('!')).toBeNull()
    expect(rows[2]).toHaveTextContent('Trees')
    expect(within(rows[2]).getByLabelText('Never practiced.')).toHaveTextContent('-')
    expect(within(rows[2]).getByText('Not started')).toHaveAttribute('data-tip', 'Never practiced.')
    expect(within(rows[2]).queryByRole('meter')).toBeNull()
    await userEvent.click(rows[2]) // not expandable
    expect(rows[2]).not.toHaveAttribute('aria-expanded')
    await userEvent.click(within(rows[2]).getByRole('button', { name: 'Practise Trees' }))
    expect(await screen.findByTestId('practice')).toHaveTextContent('?focusPattern=trees')
  })

  it('expands a row into its history graph, a heat strip whose practised days open answers, and its signals', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: competencyTerrain() }])
    const { onSelect } = renderHud()
    const list = await screen.findByRole('list', { name: 'Competency today, weakest first' })
    const heap = within(list).getAllByRole('listitem')[0]
    expect(heap).toHaveAttribute('aria-expanded', 'false')
    expect(within(heap).queryByText('Strongest signals')).toBeNull()

    await userEvent.click(heap)
    expect(heap).toHaveAttribute('aria-expanded', 'true')
    expect(heap).toHaveClass('competency-row-expanded')
    expect(within(heap).getByRole('img', { name: 'Heap: competency from Mar 1 to Mar 3' }).querySelectorAll('.competency-detail-dot')).toHaveLength(1)
    const strongest = within(heap).getByText('Strongest signals').parentElement as HTMLElement
    expect(strongest).toHaveTextContent(/Concept recognition\s*96\s*1 answer/)
    expect(within(heap).getByText('Weakest signals').parentElement).toHaveTextContent(/Correct choice\s*40\s*2 answers/)

    const strip = within(heap).getByRole('group', { name: 'Heap by day; practised days open their answers' })
    expect(strip.querySelectorAll('rect')).toHaveLength(3)
    const status = within(heap).getByRole('status')
    fireEvent.mouseEnter(strip.querySelectorAll('rect')[2])
    expect(status).toHaveTextContent('Heap · Mar 3 · competency 76.8 · not practised: decayed from Mar 1')
    fireEvent.mouseLeave(strip)
    expect(status).toHaveTextContent('Hover a day for its values')

    const practised = within(strip).getByRole('button', { name: 'Heap · Mar 1 · competency 80.0 · 2 answers, 9 signals averaged' })
    await userEvent.click(practised)
    expect(onSelect).toHaveBeenCalledWith('2026-03-01', 'heap')
    expect(heap).toHaveAttribute('aria-expanded', 'true')
    fireEvent.focus(practised)
    expect(status).toHaveTextContent('Heap · Mar 1')
    fireEvent.keyDown(practised, { key: 'Enter' })
    fireEvent.keyDown(practised, { key: ' ' })
    fireEvent.keyDown(practised, { key: 'x' })
    expect(onSelect).toHaveBeenCalledTimes(3)

    const sliding = within(list).getByRole('listitem', { name: 'Sliding Window with a very long name: show details' })
    sliding.focus()
    fireEvent.keyDown(sliding, { key: 'Enter' })
    expect(sliding).toHaveAttribute('aria-expanded', 'true')
    expect(within(sliding).getAllByText('Not enough signals yet.')).toHaveLength(2)
    fireEvent.keyDown(sliding, { key: ' ' })
    expect(sliding).toHaveAttribute('aria-expanded', 'false')
    fireEvent.keyDown(sliding, { key: 'a' })
    expect(sliding).toHaveAttribute('aria-expanded', 'false')

    await userEvent.click(within(heap).getByRole('meter'))
    expect(heap).toHaveAttribute('aria-expanded', 'false')
  })

  it('handles an empty history, unpractised-only, a single day, and errors', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: { decayPerDay: 0.02, freeFallDays: 10, overall: { competency: null, weekChange: null, trend: null, days: [] }, algorithms: [], unpractised: [], days: [], cells: [] } }])
    const empty = renderHud()
    await screen.findByText('No graded answers yet.')
    empty.unmount()

    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: { decayPerDay: 0.02, freeFallDays: 10, overall: { competency: null, weekChange: null, trend: null, days: [] }, algorithms: [], unpractised: [{ slug: 'trees', name: 'Trees' }], days: [], cells: [] } }])
    const unpractisedOnly = renderHud()
    await screen.findByText('No graded answers yet.')
    expect(screen.getByRole('button', { name: 'Practise Trees' })).toBeInTheDocument()
    unpractisedOnly.unmount()

    queryClient.clear()
    const single = {
      decayPerDay: 0.02,
      freeFallDays: 10,
      overall: { competency: 50, weekChange: 0, trend: 'maintaining', days: [{ date: '2026-03-01', competency: 50 }] },
      unpractised: [],
      algorithms: [competencyAlgorithm({ slug: 'heap', name: 'Heap', competency: 50, answers: 1, daysSince: 1 })],
      days: ['2026-03-01'],
      cells: [competencyCell('heap', '2026-03-01', 50, true)],
    }
    mockFetch([{ match: '/api/history/competency', body: single }])
    const second = renderHud()
    expect(await screen.findByText(/yesterday · 1 answer$/)).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Heap: the last 1 day of competency' })).toBeInTheDocument()
    second.unmount()

    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', status: 503 }])
    renderHud()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Competency terrain unavailable (503)'))
  })
})
