import { useState } from 'react'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import * as THREE from 'three'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DailyWorkTerrain from './DailyWorkTerrain'
import { queryClient } from '@/api/client'
import { ThemeProvider, useTheme } from '@/app/theme'
import { competencyTerrain } from '@/test/competency'
import { mockFetch } from '@/test/fetch'
import { shortDate, type DailyWorkActivity, type DailyWorkAlgorithm } from '../activityGrid'

// A WebGL renderer that draws nothing: the scene, camera, controls and raycasting are real three.js.
const renderers: FakeRenderer[] = []
class FakeRenderer {
  domElement = Object.assign(document.createElement('canvas'), {
    setPointerCapture: vi.fn(),
    releasePointerCapture: vi.fn(),
  })
  rendered = 0
  disposed = false
  scene: THREE.Scene | null = null
  camera: THREE.Camera | null = null
  constructor() {
    renderers.push(this)
  }
  setPixelRatio() {}
  setClearColor() {}
  compile() {}
  setSize() {}
  render(scene: THREE.Scene, camera: THREE.Camera) {
    this.rendered += 1
    this.scene = scene
    this.camera = camera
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

let columnHits: { instanceId?: number }[] = []
let tileHits: { instanceId?: number }[] = []
let sectionHits: { instanceId?: number; distance: number }[] = []
let visibilityCallback: ((entries: { isIntersecting: boolean }[]) => void) | null = null

beforeEach(() => {
  queryClient.clear()
  mockFetch([{ match: '/api/history/submissions', body: { date: '2026-03-03', algorithms: [], submissions: [] } }])
  renderers.length = 0
  columnHits = []
  tileHits = []
  sectionHits = []
  context2d.fillText.mockClear()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(((type: string) =>
    type === '2d' ? context2d : {}) as never)
  vi.spyOn(THREE.Raycaster.prototype, 'intersectObject').mockImplementation(((object: THREE.Object3D) =>
    (object.name === 'daily-work-columns' ? columnHits : object.name === 'daily-work-sections' ? sectionHits : tileHits)) as never)
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback: typeof visibilityCallback) {
      visibilityCallback = callback
    }
    observe() {}
    disconnect() {}
  })
  // Run animation frames on demand, never on their own.
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(800)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(600)
})

afterEach(() => {
  document.documentElement.classList.remove('journey-snap')
})

const sampleAlgorithms: DailyWorkAlgorithm[] = [
  { algorithm: 'Heap', slug: 'heap' },
  { algorithm: 'Sliding Window', slug: 'sliding-window' },
]

// 2026-03-01 is Sunday: 6 days with work on Sun (1), Tue (4), Thu (8) and Saturday empty (null).
const sampleActivity = (): DailyWorkActivity => ({
  windowEnd: '2026-03-06',
  days: [
    { date: '2026-03-01', segments: [{ slug: 'heap', count: 1 }] },
    { date: '2026-03-02', segments: [] },
    { date: '2026-03-03', segments: [{ slug: 'heap', count: 2 }, { slug: 'sliding-window', count: 2 }] },
    { date: '2026-03-04', segments: [] },
    { date: '2026-03-05', segments: [{ slug: 'unknown-slug', count: 8 }] },
    { date: '2026-03-06', segments: [] },
  ],
})

const runFrames = (time = 0) => {
  const frames = (requestAnimationFrame as unknown as ReturnType<typeof vi.fn>).mock.calls.map(([callback]) => callback)
  ;(requestAnimationFrame as unknown as ReturnType<typeof vi.fn>).mockClear()
  act(() => frames.forEach((callback: FrameRequestCallback) => callback(time)))
}

/** Run ``ms`` of 60 Hz frames, as a camera glide needs. */
const runFor = (from: number, ms: number) => {
  for (let time = from; time <= from + ms; time += 16) runFrames(time)
}

function ThemeFlip() {
  const { setTheme } = useTheme()
  return <button type="button" onClick={() => setTheme('light-high-contrast')}>light</button>
}

const clickCanvas = (canvas: HTMLCanvasElement, x: number, y: number, endX = x, endY = y) => {
  fireEvent(canvas, new MouseEvent('pointerdown', { clientX: x, clientY: y, bubbles: true }))
  fireEvent(canvas, new MouseEvent('pointerup', { clientX: endX, clientY: endY, bubbles: true }))
  fireEvent.click(canvas, { clientX: endX, clientY: endY })
}

const renderTerrain = (props: Parameters<typeof DailyWorkTerrain>[0] = {}) =>
  render(
    <MemoryRouter>
      <ThemeProvider>
        <DailyWorkTerrain {...props} />
        <ThemeFlip />
      </ThemeProvider>
    </MemoryRouter>,
  )

describe('DailyWorkTerrain', () => {
  it('extrudes practised days into 3D columns sized and shaded by submission count, with no view picker', () => {
    const { unmount } = renderTerrain({ activity: sampleActivity(), algorithmOrder: sampleAlgorithms })
    expect(screen.queryByRole('group', { name: 'Journey view' })).toBeNull()
    const stage = screen.getByRole('group', { name: /3D daily work terrain: 3 active days and 13 submissions across 1 week \(peak 8 in a day\)/ })
    expect(stage).toBeInTheDocument()

    // First rAF mounts the scene and starts reveal; second finishes reveal.
    runFrames(0)
    expect(renderers).toHaveLength(1)
    expect(renderers[0].rendered).toBe(1)
    const columnGroup = renderers[0].scene!.getObjectByName('daily-work-column-group') as THREE.Group
    expect(columnGroup.scale.y).toBeCloseTo(0.001)

    runFrames(performance.now() + 2000)
    expect(columnGroup.scale.y).toBeCloseTo(1)
    expect(renderers[0].rendered).toBe(2)

    const columns = renderers[0].scene!.getObjectByName('daily-work-columns') as THREE.InstancedMesh
    const tileFrames = renderers[0].scene!.getObjectByName('daily-work-tile-frames') as THREE.InstancedMesh
    const tileFills = renderers[0].scene!.getObjectByName('daily-work-tile-fills') as THREE.InstancedMesh
    expect(columns.count).toBe(3)
    expect(tileFrames.count).toBe(7)
    expect(tileFills.count).toBe(7)

    // Column vertical scales increase strictly with submission counts (1 < 4 < 8).
    const scales = [0, 1, 2].map((index) => {
      const matrix = new THREE.Matrix4()
      columns.getMatrixAt(index, matrix)
      const scale = new THREE.Vector3()
      matrix.decompose(new THREE.Vector3(), new THREE.Quaternion(), scale)
      return scale.y
    })
    expect(scales[1]).toBeGreaterThan(scales[0])
    expect(scales[2]).toBeGreaterThan(scales[1])

    // Higher submission counts shift warmer (higher red channel), while empty days stay uniform.
    const low = new THREE.Color()
    const medium = new THREE.Color()
    const high = new THREE.Color()
    tileFrames.getColorAt(0, low)
    tileFrames.getColorAt(2, medium)
    tileFrames.getColorAt(4, high)
    expect(medium.r).toBeGreaterThan(low.r)
    expect(high.r).toBeGreaterThan(medium.r)

    const emptyMon = new THREE.Color()
    const emptyWed = new THREE.Color()
    const outOfRangeSat = new THREE.Color()
    tileFills.getColorAt(1, emptyMon)
    tileFills.getColorAt(3, emptyWed)
    tileFills.getColorAt(6, outOfRangeSat)
    expect(emptyMon.equals(emptyWed)).toBe(true)
    expect(outOfRangeSat.r + outOfRangeSat.g + outOfRangeSat.b).toBeLessThan(emptyMon.r + emptyMon.g + emptyMon.b)

    // Labels include weekdays and peak count.
    expect(context2d.fillText).toHaveBeenCalledWith('Mon', expect.any(Number), expect.any(Number))
    expect(context2d.fillText).toHaveBeenCalledWith('Wed', expect.any(Number), expect.any(Number))
    expect(context2d.fillText).toHaveBeenCalledWith('Fri', expect.any(Number), expect.any(Number))
    expect(context2d.fillText).toHaveBeenCalledWith('8 peak', expect.any(Number), expect.any(Number))

    // Pauses rendering when scrolled off screen and disposes on unmount.
    visibilityCallback?.([{ isIntersecting: false }])
    runFrames(performance.now() + 2500)
    expect(renderers[0].rendered).toBe(2)
    unmount()
    expect(renderers[0].disposed).toBe(true)
  })

  it('fits a full 52-week calendar inside the camera view and raycasts 3D columns for real', () => {
    const activity: DailyWorkActivity = {
      windowEnd: '2027-02-28',
      days: Array.from({ length: 365 }, (_, index) => ({
        date: new Date(Date.UTC(2026, 2, index + 1)).toISOString().slice(0, 10),
        segments: index === 0 || index === 364 ? [{ slug: 'heap', count: index === 364 ? 12 : 2 }] : [],
      })),
    }
    renderTerrain({ activity, algorithmOrder: sampleAlgorithms })
    runFrames(0)
    runFrames(performance.now() + 2000)

    const scene = renderers[0].scene!
    const camera = renderers[0].camera!
    scene.updateMatrixWorld(true)
    camera.updateMatrixWorld(true)

    const tileFrames = scene.getObjectByName('daily-work-tile-frames') as THREE.InstancedMesh
    const columns = scene.getObjectByName('daily-work-columns') as THREE.InstancedMesh
    const first = new THREE.Matrix4()
    const last = new THREE.Matrix4()
    tileFrames.getMatrixAt(0, first)
    tileFrames.getMatrixAt(tileFrames.count - 1, last)
    expect(Math.abs(new THREE.Vector3().setFromMatrixPosition(first).project(camera).x)).toBeLessThan(1)
    expect(Math.abs(new THREE.Vector3().setFromMatrixPosition(last).project(camera).x)).toBeLessThan(1)

    // Real three.js raycasting hits the latest extruded column.
    vi.mocked(THREE.Raycaster.prototype.intersectObject).mockRestore()
    const lastColumnMatrix = new THREE.Matrix4()
    columns.getMatrixAt(1, lastColumnMatrix)
    const position = new THREE.Vector3()
    const scale = new THREE.Vector3()
    lastColumnMatrix.decompose(position, new THREE.Quaternion(), scale)
    const midPoint = position.clone().setY(scale.y * 0.5).project(camera)
    const raycaster = new THREE.Raycaster()
    raycaster.setFromCamera(new THREE.Vector2(midPoint.x, midPoint.y), camera)
    expect(raycaster.intersectObject(columns)[0]?.instanceId).toBe(1)
  })

  it('renders a near-square consecutive-day grid with row date labels when shape is square', () => {
    const activity: DailyWorkActivity = {
      windowEnd: '2027-02-28',
      days: Array.from({ length: 365 }, (_, index) => ({
        date: new Date(Date.UTC(2026, 2, index + 1)).toISOString().slice(0, 10),
        segments: index === 0 || index === 364 ? [{ slug: 'heap', count: index === 364 ? 12 : 2 }] : [],
      })),
    }
    renderTerrain({ activity, algorithmOrder: sampleAlgorithms, shape: 'square' })
    expect(screen.getByRole('group', { name: /across 365 days/ })).toBeInTheDocument()
    runFrames(0)
    runFrames(performance.now() + 2000)

    const scene = renderers[0].scene!
    const camera = renderers[0].camera!
    scene.updateMatrixWorld(true)
    camera.updateMatrixWorld(true)

    const tileFrames = scene.getObjectByName('daily-work-tile-frames') as THREE.InstancedMesh
    const tileFills = scene.getObjectByName('daily-work-tile-fills') as THREE.InstancedMesh
    expect(tileFrames.count).toBe(365)
    expect(context2d.fillText).toHaveBeenCalledWith(shortDate('2026-03-01'), expect.any(Number), expect.any(Number))
    expect(context2d.fillText).toHaveBeenCalledWith('12 peak', expect.any(Number), expect.any(Number))

    // Alternate calendar months tint the empty floor tiles (Mar 31 vs Apr 1).
    const marchEmpty = new THREE.Color()
    const aprilEmpty = new THREE.Color()
    tileFills.getColorAt(30, marchEmpty)
    tileFills.getColorAt(31, aprilEmpty)
    expect(marchEmpty.equals(aprilEmpty)).toBe(false)

    // Full year fits inside view with day 0 at top-left, row end at right, last day below.
    const first = new THREE.Matrix4()
    const rowEnd = new THREE.Matrix4()
    const last = new THREE.Matrix4()
    tileFrames.getMatrixAt(0, first)
    tileFrames.getMatrixAt(18, rowEnd)
    tileFrames.getMatrixAt(tileFrames.count - 1, last)
    const [firstPoint, rowEndPoint, lastPoint] = [first, rowEnd, last].map((matrix) =>
      new THREE.Vector3().setFromMatrixPosition(matrix).project(camera),
    )
    for (const point of [firstPoint, rowEndPoint, lastPoint]) {
      expect(Math.abs(point.x)).toBeLessThan(1)
      expect(Math.abs(point.y)).toBeLessThan(1)
    }
    expect(firstPoint.x).toBeLessThan(0)
    expect(firstPoint.y).toBeGreaterThan(0)
    expect(rowEndPoint.x).toBeGreaterThan(0)
    expect(lastPoint.y).toBeLessThan(0)
  })

  it('hovers columns and empty tiles, distinguishes clicks from orbit drags, and highlights inspectedDate', async () => {
    const onInspectDate = vi.fn()
    const { rerender } = renderTerrain({
      activity: sampleActivity(),
      algorithmOrder: sampleAlgorithms,
      inspectedDate: '2026-03-01',
      onInspectDate,
    })
    runFrames(0)
    runFrames(performance.now() + 2000)

    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 800, height: 600 } as DOMRect)
    const hoverOutline = renderers[0].scene!.getObjectByName('daily-work-hover-outline') as THREE.LineSegments

    // Hovering column 1 (2026-03-03: 4 submissions across Heap and Sliding Window).
    columnHits = [{ instanceId: 1 }]
    fireEvent.pointerMove(canvas, { clientX: 790, clientY: 5 })
    const tooltip = await screen.findByRole('status')
    expect(tooltip).toHaveTextContent('Tue Mar 3')
    expect(tooltip).toHaveTextContent('4 submissions')
    expect(tooltip).toHaveTextContent('Heap, Sliding Window')
    expect(hoverOutline.visible).toBe(true)
    expect(hoverOutline.scale.y).toBeGreaterThan(1)
    expect(canvas.style.cursor).toBe('pointer')

    // A short press + click inspects that day.
    clickCanvas(canvas, 400, 300, 402, 301)
    expect(onInspectDate).toHaveBeenCalledWith('2026-03-03')

    // Dragging to orbit does not trigger inspection on release.
    onInspectDate.mockClear()
    clickCanvas(canvas, 400, 300, 440, 310)
    expect(onInspectDate).not.toHaveBeenCalled()

    // Hovering column 2 falls back to the raw slug when not in algorithmOrder.
    columnHits = [{ instanceId: 2 }]
    fireEvent.pointerMove(canvas, { clientX: 10, clientY: 300 })
    expect(screen.getByRole('status')).toHaveTextContent('unknown-slug')

    // Hovering an unpractised real day shows a flat hover outline and "No submissions"; click does nothing.
    columnHits = []
    tileHits = [{ instanceId: 1 }] // Monday Mar 2
    fireEvent.pointerMove(canvas, { clientX: 300, clientY: 300 })
    expect(screen.getByRole('status')).toHaveTextContent('Mon Mar 2')
    expect(screen.getByRole('status')).toHaveTextContent('No submissions')
    expect(hoverOutline.visible).toBe(true)
    expect(hoverOutline.scale.y).toBeCloseTo(0.001)
    clickCanvas(canvas, 300, 300)
    expect(onInspectDate).not.toHaveBeenCalled()

    // Hovering an out-of-range boundary slot clears tooltip and outline.
    tileHits = [{ instanceId: 6 }]
    fireEvent.pointerMove(canvas, { clientX: 300, clientY: 300 })
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
    expect(hoverOutline.visible).toBe(false)

    // Pointer leave clears hover state cleanly.
    columnHits = [{ instanceId: 0 }]
    fireEvent.pointerMove(canvas, { clientX: 200, clientY: 200 })
    expect(await screen.findByRole('status')).toHaveTextContent('1 submission')
    fireEvent.pointerLeave(canvas)
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
    expect(hoverOutline.visible).toBe(false)

    // Updating inspectedDate updates selection colors in place without creating a second renderer.
    const nextActivity = sampleActivity()
    rerender(
      <MemoryRouter>
        <ThemeProvider>
          <DailyWorkTerrain activity={nextActivity} algorithmOrder={sampleAlgorithms} inspectedDate="2026-03-03" onInspectDate={onInspectDate} />
          <ThemeFlip />
        </ThemeProvider>
      </MemoryRouter>,
    )
    const edges = renderers[0].scene!.getObjectByName('daily-work-column-edges') as THREE.LineSegments
    expect(edges).toBeTruthy()
  })

  it('supports keyboard navigation across practised days and Ctrl/Cmd wheel zoom', () => {
    const onInspectDate = vi.fn()
    renderTerrain({ activity: sampleActivity(), algorithmOrder: sampleAlgorithms, onInspectDate })
    runFrames(0)
    runFrames(performance.now() + 2000)

    const stage = screen.getByRole('group', { name: /3D daily work terrain/ })
    fireEvent.focus(stage)
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 5'))
    fireEvent.keyDown(stage, { key: 'ArrowLeft' })
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 3'))
    fireEvent.keyDown(stage, { key: 'Home' })
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 1'))
    fireEvent.keyDown(stage, { key: 'End' })
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 5'))
    fireEvent.keyDown(stage, { key: 'ArrowRight' })
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 5'))
    fireEvent.keyDown(stage, { key: 'Enter' })
    expect(onInspectDate).toHaveBeenCalledWith('2026-03-05')
    fireEvent.keyDown(stage, { key: ' ' })
    expect(onInspectDate).toHaveBeenLastCalledWith(null)
    fireEvent.keyDown(stage, { key: 'x' })
    expect(onInspectDate).toHaveBeenCalledTimes(2)
    fireEvent.blur(stage)
    expect(stage).not.toHaveAccessibleName(expect.stringContaining('Focused '))

    const canvas = renderers[0].domElement
    const plain = new WheelEvent('wheel', { deltaY: 100, cancelable: true })
    canvas.dispatchEvent(plain)
    expect(plain.defaultPrevented).toBe(false)
    const zoom = new WheelEvent('wheel', { deltaY: 100, ctrlKey: true, cancelable: true })
    canvas.dispatchEvent(zoom)
    expect(zoom.defaultPrevented).toBe(true)
  })

  it('rebuilds with new theme colors and respects reduced motion', async () => {
    vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    renderTerrain({ activity: sampleActivity(), algorithmOrder: sampleAlgorithms })
    runFrames(0)
    runFrames(performance.now() + 500)
    expect(renderers).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'light' }))
    runFrames(performance.now() + 600)
    expect(renderers).toHaveLength(2)
    expect(renderers[0].disposed).toBe(true)
  })

  it('handles loading, error, empty activity, missing WebGL, and renderer failures', () => {
    const loading = renderTerrain()
    expect(screen.getByText('Mapping daily work…')).toBeInTheDocument()
    loading.unmount()

    const failed = renderTerrain({ error: 'Daily work terrain unavailable (503)' })
    expect(screen.getByRole('alert')).toHaveTextContent('Daily work terrain unavailable (503)')
    failed.unmount()

    const empty = renderTerrain({
      activity: { windowEnd: '2026-03-02', days: [{ date: '2026-03-02', segments: [] }] },
    })
    expect(screen.getByText(/No submissions yet/)).toBeInTheDocument()
    empty.unmount()

    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
    const noWebgl = renderTerrain({ activity: sampleActivity() })
    expect(screen.getByText(/needs WebGL/)).toBeInTheDocument()
    noWebgl.unmount()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(((type: string) =>
      type === '2d' ? context2d : {}) as never)

    vi.mocked(THREE.WebGLRenderer).mockImplementationOnce(() => {
      throw new Error('context lost')
    })
    renderTerrain({ activity: sampleActivity() })
    runFrames(0)
    expect(renderers).toHaveLength(0)
  })

  it('filters columns smoothly by algorithm via the sleek hologram popover without remounting WebGL', async () => {
    const onInspectDate = vi.fn()
    const onToggleAlgorithm = vi.fn()
    const onClearAlgorithms = vi.fn()
    const activity = sampleActivity()
    const { rerender } = renderTerrain({
      activity,
      algorithmOrder: sampleAlgorithms,
      selectedAlgorithms: [],
      onInspectDate,
      onToggleAlgorithm,
      onClearAlgorithms,
    })
    runFrames(0)
    runFrames(performance.now() + 2000)
    expect(renderers).toHaveLength(1)

    const columns = renderers[0].scene!.getObjectByName('daily-work-columns') as THREE.InstancedMesh
    const scaleYOf = (index: number) => {
      const matrix = new THREE.Matrix4()
      columns.getMatrixAt(index, matrix)
      return matrix.elements[5]
    }
    const unfilteredMixedHeight = scaleYOf(1) // Mar 3: 4 total (2 Heap + 2 Sliding Window)
    expect(scaleYOf(2)).toBeGreaterThan(unfilteredMixedHeight) // Mar 5: 8 unknown-slug

    // Open the sleek filter popover and select Heap.
    const trigger = screen.getByRole('button', { name: 'Filter' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    const heapOption = screen.getByRole('button', { name: /Heap\s*3/ })
    await userEvent.click(heapOption)
    expect(onToggleAlgorithm).toHaveBeenCalledWith('heap')

    // Escape closes the popover; clicking outside also closes it.
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    fireEvent.pointerDown(document.body)
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    // Re-render with Heap selected: WebGL stays mounted and columns animate smoothly.
    rerender(
      <MemoryRouter>
        <ThemeProvider>
          <DailyWorkTerrain
            activity={activity}
            algorithmOrder={sampleAlgorithms}
            selectedAlgorithms={['heap']}
            onInspectDate={onInspectDate}
            onToggleAlgorithm={onToggleAlgorithm}
            onClearAlgorithms={onClearAlgorithms}
          />
          <ThemeFlip />
        </ThemeProvider>
      </MemoryRouter>,
    )
    runFrames(performance.now() + 600)
    expect(renderers).toHaveLength(1)
    expect(scaleYOf(0)).toBeGreaterThan(0) // Mar 1: 1 Heap
    expect(scaleYOf(1)).toBeLessThan(unfilteredMixedHeight) // Mar 3 shrank from 4 → 2
    expect(scaleYOf(1)).toBeGreaterThan(scaleYOf(0))
    expect(scaleYOf(2)).toBeCloseTo(0) // Mar 5 (0 Heap) collapsed flat

    // Active chip appears inline and can remove the filter directly.
    const removeHeap = screen.getByRole('button', { name: 'Remove Heap filter' })
    await userEvent.click(removeHeap)
    expect(onToggleAlgorithm).toHaveBeenLastCalledWith('heap')

    // Hovering mixed Mar 3 reports matching vs total; dimmed Mar 5 reports 0 matching and ignores click.
    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 800, height: 600 } as DOMRect)
    columnHits = [{ instanceId: 1 }]
    fireEvent.pointerMove(canvas, { clientX: 300, clientY: 300 })
    const mixedTip = await screen.findByRole('status')
    expect(mixedTip).toHaveTextContent('2 matching (4 total)')
    expect(mixedTip).toHaveTextContent('Heap')

    // Even if a raycast reports hidden column 2, pickTile skips 0-matching columns and falls back to floor tile.
    columnHits = [{ instanceId: 2 }]
    tileHits = [{ instanceId: 4 }] // Thu Mar 5 floor tile
    fireEvent.pointerMove(canvas, { clientX: 300, clientY: 300 })
    expect(screen.getByRole('status')).toHaveTextContent('0 matching (8 total)')
    clickCanvas(canvas, 300, 300)
    expect(onInspectDate).not.toHaveBeenCalled()

    // Keyboard navigation only visits matching days (Mar 1 and Mar 3, skipping Mar 5).
    const stage = screen.getByRole('group', { name: /Filtered to Heap/ })
    fireEvent.focus(stage)
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 3'))
    fireEvent.keyDown(stage, { key: 'ArrowLeft' })
    expect(stage).toHaveAccessibleName(expect.stringContaining('Focused Mar 1'))

    // Focusing or interacting with the filter trigger does not steal stage keyboard focus; wheel stops bubbling.
    const wheel = new WheelEvent('wheel', { deltaY: 50, bubbles: true })
    const windowWheel = vi.fn()
    window.addEventListener('wheel', windowWheel)
    trigger.dispatchEvent(wheel)
    window.removeEventListener('wheel', windowWheel)
    expect(windowWheel).not.toHaveBeenCalled()

    // Multiple selected algorithms show inline Clear all + popover Clear all.
    rerender(
      <MemoryRouter>
        <ThemeProvider>
          <DailyWorkTerrain
            activity={activity}
            algorithmOrder={sampleAlgorithms}
            selectedAlgorithms={['heap', 'sliding-window']}
            onInspectDate={onInspectDate}
            onToggleAlgorithm={onToggleAlgorithm}
            onClearAlgorithms={onClearAlgorithms}
          />
          <ThemeFlip />
        </ThemeProvider>
      </MemoryRouter>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Clear algorithm filters' }))
    expect(onClearAlgorithms).toHaveBeenCalledTimes(1)

    await userEvent.click(trigger)
    const clearButtons = screen.getAllByRole('button', { name: 'Clear algorithm filters' })
    await userEvent.click(clearButtons[0])
    expect(onClearAlgorithms).toHaveBeenCalledTimes(2)
  })

  it('applies filter changes immediately under reduced motion', () => {
    vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    const activity = sampleActivity()
    const { rerender } = renderTerrain({
      activity,
      algorithmOrder: sampleAlgorithms,
      selectedAlgorithms: [],
      onToggleAlgorithm: vi.fn(),
    })
    runFrames(0)
    rerender(
      <MemoryRouter>
        <ThemeProvider>
          <DailyWorkTerrain
            activity={activity}
            algorithmOrder={sampleAlgorithms}
            selectedAlgorithms={['heap']}
            onToggleAlgorithm={vi.fn()}
          />
          <ThemeFlip />
        </ThemeProvider>
      </MemoryRouter>,
    )
    const columns = renderers[0].scene!.getObjectByName('daily-work-columns') as THREE.InstancedMesh
    const matrix = new THREE.Matrix4()
    columns.getMatrixAt(2, matrix)
    expect(matrix.elements[5]).toBeCloseTo(0)
  })

  it('opens the floating HUD inspector on column click, projects the 3D beacon and tether, and closes on Escape', async () => {
    queryClient.clear()
    mockFetch([{
      match: '/api/history/submissions',
      body: {
        date: '2026-03-03',
        algorithms: [],
        submissions: [
          {
            id: 1,
            createdAt: '2026-03-03T14:00:00Z',
            modality: 'recall',
            title: 'Sliding Window Template',
            question: 'Recall the sliding window loop.',
            choices: [],
            userAnswer: 'while right < len(s):',
            correctAnswer: 'while right < len(s):',
            successful: true,
            elapsedMs: 9000,
            algorithms: [{ slug: 'sliding-window', algorithm: 'Sliding Window' }],
            evaluation: { verdict: 'correct', score: { overall: 92 } },
            generationTrace: [],
          },
          {
            id: 2,
            createdAt: '2026-03-03T14:15:00Z',
            modality: 'mcq',
            title: 'Heap Complexity',
            question: 'Pop cost?',
            choices: [{ id: 'A', text: 'O(log n)', correct: true }],
            userAnswer: 'A. O(log n)',
            correctAnswer: 'A',
            successful: true,
            elapsedMs: 4000,
            algorithms: [{ slug: 'heap', algorithm: 'Heap' }],
            evaluation: { verdict: 'correct', score: { overall: 100 } },
            generationTrace: [],
          },
        ],
      },
    }])
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1280)
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(800)

    const onInspectDate = vi.fn()
    renderTerrain({
      activity: sampleActivity(),
      algorithmOrder: sampleAlgorithms,
      onInspectDate,
      onToggleAlgorithm: vi.fn(),
    })
    runFrames(0)
    runFrames(performance.now() + 2000)

    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 1280, height: 800 } as DOMRect)
    const stage = screen.getByRole('group', { name: /3D daily work terrain/ })
    vi.spyOn(stage, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 1280, height: 800 } as DOMRect)

    // Click column 1 (Mar 3): opens the HUD inspector and activates the 3D beacon.
    columnHits = [{ instanceId: 1 }]
    clickCanvas(canvas, 400, 300)
    expect(onInspectDate).toHaveBeenCalledWith('2026-03-03')

    const inspector = await screen.findByRole('complementary', { name: /Submission inspector for/ })
    expect(await screen.findByText('Sliding Window Template')).toBeInTheDocument()
    vi.spyOn(inspector, 'getBoundingClientRect').mockReturnValue({
      left: 820,
      top: 80,
      right: 1264,
      bottom: 760,
      width: 444,
      height: 680,
    } as DOMRect)

    // Advance camera glide + tether projection.
    runFrames(performance.now() + 800)
    const beacon = renderers[0].scene!.getObjectByName('daily-work-focus-beacon') as THREE.LineLoop
    expect(beacon.visible).toBe(true)
    const beaconTopY = beacon.position.y
    const tetherPath = stage.querySelector('.terrain-tether-line')
    expect(tetherPath?.getAttribute('d')).toMatch(/^M /)

    // Switching to submission #2 slides the 3D focus beacon down the column.
    await userEvent.click(screen.getByRole('button', { name: /#2/ }))
    for (let step = 0; step < 25; step += 1) runFrames(performance.now() + 900 + step * 16)
    expect(beacon.position.y).toBeLessThan(beaconTopY)

    // Escape closes the filter popover first when open, then closes the inspector on the next Escape.
    await userEvent.click(screen.getByRole('button', { name: 'Filter' }))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.getByRole('complementary', { name: /Submission inspector for/ })).toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('complementary', { name: /Submission inspector for/ })).toBeNull()
    runFrames(performance.now() + 2000)
    expect(beacon.visible).toBe(false)
  })

  it('splits the inspected column into equal score-coloured sections and restores it on close', async () => {
    // Accent, warning and error as pure blue, green and red, so each bucket's mix is readable.
    const style = document.documentElement.style
    style.setProperty('--hc-accent', '#0000ff')
    style.setProperty('--hc-warning', '#00ff00')
    style.setProperty('--hc-error', '#ff0000')
    style.setProperty('--hc-fg-dim', '#808080')
    style.setProperty('--hc-bg', '#000000')
    const submission = (id: number, score: number | null) => ({
      id,
      createdAt: '2026-03-03T14:00:00Z',
      modality: 'recall',
      title: `Attempt ${id}`,
      question: '',
      choices: [],
      userAnswer: '',
      correctAnswer: '',
      successful: true,
      elapsedMs: 0,
      algorithms: [{ slug: 'heap', algorithm: 'Heap' }],
      evaluation: score === null ? {} : { score: { overall: score } },
      generationTrace: [],
    })
    const fetchMock = mockFetch([{
      match: '/api/history/submissions',
      body: {
        date: '2026-03-03',
        algorithms: [],
        submissions: [submission(1, 100), submission(2, 57), submission(3, 4), submission(4, null)],
      },
    }])
    const onInspectDate = vi.fn()
    renderTerrain({ activity: sampleActivity(), algorithmOrder: sampleAlgorithms, onInspectDate })
    runFrames(0)
    runFrames(performance.now() + 2000)
    const scene = renderers[0].scene!
    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 800, height: 600 } as DOMRect)
    const columns = scene.getObjectByName('daily-work-columns') as THREE.InstancedMesh
    const scaleOf = (mesh: THREE.InstancedMesh, index: number) => {
      const matrix = new THREE.Matrix4()
      mesh.getMatrixAt(index, matrix)
      return { y: matrix.elements[13], height: matrix.elements[5] }
    }
    const wholeHeight = scaleOf(columns, 1).height
    const controlsOrigin = new THREE.Vector3()
    const fullOpacity = (columns.material as THREE.Material).opacity

    columnHits = [{ instanceId: 1 }]
    clickCanvas(canvas, 400, 300)
    expect(await screen.findByText('Attempt 1')).toBeInTheDocument()
    const sections = scene.getObjectByName('daily-work-sections') as THREE.InstancedMesh
    expect(sections.count).toBe(4)
    // The inspector and the sections share one request.
    expect(fetchMock.calls.filter(({ url }) => url.includes('/history/submissions'))).toHaveLength(1)

    // At this narrow width the drawer covers the lower part of the stage, so the column sits in the upper third.
    runFor(performance.now() + 800, 600)
    const camera = renderers[0].camera!
    camera.updateMatrixWorld(true)
    const columnMatrix = new THREE.Matrix4()
    sections.getMatrixAt(2, columnMatrix)
    expect(new THREE.Vector3().setFromMatrixPosition(columnMatrix).project(camera).y).toBeGreaterThan(0.3)

    // Four equal slices fill the column's height, the first submission on top; the whole column is hidden.
    const slices = [0, 1, 2, 3].map((index) => scaleOf(sections, index))
    const slice = wholeHeight / 4
    slices.forEach(({ y, height }, index) => {
      expect(y).toBeCloseTo(0.004 + slice * (3 - index))
      expect(height).toBeCloseTo(slices[0].height)
    })
    expect(slices[0].height).toBeLessThan(slice)
    expect(scaleOf(columns, 1).height).toBe(0)
    expect(scaleOf(columns, 0).height).toBeGreaterThan(0)

    const [perfect, middling, failed, unscored] = [0, 1, 2, 3].map((index) => {
      const color = new THREE.Color()
      sections.getColorAt(index, color)
      return color
    })
    expect([perfect.r, perfect.g]).toEqual([0, 0])
    expect(middling.b).toBeCloseTo(0) // 57 falls in the 50 bucket: pure warning.
    expect(middling.g).toBeGreaterThan(0.5)
    expect([failed.g, failed.b]).toEqual([0, 0])
    expect(unscored.r).toBeCloseTo(unscored.g)
    expect(unscored.g).toBeCloseTo(unscored.b)

    // The other columns fade, and the beacon sits inside each chosen submission's own section.
    const beacon = scene.getObjectByName('daily-work-focus-beacon') as THREE.LineLoop
    for (const [index, { y, height }] of slices.entries()) {
      await userEvent.click(screen.getByRole('button', { name: new RegExp(`#${index + 1}`) }))
      for (let step = 0; step < 40; step += 1) runFrames(performance.now() + 900 + step * 16)
      expect(beacon.position.y).toBeGreaterThan(y)
      expect(beacon.position.y).toBeLessThan(y + height)
    }
    expect((columns.material as THREE.Material).opacity).toBeLessThan(fullOpacity / 2)

    // Hovering a section outlines only that section; clicking it shows its submission and keeps the day open.
    onInspectDate.mockClear()
    columnHits = []
    sectionHits = [{ instanceId: 1, distance: 1 }]
    fireEvent.pointerMove(canvas, { clientX: 400, clientY: 300 })
    const hoverOutline = scene.getObjectByName('daily-work-hover-outline') as THREE.LineSegments
    expect(hoverOutline.position.y).toBeCloseTo(slices[1].y)
    expect(hoverOutline.scale.y).toBeCloseTo(slice)
    // Its tooltip describes that submission alone, not the day's four across two algorithms.
    const tooltip = screen.getByRole('status')
    expect(tooltip).toHaveTextContent('Tue Mar 3')
    expect(tooltip).toHaveTextContent('Score 57.0')
    expect(tooltip).toHaveTextContent('Heap')
    expect(tooltip).not.toHaveTextContent('submissions')
    expect(tooltip).not.toHaveTextContent('Sliding Window')
    sectionHits = [{ instanceId: 3, distance: 1 }]
    fireEvent.pointerMove(canvas, { clientX: 400, clientY: 300 })
    expect(screen.getByRole('status')).toHaveTextContent('Not scored')
    sectionHits = [{ instanceId: 1, distance: 1 }]
    await userEvent.click(screen.getByRole('tab', { name: 'Signals' }))
    clickCanvas(canvas, 400, 300)
    expect(await screen.findByText('Attempt 2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /#2/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('tab', { name: 'Summary' })).toHaveAttribute('aria-selected', 'true')
    expect(onInspectDate).not.toHaveBeenCalled()

    // The pills still work, and the same section can be clicked again afterwards.
    await userEvent.click(screen.getByRole('button', { name: /#4/ }))
    expect(screen.getByText('Attempt 4')).toBeInTheDocument()
    clickCanvas(canvas, 400, 300)
    expect(await screen.findByText('Attempt 2')).toBeInTheDocument()

    // Clicking the selected section again closes the day and zooms back out, whatever selected it.
    expect(onInspectDate).not.toHaveBeenCalled()
    const zoomedIn = camera.position.clone()
    clickCanvas(canvas, 400, 300)
    expect(onInspectDate).toHaveBeenCalledWith(null)
    expect(screen.queryByRole('complementary', { name: /Submission inspector for/ })).toBeNull()
    expect(screen.queryByRole('status')).toBeNull()
    expect(hoverOutline.visible).toBe(false)
    runFor(performance.now() + 1800, 600)
    expect(camera.position.distanceTo(controlsOrigin)).toBeGreaterThan(zoomedIn.distanceTo(controlsOrigin))
    expect(scene.getObjectByName('daily-work-sections')).toBeUndefined()
    expect(scaleOf(columns, 1).height).toBeCloseTo(wholeHeight)
    for (let step = 0; step < 40; step += 1) runFrames(performance.now() + 2000 + step * 16)
    expect((columns.material as THREE.Material).opacity).toBeCloseTo(fullOpacity)
    for (const name of ['accent', 'warning', 'error', 'fg-dim', 'bg']) style.removeProperty(`--hc-${name}`)
  })

  it('glides to a clicked column over half a second, starting gently and never skipping ahead', () => {
    renderTerrain({ activity: sampleActivity(), algorithmOrder: sampleAlgorithms })
    runFrames(0)
    runFrames(performance.now() + 2000)
    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 800, height: 600 } as DOMRect)
    const camera = renderers[0].camera!
    runFor(performance.now() + 2100, 800) // let the idle rotation build up momentum
    const start = camera.position.clone()
    columnHits = [{ instanceId: 1 }]
    clickCanvas(canvas, 400, 300)

    // A one-second stall after the click must not use up the animation.
    const clicked = performance.now() + 3000
    runFrames(clicked)
    expect(camera.position.distanceTo(start)).toBeCloseTo(0)
    const travelled: number[] = []
    for (let time = clicked + 10; time <= clicked + 520; time += 10) {
      runFrames(time)
      travelled.push(camera.position.distanceTo(start))
    }
    const total = travelled.at(-1)!
    expect(total).toBeGreaterThan(1)
    expect(travelled[9] / total).toBeLessThan(0.2) // 100 ms in
    expect(travelled[39] / total).toBeGreaterThan(0.8) // 400 ms in
    expect(travelled[49] / total).toBeCloseTo(1) // 500 ms in
    // None of that momentum carries on once the column is in place.
    const settled = camera.position.clone()
    runFor(clicked + 530, 500)
    expect(camera.position.distanceTo(settled)).toBeLessThan(0.001)
    const steps = travelled.map((distance, index) => distance - (travelled[index - 1] ?? 0))
    expect(Math.max(...steps) / total).toBeLessThan(0.05)
  })

  it('ignores a click on the column while it is still opening, so a double-click does not close it', () => {
    const onInspectDate = vi.fn()
    renderTerrain({ activity: sampleActivity(), algorithmOrder: sampleAlgorithms, onInspectDate })
    runFrames(0)
    runFrames(performance.now() + 2000)
    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 800, height: 600 } as DOMRect)
    columnHits = [{ instanceId: 1 }]
    clickCanvas(canvas, 400, 300)
    runFor(performance.now() + 2100, 100)
    clickCanvas(canvas, 400, 300)
    expect(onInspectDate.mock.calls).toEqual([['2026-03-03']])
    // The second press doesn't strand the camera part-way either.
    const partWay = renderers[0].camera!.position.clone()
    runFor(performance.now() + 2300, 600)
    expect(renderers[0].camera!.position.distanceTo(partWay)).toBeGreaterThan(1)
    clickCanvas(canvas, 400, 300)
    expect(onInspectDate).toHaveBeenLastCalledWith(null)
  })

  it('keeps the same scene when its owner changes the inspected day or the Competency HUD', async () => {
    mockFetch([
      { match: '/api/history/competency', body: competencyTerrain() },
      { match: '/api/history/submissions', body: { date: '2026-03-03', algorithms: [], submissions: [] } },
    ])
    const activity = sampleActivity()
    // Journey owns both values, unlike the tests that leave them to the terrain.
    function Owner() {
      const [date, setDate] = useState<string | null>(null)
      const [open, setOpen] = useState(false)
      return (
        <DailyWorkTerrain
          activity={activity}
          algorithmOrder={sampleAlgorithms}
          inspectedDate={date}
          onInspectDate={setDate}
          competencyOpen={open}
          onCompetencyOpenChange={setOpen}
          onSelectCompetencyDay={vi.fn()}
        />
      )
    }
    render(<MemoryRouter><ThemeProvider><Owner /></ThemeProvider></MemoryRouter>)
    runFrames(0)
    runFrames(performance.now() + 2000)
    const canvas = renderers[0].domElement
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 800, height: 600 } as DOMRect)
    columnHits = [{ instanceId: 1 }]
    clickCanvas(canvas, 400, 300)
    expect(await screen.findByRole('complementary', { name: /Submission inspector for/ })).toBeInTheDocument()
    runFrames(performance.now() + 2100)
    fireEvent.keyDown(document, { key: 'Escape' })
    runFrames(performance.now() + 2200)
    await userEvent.click(screen.getByRole('button', { name: /Competency/ }))
    expect(await screen.findByRole('complementary', { name: 'Competency by algorithm' })).toBeInTheDocument()
    runFrames(performance.now() + 2300)
    expect(renderers).toHaveLength(1)
    expect(renderers[0].disposed).toBe(false)
  })

  it('opens Competency HUD from the dock pill, shifts the 3D camera, and closes on Escape', async () => {
    queryClient.clear()
    mockFetch([
      { match: '/api/history/competency', body: competencyTerrain() },
      { match: '/api/history/submissions', body: { date: '2026-03-01', algorithms: [], submissions: [] } },
    ])
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1280)
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(800)

    const onSelectCompetencyDay = vi.fn()
    renderTerrain({
      activity: sampleActivity(),
      algorithmOrder: sampleAlgorithms,
      onToggleAlgorithm: vi.fn(),
      onSelectCompetencyDay,
    })
    runFrames(0)
    runFrames(performance.now() + 2000)
    const initialX = renderers[0].camera!.position.x

    const pill = screen.getByRole('button', { name: /Competency/ })
    await userEvent.click(pill)
    expect(await screen.findByRole('complementary', { name: 'Competency by algorithm' })).toBeInTheDocument()
    runFor(performance.now() + 1000, 600)
    expect(renderers[0].camera!.position.x).not.toBeCloseTo(initialX)

    // Clicking a practised day on an expanded row delegates to onSelectCompetencyDay.
    await userEvent.click(await screen.findByRole('listitem', { name: 'Heap: show details' }))
    await userEvent.click(await screen.findByRole('button', { name: /^Heap · Mar 1 · competency 80.0/ }))
    expect(onSelectCompetencyDay).toHaveBeenCalledWith('2026-03-01', 'heap')

    // Escape closes the Competency HUD and glides the camera back.
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('complementary', { name: 'Competency by algorithm' })).toBeNull()
    runFrames(performance.now() + 2000)
  })

  it('still offers the Competency pill and HUD when there are no submissions yet', async () => {
    queryClient.clear()
    mockFetch([{ match: '/api/history/competency', body: competencyTerrain() }])
    renderTerrain({
      activity: { windowEnd: '2026-03-02', days: [{ date: '2026-03-02', segments: [] }] },
      onSelectCompetencyDay: vi.fn(),
    })
    expect(screen.getByText(/No submissions yet/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Competency/ }))
    expect(await screen.findByRole('complementary', { name: 'Competency by algorithm' })).toBeInTheDocument()
  })
})
