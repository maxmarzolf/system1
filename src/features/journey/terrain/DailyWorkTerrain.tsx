import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { formatCalendarDate, formatCalendarWeekday } from '@/shared/lib/dailyWork'
import { useHistorySubmissions } from '@/api/queries'
import { useTheme } from '@/app/theme'
import type { DailyWorkActivity, DailyWorkAlgorithm } from '../activityGrid'
import CompetencyHud, { CompetencyPill } from '../competency/CompetencyHud'
import { overallScore } from '../traceFormat'
import TerrainInspector from './TerrainInspector'
import {
  TILE_PITCH,
  WEEKDAY_ROWS,
  columnHeight,
  dailyWorkTerrainLayout,
  filteredTileWork,
  practisedAlgorithms,
  scoreBucket,
  sectionAt,
  sectionFraction,
  submissionHeat,
  type DailyWorkTerrainLayout,
  type DailyWorkTile,
  type FilteredTileWork,
  type TerrainShape,
} from './terrainLayout'

type Tooltip = {
  x: number
  y: number
  date: string
  count: number
  totalCount: number
  filtered: boolean
  algorithms: string[]
  /** Set over one section of the open column: only that submission is described. */
  submission?: SectionDetail
}

type SectionDetail = { algorithms: string[]; score: number | null }

type ScreenPoint = { x: number; y: number }

/** One score per submission on the inspected day, first submission first; null when it was never scored. */
type SectionScores = readonly (number | null)[]

type TerrainController = {
  setSelectedDate: (date: string | null) => void
  setFilter: (selectedAlgorithms: readonly string[]) => void
  setInspection: (date: string | null, sliceFraction: number, scores: SectionScores | null) => void
  setDrawerOpen: (open: boolean) => void
  dispose: () => void
}

const REVEAL_MS = 1600
const REVEAL_MS_REDUCED = 400
const FILTER_MORPH_MS = 360
const FOCUS_GLIDE_MS = 500
/** The most one frame may advance a glide, so a slow frame delays the move instead of skipping part of it. */
const MAX_GLIDE_STEP_MS = 50
/** How far the other columns fade while one is split into its submissions. */
const SPLIT_FADE = 0.72
const SECTION_GAP = 0.05
const REVEAL_DOLLY = 0.3
const DRAG_CLICK_THRESHOLD_PX = 6
const WIDE_INSPECTOR_PX = 820
const WEEKDAY_TICKS: [number, string][] = [
  [1, 'Mon'],
  [3, 'Wed'],
  [5, 'Fri'],
]

const easeOutCubic = (t: number) => 1 - (1 - t) ** 3
const easeInOut = (t: number) => (1 - Math.cos(Math.PI * t)) / 2
const phase = (t: number, start: number, end: number) => Math.min(Math.max((t - start) / (end - start), 0), 1)

const cssColor = (name: string, fallback: string) => {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  try {
    return new THREE.Color(value || fallback)
  } catch {
    return new THREE.Color(fallback)
  }
}

const LABEL_FONT = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Courier New', monospace"

/** Camera-facing monospace text. */
const textSprite = (text: string, color: THREE.Color, worldHeight = 0.4, weight = 400) => {
  const fontSize = 48
  const canvas = document.createElement('canvas')
  const context = canvas.getContext('2d')!
  const font = `${weight} ${fontSize}px ${LABEL_FONT}`
  context.font = font
  const width = Math.ceil(context.measureText(text).width) + 24
  canvas.width = width
  canvas.height = fontSize + 24
  context.font = font
  context.textBaseline = 'middle'
  context.fillStyle = `#${color.getHexString()}`
  context.fillText(text, 12, canvas.height / 2)
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, transparent: true, depthWrite: false }))
  sprite.scale.set((canvas.width / canvas.height) * worldHeight, worldHeight, 1)
  return sprite
}

const webglAvailable = () => {
  try {
    const canvas = document.createElement('canvas')
    return Boolean(canvas.getContext('webgl2') ?? canvas.getContext('webgl'))
  } catch {
    return false
  }
}

function disposeScene(scene: THREE.Scene) {
  scene.traverse((object) => {
    if (object instanceof THREE.InstancedMesh) object.dispose()
    const mesh = object as THREE.Mesh
    mesh.geometry?.dispose()
    const materials = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const material of materials) {
      ;(material as THREE.MeshBasicMaterial).map?.dispose()
      material.dispose()
    }
  })
}

/** Write the 12 wireframe edges of one box standing on ``base`` into ``target`` (72 floats per box). */
function writeBoxEdges(target: Float32Array, index: number, x: number, z: number, halfWidth: number, height: number, base = 0.004) {
  const offset = index * 72
  if (height <= 0.002) {
    for (let i = 0; i < 72; i += 3) {
      target[offset + i] = x
      target[offset + i + 1] = 0
      target[offset + i + 2] = z
    }
    return
  }
  const y0 = base
  const y1 = y0 + height
  const x0 = x - halfWidth
  const x1 = x + halfWidth
  const z0 = z - halfWidth
  const z1 = z + halfWidth
  target.set(
    [
      // Bottom ring
      x0, y0, z0, x1, y0, z0,
      x1, y0, z0, x1, y0, z1,
      x1, y0, z1, x0, y0, z1,
      x0, y0, z1, x0, y0, z0,
      // Top ring
      x0, y1, z0, x1, y1, z0,
      x1, y1, z0, x1, y1, z1,
      x1, y1, z1, x0, y1, z1,
      x0, y1, z1, x0, y1, z0,
      // Vertical corners
      x0, y0, z0, x0, y1, z0,
      x1, y0, z0, x1, y1, z0,
      x1, y0, z1, x1, y1, z1,
      x0, y0, z1, x0, y1, z1,
    ],
    offset,
  )
}

/**
 * Build the 3D daily work column terrain inside ``container`` and start rendering.
 * Rectangular: weeks left-to-right (X), weekdays Sunday-to-Saturday (Z).
 * Square: consecutive days left-to-right (X), rows back-to-front (Z). Submissions always rise vertically (Y).
 */
function mountDailyWorkTerrain(
  container: HTMLDivElement,
  layout: DailyWorkTerrainLayout,
  algorithmNames: () => Map<string, string>,
  initialSelectedDate: string | null,
  initialFilter: readonly string[],
  onSelectDate: (date: string) => void,
  onSelectSection: (index: number) => void,
  sectionDetail: (index: number) => SectionDetail | undefined,
  onFocusAnchor: (point: ScreenPoint | null) => void,
  light: boolean,
  setTooltip: (tooltip: Tooltip | null) => void,
): TerrainController {
  let renderer: THREE.WebGLRenderer
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  } catch {
    return { setSelectedDate: () => {}, setFilter: () => {}, setInspection: () => {}, setDrawerOpen: () => {}, dispose: () => {} }
  }

  const accent = cssColor('--hc-accent', '#6fc3df')
  const partial = cssColor('--hc-warning', '#cca700')
  const failing = cssColor('--hc-error', '#f48771')
  const selectedColor = cssColor('--hc-fg', '#ffffff')
  const frameColor = cssColor('--hc-fg-dim', '#7c8791').multiplyScalar(light ? 0.55 : 0.45)
  const backgroundColor = cssColor('--hc-bg', '#080b11')
  const spectrumColor = (t: number) =>
    t < 0.5 ? accent.clone().lerp(partial, t / 0.5) : partial.clone().lerp(failing, (t - 0.5) / 0.5)
  const submissionColor = (count: number) => spectrumColor(submissionHeat(count))
  // The Competency HUD's scale: error at 0, warning at 50, accent at 100.
  const unscoredColor = cssColor('--hc-fg-dim', '#7c8791')
  const scoreColor = (score: number | null) => (score === null ? unscoredColor : spectrumColor(1 - scoreBucket(score) / 100))
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.setClearColor(0x000000, 0)
  renderer.domElement.className = 'signal-hologram-canvas'
  container.appendChild(renderer.domElement)

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 400)

  // Soft directional lighting separates the top and side faces of each 3D column as you orbit
  // (Three.js r155+ Lambert shading divides irradiance by π).
  scene.add(new THREE.AmbientLight(0xffffff, Math.PI * (light ? 0.78 : 0.65)))
  const keyLight = new THREE.DirectionalLight(0xffffff, Math.PI * (light ? 0.42 : 0.55))
  keyLight.position.set(16, 28, 18)
  scene.add(keyLight)
  const fillLight = new THREE.DirectionalLight(0xffffff, Math.PI * (light ? 0.2 : 0.22))
  fillLight.position.set(-18, 14, -16)
  scene.add(fillLight)

  const hologram = new THREE.Group()
  scene.add(hologram)

  // Floor calendar tiles: one square per slot across weeks × weekdays.
  const tileFrameSize = TILE_PITCH * 0.91
  const tileFillSize = tileFrameSize * 0.84
  const columnWidth = TILE_PITCH * 0.82
  const makePlane = () => new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2)
  const tileFrameMaterial = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0,
    side: THREE.DoubleSide,
    depthWrite: false,
  })
  const tileFillMaterial = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0,
    side: THREE.DoubleSide,
    depthWrite: false,
  })
  const tileFrames = new THREE.InstancedMesh(makePlane(), tileFrameMaterial, layout.tiles.length)
  const tileFills = new THREE.InstancedMesh(makePlane(), tileFillMaterial, layout.tiles.length)
  tileFrames.name = 'daily-work-tile-frames'
  tileFills.name = 'daily-work-tile-fills'
  tileFrames.renderOrder = 1
  tileFills.renderOrder = 2

  const emptyDayColor = backgroundColor.clone().lerp(accent, light ? 0.08 : 0.07)
  const dimmedDayColor = backgroundColor.clone().lerp(accent, light ? 0.16 : 0.14)
  const dimmedFrameColor = frameColor.clone().lerp(accent, 0.3)
  const outOfRangeColor = backgroundColor.clone().lerp(accent, light ? 0.03 : 0.02)
  const tintedDayColor = backgroundColor.clone().lerp(accent, light ? 0.17 : 0.15)
  const transform = new THREE.Object3D()
  for (const [index, tile] of layout.tiles.entries()) {
    transform.position.set(tile.x, 0, tile.z)
    transform.scale.set(tileFrameSize, 1, tileFrameSize)
    transform.updateMatrix()
    tileFrames.setMatrixAt(index, transform.matrix)

    transform.position.set(tile.x, 0.002, tile.z)
    transform.scale.set(tileFillSize, 1, tileFillSize)
    transform.updateMatrix()
    tileFills.setMatrixAt(index, transform.matrix)
  }
  tileFrames.instanceMatrix.needsUpdate = true
  tileFills.instanceMatrix.needsUpdate = true
  hologram.add(tileFrames, tileFills)

  // Rising 3D columns for practised days (body + crisp wireframe edges).
  const columnGroup = new THREE.Group()
  columnGroup.name = 'daily-work-column-group'
  hologram.add(columnGroup)

  const columnGeometry = new THREE.BoxGeometry(1, 1, 1)
  columnGeometry.translate(0, 0.5, 0)
  const columnOpacity = light ? 0.88 : 0.78
  const columnMaterial = new THREE.MeshLambertMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0,
    depthWrite: true,
  })
  const columnsMesh = new THREE.InstancedMesh(columnGeometry, columnMaterial, layout.columns.length)
  columnsMesh.name = 'daily-work-columns'
  columnsMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  columnGroup.add(columnsMesh)

  const edgePositions = new Float32Array(layout.columns.length * 72)
  const edgeColors = new Float32Array(layout.columns.length * 72)
  const edgeHalfWidth = columnWidth / 2 + 0.003
  const edgeGeometry = new THREE.BufferGeometry()
  const edgePositionAttribute = new THREE.BufferAttribute(edgePositions, 3)
  edgePositionAttribute.setUsage(THREE.DynamicDrawUsage)
  edgeGeometry.setAttribute('position', edgePositionAttribute)
  const edgeColorAttribute = new THREE.BufferAttribute(edgeColors, 3)
  edgeGeometry.setAttribute('color', edgeColorAttribute)
  const edgeOpacity = light ? 0.95 : 0.9
  const edgeMaterial = new THREE.LineBasicMaterial({
    vertexColors: true,
    transparent: true,
    opacity: 0,
    depthWrite: false,
  })
  const columnEdges = new THREE.LineSegments(edgeGeometry, edgeMaterial)
  columnEdges.name = 'daily-work-column-edges'
  columnGroup.add(columnEdges)

  // The inspected column, split into one equal section per submission (built in ``setSections``).
  type Sections = { tile: DailyWorkTile; scores: SectionScores; mesh: THREE.InstancedMesh; edges: THREE.LineSegments }
  let sections: Sections | null = null
  let splitFade = 0
  const sectionMaterial = new THREE.MeshLambertMaterial({ color: 0xffffff, transparent: true, opacity: light ? 0.94 : 0.9 })
  const sectionEdgeMaterial = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: edgeOpacity, depthWrite: false })

  // Horizontal scan-ring beacon locking onto the inspected submission's vertical slice.
  const beaconHalf = columnWidth * 0.62
  const beaconGeometry = new THREE.BufferGeometry()
  beaconGeometry.setAttribute(
    'position',
    new THREE.Float32BufferAttribute(
      [
        -beaconHalf, 0, -beaconHalf,
         beaconHalf, 0, -beaconHalf,
         beaconHalf, 0,  beaconHalf,
        -beaconHalf, 0,  beaconHalf,
      ],
      3,
    ),
  )
  const beaconMaterial = new THREE.LineBasicMaterial({
    color: selectedColor,
    transparent: true,
    opacity: 0.95,
    depthTest: false,
    depthWrite: false,
  })
  const focusBeacon = new THREE.LineLoop(beaconGeometry, beaconMaterial)
  focusBeacon.name = 'daily-work-focus-beacon'
  focusBeacon.renderOrder = 5
  focusBeacon.visible = false
  columnGroup.add(focusBeacon)

  // Subtle vertical peak tick at the back-left corner to anchor the height axis.
  const tickX = -layout.width / 2 - 0.55
  const tickZ = -layout.depth / 2 - 0.35
  const tickPositions = [
    tickX, 0, tickZ, tickX, layout.maxHeight, tickZ,
    tickX - 0.14, 0, tickZ, tickX + 0.14, 0, tickZ,
    tickX - 0.14, layout.maxHeight, tickZ, tickX + 0.14, layout.maxHeight, tickZ,
  ]
  const tickGeometry = new THREE.BufferGeometry()
  tickGeometry.setAttribute('position', new THREE.Float32BufferAttribute(tickPositions, 3))
  const tickMaterial = new THREE.LineBasicMaterial({ color: accent, transparent: true, opacity: 0, depthWrite: false })
  columnGroup.add(new THREE.LineSegments(tickGeometry, tickMaterial))

  // Crisp wireframe outline tracking whichever day the pointer hovers.
  const hoverBox = new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0)
  const hoverGeometry = new THREE.EdgesGeometry(hoverBox)
  hoverBox.dispose()
  const hoverMaterial = new THREE.LineBasicMaterial({
    color: selectedColor,
    transparent: true,
    opacity: 0.95,
    depthTest: false,
    depthWrite: false,
  })
  const hoverOutline = new THREE.LineSegments(hoverGeometry, hoverMaterial)
  hoverOutline.name = 'daily-work-hover-outline'
  hoverOutline.renderOrder = 4
  hoverOutline.visible = false
  hologram.add(hoverOutline)

  const tileByDate = new Map<string, DailyWorkTile>()
  for (const tile of layout.tiles) {
    if (tile.day) tileByDate.set(tile.day.date, tile)
  }

  let activeSelectedDate = initialSelectedDate
  let activeFilter: readonly string[] = initialFilter
  let tileWork: FilteredTileWork[] = layout.tiles.map((tile) => filteredTileWork(tile, activeFilter))
  const currentHeights = new Float32Array(layout.columns.length)
  const fromHeights = new Float32Array(layout.columns.length)
  const targetHeights = new Float32Array(layout.columns.length)
  let filterTransitionStart = -1

  let hoveredTile: DailyWorkTile | null = null
  let hoveredSection: number | null = null
  let revealHeight = 0.001
  const positionHoverOutline = () => {
    if (!hoveredTile) return
    const height = hoveredTile.columnIndex !== null ? currentHeights[hoveredTile.columnIndex] : 0
    if (height > 0.002 && sections?.tile === hoveredTile && hoveredSection !== null) {
      const slice = height / sections.scores.length
      hoverOutline.position.set(hoveredTile.x, 0.004 + slice * (sections.scores.length - 1 - hoveredSection), hoveredTile.z)
      hoverOutline.scale.set(columnWidth * 1.07, slice, columnWidth * 1.07)
    } else if (height > 0.002) {
      hoverOutline.position.set(hoveredTile.x, 0.004, hoveredTile.z)
      hoverOutline.scale.set(columnWidth * 1.07, height * revealHeight + 0.015, columnWidth * 1.07)
    } else {
      hoverOutline.position.set(hoveredTile.x, 0.01, hoveredTile.z)
      hoverOutline.scale.set(tileFrameSize * 1.05, 0.001, tileFrameSize * 1.05)
    }
  }
  const setHoveredTile = (tile: DailyWorkTile | null, section: number | null = null) => {
    if (hoveredTile === tile && hoveredSection === section) return
    hoveredTile = tile
    hoveredSection = section
    hoverOutline.visible = tile !== null
    positionHoverOutline()
  }

  const columnBodyColor = (count: number, selected: boolean) => {
    const base = submissionColor(count)
    const tint = backgroundColor.clone().lerp(base, (light ? 0.78 : 0.72) + 0.16 * submissionHeat(count))
    return selected ? tint.lerp(selectedColor, 0.28) : tint
  }

  const applyColors = () => {
    for (const [index, tile] of layout.tiles.entries()) {
      const work = tileWork[index]
      const fill = work.count > 0
        ? backgroundColor.clone().lerp(submissionColor(work.count), 0.34 + 0.18 * submissionHeat(work.count))
        : work.dimmed
          ? dimmedDayColor
          : !tile.day ? outOfRangeColor : tile.tinted ? tintedDayColor : emptyDayColor
      tileFills.setColorAt(index, fill)

      const frame = tile.day?.date === activeSelectedDate
        ? selectedColor
        : work.count > 0
          ? submissionColor(work.count)
          : work.dimmed
            ? dimmedFrameColor
            : tile.day ? frameColor : frameColor.clone().multiplyScalar(0.4)
      tileFrames.setColorAt(index, frame)
    }
    if (tileFills.instanceColor) tileFills.instanceColor.needsUpdate = true
    if (tileFrames.instanceColor) tileFrames.instanceColor.needsUpdate = true

    for (const [index, tile] of layout.columns.entries()) {
      const work = tileWork[tile.slot]
      const count = work.count || tile.count
      const selected = tile.day?.date === activeSelectedDate
      columnsMesh.setColorAt(index, columnBodyColor(count, selected))
      const edgeColor = selected ? selectedColor : submissionColor(count)
      const offset = index * 72
      for (let vertex = 0; vertex < 24; vertex += 1) {
        edgeColors[offset + vertex * 3] = edgeColor.r
        edgeColors[offset + vertex * 3 + 1] = edgeColor.g
        edgeColors[offset + vertex * 3 + 2] = edgeColor.b
      }
    }
    if (columnsMesh.instanceColor) columnsMesh.instanceColor.needsUpdate = true
    edgeColorAttribute.needsUpdate = true
  }

  const applySectionGeometry = () => {
    if (!sections) return
    const { tile, scores, mesh, edges } = sections
    const height = tile.columnIndex !== null ? currentHeights[tile.columnIndex] : 0
    const slice = height / scores.length
    const body = slice - Math.min(SECTION_GAP, slice * 0.12)
    const positions = edges.geometry.getAttribute('position') as THREE.BufferAttribute
    const shown = height > 0.002
    mesh.visible = shown
    edges.visible = shown
    for (let index = 0; index < scores.length; index += 1) {
      // The first submission is the top section, matching the beacon.
      const base = 0.004 + slice * (scores.length - 1 - index)
      transform.position.set(tile.x, base, tile.z)
      transform.scale.set(columnWidth, Math.max(body, 0.001), columnWidth)
      transform.updateMatrix()
      mesh.setMatrixAt(index, transform.matrix)
      writeBoxEdges(positions.array as Float32Array, index, tile.x, tile.z, edgeHalfWidth, body, base)
    }
    mesh.instanceMatrix.needsUpdate = true
    mesh.boundingSphere = null
    positions.needsUpdate = true
  }

  const applyColumnGeometry = () => {
    for (const [index, tile] of layout.columns.entries()) {
      const height = tile === sections?.tile ? 0 : currentHeights[index]
      if (height <= 0.002) {
        transform.position.set(tile.x, 0, tile.z)
        transform.scale.set(0, 0, 0)
      } else {
        transform.position.set(tile.x, 0.004, tile.z)
        transform.scale.set(columnWidth, height, columnWidth)
      }
      transform.updateMatrix()
      columnsMesh.setMatrixAt(index, transform.matrix)
      writeBoxEdges(edgePositions, index, tile.x, tile.z, edgeHalfWidth, height > 0.002 ? height + 0.003 : 0)
    }
    columnsMesh.instanceMatrix.needsUpdate = true
    columnsMesh.boundingSphere = null
    edgePositionAttribute.needsUpdate = true
    applySectionGeometry()
    positionHoverOutline()
  }

  /** Split ``tile``'s column into one section per score, or put the whole column back with ``null``. */
  const setSections = (tile: DailyWorkTile | null, scores: SectionScores | null) => {
    const next = tile && tile.columnIndex !== null && scores?.length ? { tile, scores } : null
    if (next?.tile === sections?.tile && next?.scores === sections?.scores) return
    if (sections) {
      columnGroup.remove(sections.mesh, sections.edges)
      sections.mesh.dispose()
      sections.edges.geometry.dispose()
      sections = null
      hoveredSection = null
    }
    if (next) {
      const count = next.scores.length
      const mesh = new THREE.InstancedMesh(columnGeometry, sectionMaterial, count)
      mesh.name = 'daily-work-sections'
      const edgeTints = new Float32Array(count * 72)
      for (const [index, score] of next.scores.entries()) {
        const color = scoreColor(score)
        mesh.setColorAt(index, backgroundColor.clone().lerp(color, light ? 0.88 : 0.82))
        for (let vertex = 0; vertex < 24; vertex += 1) color.toArray(edgeTints, index * 72 + vertex * 3)
      }
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(count * 72), 3))
      geometry.setAttribute('color', new THREE.BufferAttribute(edgeTints, 3))
      const edges = new THREE.LineSegments(geometry, sectionEdgeMaterial)
      edges.name = 'daily-work-section-edges'
      edges.frustumCulled = false
      // Drawn after the faded columns, which write no depth, so none of them tints a score's colour.
      mesh.renderOrder = 4
      edges.renderOrder = 4
      columnGroup.add(mesh, edges)
      sections = { ...next, mesh, edges }
    }
    applyColumnGeometry()
  }

  for (const [index, tile] of layout.columns.entries()) {
    const height = columnHeight(tileWork[tile.slot].count, layout.maxCount)
    currentHeights[index] = height
    fromHeights[index] = height
    targetHeights[index] = height
  }
  applyColumnGeometry()
  applyColors()

  // Axis labels and overview framing depend on the chosen shape (rectangular calendar vs square day grid).
  const square = layout.shape === 'square'
  const labelHeight = square ? 0.42 : THREE.MathUtils.clamp(layout.width * 0.015, 0.26, 0.62)
  const labels: THREE.Sprite[] = []
  let rowLabelWidth = 0
  if (square) {
    for (const row of layout.rowLabels) {
      const label = textSprite(row.label, accent, labelHeight)
      label.position.set(-layout.width / 2 - 0.35 - label.scale.x / 2, 0, row.z)
      // Bars along the left edge lean over the dates, so draw the dates on top.
      label.material.depthTest = false
      label.renderOrder = 6
      rowLabelWidth = Math.max(rowLabelWidth, label.scale.x)
      labels.push(label)
    }
  } else {
    for (const month of layout.months) {
      const label = textSprite(month.label, accent, labelHeight)
      label.position.set(month.x, -0.04, layout.depth / 2 + labelHeight * 1.15)
      labels.push(label)
    }
    const weekdayColor = frameColor.clone().lerp(accent, 0.55)
    for (const [row, text] of WEEKDAY_TICKS) {
      const z = (row - (WEEKDAY_ROWS - 1) / 2) * TILE_PITCH
      const label = textSprite(text, weekdayColor, labelHeight * 0.88)
      label.position.set(-layout.width / 2 - labelHeight * 1.7, 0, z)
      labels.push(label)
    }
  }
  const peakLabel = textSprite(`${layout.maxCount} peak`, accent, square ? labelHeight : labelHeight * 0.86)
  peakLabel.position.set(tickX, layout.maxHeight + labelHeight * 0.7, tickZ)
  labels.push(peakLabel)
  for (const label of labels) {
    ;(label.material as THREE.SpriteMaterial).opacity = 0
    scene.add(label)
  }

  columnGroup.scale.y = 0.001

  // Camera framing: raised and nearly head-on for the square grid, angled front-right elevation for the rectangular strip.
  const target = new THREE.Vector3(0, layout.maxHeight * 0.24, 0)
  const viewDirection = (square ? new THREE.Vector3(0.18, 0.7, 0.69) : new THREE.Vector3(0.32, 0.52, 0.79)).normalize()
  const camRight = new THREE.Vector3().crossVectors(new THREE.Vector3(0, 1, 0), viewDirection).normalize()
  const camUp = new THREE.Vector3().crossVectors(viewDirection, camRight).normalize()
  const boxHalfX = square ? layout.width / 2 + 0.35 + rowLabelWidth : layout.width / 2 + labelHeight * 2.2
  const boxHalfZ = square ? layout.depth / 2 + 0.6 : layout.depth / 2 + labelHeight * 1.9
  const verticalFit = square ? 0.92 : 0.84
  const boxMinY = -0.2
  const boxMaxY = Math.max(layout.maxHeight + labelHeight * 1.2, 1.5)
  const boxCorners = [-boxHalfX, boxHalfX].flatMap((x) =>
    [boxMinY, boxMaxY].flatMap((y) =>
      [-boxHalfZ, boxHalfZ].map((z) => new THREE.Vector3(x, y, z).sub(target)),
    ),
  )

  let userMoved = false
  let revealed = false
  let drawerOpen = false
  let inspectedTile: DailyWorkTile | null = null
  let currentSliceFraction = 1
  let targetSliceFraction = 1
  let selectedSection: number | null = null
  let overviewCamera: { position: THREE.Vector3; target: THREE.Vector3 } | null = null
  let cameraGlide: {
    fromPosition: THREE.Vector3
    toPosition: THREE.Vector3
    fromTarget: THREE.Vector3
    toTarget: THREE.Vector3
    elapsed: number
    lastFrame: number | null
  } | null = null

  const controls = new OrbitControls(camera, renderer.domElement)
  // Pressing the pointer stops the idle rotation but lets a glide finish; dragging or zooming takes over from it.
  const stopRotating = () => {
    controls.autoRotate = false
    userMoved = true
  }
  controls.target.copy(target)
  controls.enableDamping = true
  controls.minDistance = 4
  controls.maxDistance = 80
  controls.maxPolarAngle = Math.PI * 0.48
  const resumeRotation = () => !reduceMotion && !userMoved && revealed && !inspectedTile && !drawerOpen
  controls.autoRotate = false
  controls.autoRotateSpeed = 0.35
  // Keep plain wheel/trackpad scrolling for Journey section snapping; zoom only with Ctrl/Cmd or pinch.
  controls.enableZoom = false
  renderer.domElement.style.touchAction = 'pan-y'
  const offset = new THREE.Vector3()
  const onWheel = (event: WheelEvent) => {
    if (!event.ctrlKey && !event.metaKey) return
    event.preventDefault()
    stopRotating()
    cameraGlide = null
    offset.subVectors(camera.position, controls.target)
    const distance = THREE.MathUtils.clamp(offset.length() * Math.exp(event.deltaY * 0.0025), controls.minDistance, controls.maxDistance)
    camera.position.copy(controls.target).add(offset.setLength(distance))
  }
  renderer.domElement.addEventListener('wheel', onWheel, { passive: false })
  controls.addEventListener('start', stopRotating)

  let fittedDistance = 24
  let dolly = reduceMotion ? 0 : REVEAL_DOLLY
  const placeCamera = () => {
    camera.position.copy(target).addScaledVector(viewDirection, fittedDistance * (1 + dolly))
    camera.lookAt(target)
  }
  const resize = () => {
    const { clientWidth, clientHeight } = container
    if (!clientWidth || !clientHeight) return
    renderer.setSize(clientWidth, clientHeight, false)
    camera.aspect = clientWidth / clientHeight
    camera.updateProjectionMatrix()
    const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))
    const tanH = tanV * camera.aspect
    let distance = 8
    for (const corner of boxCorners) {
      const rx = Math.abs(corner.dot(camRight))
      const ry = Math.abs(corner.dot(camUp))
      const rz = corner.dot(viewDirection)
      distance = Math.max(distance, rz + rx / (0.88 * tanH), rz + ry / (verticalFit * tanV))
    }
    fittedDistance = distance
    controls.maxDistance = Math.max(fittedDistance * 2.2, 60)
    if (!userMoved && !inspectedTile && !drawerOpen && !cameraGlide) placeCamera()
  }
  resize()
  const resizeObserver = new ResizeObserver(resize)
  resizeObserver.observe(container)

  const setSelectedDate = (date: string | null) => {
    activeSelectedDate = date
    applyColors()
  }

  const setFilter = (nextFilter: readonly string[]) => {
    activeFilter = nextFilter
    tileWork = layout.tiles.map((tile) => filteredTileWork(tile, activeFilter))
    for (const [index, tile] of layout.columns.entries()) {
      fromHeights[index] = currentHeights[index]
      targetHeights[index] = columnHeight(tileWork[tile.slot].count, layout.maxCount)
    }
    applyColors()
    if (reduceMotion) {
      currentHeights.set(targetHeights)
      filterTransitionStart = -1
      applyColumnGeometry()
    } else {
      filterTransitionStart = performance.now()
    }
  }

  const startCameraGlide = (toPosition: THREE.Vector3, toTarget: THREE.Vector3) => {
    if (reduceMotion) {
      cameraGlide = null
      camera.position.copy(toPosition)
      controls.target.copy(toTarget)
      camera.lookAt(toTarget)
      return
    }
    // Spend the controls' leftover momentum now, or it would drift the camera once the glide ends.
    const from = camera.position.clone()
    const { autoRotate } = controls
    controls.autoRotate = false
    controls.enableDamping = false
    controls.update()
    controls.enableDamping = true
    controls.autoRotate = autoRotate
    camera.position.copy(from)
    camera.lookAt(controls.target)
    cameraGlide = {
      fromPosition: camera.position.clone(),
      toPosition,
      fromTarget: controls.target.clone(),
      toTarget,
      elapsed: 0,
      lastFrame: null,
    }
  }

  const setDrawerOpen = (open: boolean) => {
    if (drawerOpen === open) return
    drawerOpen = open
    if (inspectedTile) return
    if (open) {
      if (!overviewCamera) {
        overviewCamera = { position: camera.position.clone(), target: controls.target.clone() }
      }
      controls.autoRotate = false
      const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))
      const shiftedDistance = fittedDistance * 1.12
      const shift = container.clientWidth >= WIDE_INSPECTOR_PX ? 0.24 * shiftedDistance * tanV * camera.aspect : 0
      const toTarget = target.clone().addScaledVector(camRight, shift)
      const toPosition = toTarget.clone().addScaledVector(viewDirection, shiftedDistance)
      startCameraGlide(toPosition, toTarget)
    } else {
      if (overviewCamera) {
        startCameraGlide(overviewCamera.position, overviewCamera.target)
        overviewCamera = null
      }
      controls.autoRotate = resumeRotation()
    }
  }

  const setInspection = (date: string | null, sliceFraction: number, scores: SectionScores | null) => {
    const nextTile = date ? tileByDate.get(date) ?? null : null
    setSections(nextTile, scores)
    selectedSection = scores?.length ? sectionAt(sliceFraction, scores.length) : null
    targetSliceFraction = scores?.length ? sectionFraction(sliceFraction, scores.length) : sliceFraction
    if (reduceMotion || nextTile !== inspectedTile) currentSliceFraction = targetSliceFraction

    if (nextTile === inspectedTile) return
    const previousTile = inspectedTile
    inspectedTile = nextTile

    if (nextTile) {
      if (!previousTile && !overviewCamera) {
        overviewCamera = { position: camera.position.clone(), target: controls.target.clone() }
      }
      controls.autoRotate = false
      const h = nextTile.columnIndex !== null ? targetHeights[nextTile.columnIndex] : 0
      const columnMid = new THREE.Vector3(nextTile.x, Math.max(h * 0.48, 0.35), nextTile.z)
      const focusDistance = THREE.MathUtils.clamp(Math.max(h * 3.1, 11), 10, Math.max(fittedDistance * 0.72, 11))
      const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))
      // Shift target right of the column on wide screens so the column sits cleanly beside the HUD drawer.
      // On narrow ones the drawer docks at the bottom, so aim below the column to lift it above the drawer.
      const toTarget = container.clientWidth >= WIDE_INSPECTOR_PX
        ? columnMid.clone().addScaledVector(camRight, 0.25 * focusDistance * tanV * camera.aspect)
        : columnMid.clone().addScaledVector(camUp, -0.58 * focusDistance * tanV)
      const toPosition = toTarget.clone().addScaledVector(viewDirection, focusDistance)
      startCameraGlide(toPosition, toTarget)
    } else {
      focusBeacon.visible = false
      onFocusAnchor(null)
      if (!drawerOpen && overviewCamera) {
        startCameraGlide(overviewCamera.position, overviewCamera.target)
        overviewCamera = null
      }
      controls.autoRotate = resumeRotation()
    }
  }

  // Hover and click raycasting: check visible 3D columns first, then fall back to the floor tiles.
  const raycaster = new THREE.Raycaster()
  const pointer = new THREE.Vector2()
  const pick = (event: PointerEvent | MouseEvent): { tile: DailyWorkTile; section: number | null } | null => {
    const rect = renderer.domElement.getBoundingClientRect()
    pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1)
    raycaster.setFromCamera(pointer, camera)
    const sectionHit = sections?.mesh.visible ? raycaster.intersectObject(sections.mesh)[0] : undefined
    for (const hit of raycaster.intersectObject(columnsMesh)) {
      if (hit.instanceId === undefined) continue
      if (sectionHit && sectionHit.distance < hit.distance) break
      const tile = layout.columns[hit.instanceId]
      if (tile && tileWork[tile.slot].count > 0) return { tile, section: null }
    }
    if (sections && sectionHit) return { tile: sections.tile, section: sectionHit.instanceId ?? null }
    const tileHit = raycaster.intersectObject(tileFills)[0]
    const tile = tileHit?.instanceId !== undefined ? layout.tiles[tileHit.instanceId] : undefined
    return tile ? { tile, section: null } : null
  }

  let dragOrigin: { x: number; y: number } | null = null
  const onPointerDown = (event: PointerEvent) => {
    dragOrigin = { x: event.clientX, y: event.clientY }
  }
  const dragged = (event: MouseEvent) =>
    dragOrigin !== null && Math.hypot(event.clientX - dragOrigin.x, event.clientY - dragOrigin.y) >= DRAG_CLICK_THRESHOLD_PX
  const onPointerMove = (event: PointerEvent) => {
    if (event.buttons && dragged(event)) cameraGlide = null
    const picked = pick(event)
    const day = picked?.tile.day
    if (picked && day) {
      const { tile, section } = picked
      const work = tileWork[tile.slot]
      controls.autoRotate = false
      setHoveredTile(tile, section)
      renderer.domElement.style.cursor = work.count > 0 ? 'pointer' : ''
      const names = algorithmNames()
      const slugs = work.count > 0 ? work.slugs : tile.slugs
      setTooltip({
        x: event.clientX,
        y: event.clientY,
        date: day.date,
        count: work.count,
        totalCount: tile.count,
        filtered: activeFilter.length > 0,
        algorithms: slugs.map((slug) => names.get(slug) ?? slug),
        submission: section !== null ? sectionDetail(section) : undefined,
      })
      return
    }
    setHoveredTile(null)
    setTooltip(null)
    renderer.domElement.style.cursor = ''
    controls.autoRotate = resumeRotation()
  }
  const onPointerLeave = () => {
    setHoveredTile(null)
    setTooltip(null)
    renderer.domElement.style.cursor = ''
    controls.autoRotate = resumeRotation()
  }
  const onCanvasClick = (event: MouseEvent) => {
    if (dragged(event)) return
    const picked = pick(event)
    const day = picked?.tile.day
    if (!picked || !day) return
    const { tile, section } = picked
    // The second click of a double-click lands while the column is still opening: don't close it again.
    const opening = tile === inspectedTile && cameraGlide !== null
    if (section !== null && section !== selectedSection) {
      onSelectSection(section)
    } else if (opening) {
      return
    } else if (tileWork[tile.slot].count > 0) {
      setTooltip(null)
      // The camera is about to move this column out from under the pointer.
      setHoveredTile(null)
      onSelectDate(day.date)
    }
  }
  renderer.domElement.addEventListener('pointerdown', onPointerDown)
  renderer.domElement.addEventListener('pointermove', onPointerMove)
  renderer.domElement.addEventListener('pointerleave', onPointerLeave)
  renderer.domElement.addEventListener('click', onCanvasClick)

  let visible = true
  const visibilityObserver = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting
  })
  visibilityObserver.observe(container)

  const anchorWorld = new THREE.Vector3()
  let lastAnchorSent = false
  const updateFocusProjection = (now: number) => {
    if (!inspectedTile) {
      focusBeacon.visible = false
      if (lastAnchorSent) {
        lastAnchorSent = false
        onFocusAnchor(null)
      }
      return
    }
    if (!reduceMotion) {
      currentSliceFraction += (targetSliceFraction - currentSliceFraction) * 0.22
    } else {
      currentSliceFraction = targetSliceFraction
    }
    const h = inspectedTile.columnIndex !== null ? currentHeights[inspectedTile.columnIndex] : 0
    const activeColumn = h > 0.002
    focusBeacon.visible = activeColumn
    if (activeColumn) {
      const localY = 0.004 + h * currentSliceFraction
      focusBeacon.position.set(inspectedTile.x, localY, inspectedTile.z)
      const pulse = reduceMotion ? 1 : 1 + 0.04 * Math.sin(now * 0.005)
      focusBeacon.scale.set(pulse, 1, pulse)
    }
    const worldY = activeColumn ? 0.004 + h * revealHeight * currentSliceFraction : 0.04
    anchorWorld.set(inspectedTile.x, worldY, inspectedTile.z).project(camera)
    if (anchorWorld.z < -1 || anchorWorld.z > 1) {
      if (lastAnchorSent) {
        lastAnchorSent = false
        onFocusAnchor(null)
      }
      return
    }
    lastAnchorSent = true
    onFocusAnchor({
      x: (anchorWorld.x * 0.5 + 0.5) * container.clientWidth,
      y: (-anchorWorld.y * 0.5 + 0.5) * container.clientHeight,
    })
  }

  let frame = 0
  renderer.compile(scene, camera)
  let columnFade = 0
  let labelStrength = 0
  const revealMs = reduceMotion ? REVEAL_MS_REDUCED : REVEAL_MS
  let revealStart = -1
  const reveal = (now: number) => {
    if (revealStart < 0) revealStart = now
    const t = Math.min((now - revealStart) / revealMs, 1)
    const fade = reduceMotion ? t : easeOutCubic(phase(t, 0, 0.45))
    const labelFade = reduceMotion ? t : easeOutCubic(phase(t, 0.35, 0.9))
    revealHeight = reduceMotion ? 1 : Math.max(easeOutCubic(phase(t, 0.1, 0.88)), 0.001)
    columnGroup.scale.y = revealHeight
    tileFrameMaterial.opacity = 0.65 * fade
    tileFillMaterial.opacity = 0.95 * fade
    columnFade = fade
    tickMaterial.opacity = 0.45 * labelFade
    labelStrength = labelFade
    positionHoverOutline()
    if (!userMoved && !inspectedTile && !drawerOpen && !cameraGlide) {
      dolly = reduceMotion ? 0 : REVEAL_DOLLY * (1 - easeOutCubic(t))
      placeCamera()
    }
    if (t >= 1) {
      revealed = true
      controls.autoRotate = resumeRotation()
    }
  }
  const stepSplitFade = () => {
    const target = sections ? 1 : 0
    splitFade = reduceMotion || Math.abs(target - splitFade) < 0.01 ? target : splitFade + (target - splitFade) * 0.16
    const strength = columnFade * (1 - SPLIT_FADE * splitFade)
    columnMaterial.opacity = columnOpacity * strength
    edgeMaterial.opacity = edgeOpacity * strength
    // Faded columns stop hiding what is behind them, so they draw over the floor instead of under it.
    columnMaterial.depthWrite = splitFade === 0
    columnsMesh.renderOrder = splitFade === 0 ? 0 : 3
    columnEdges.renderOrder = columnsMesh.renderOrder
    for (const label of labels) label.material.opacity = labelStrength * (1 - SPLIT_FADE * splitFade)
  }
  const stepFilterMorph = (now: number) => {
    if (filterTransitionStart < 0) return
    const t = Math.min(Math.max((now - filterTransitionStart) / FILTER_MORPH_MS, 0), 1)
    const eased = easeOutCubic(t)
    for (let i = 0; i < currentHeights.length; i += 1) {
      currentHeights[i] = fromHeights[i] + (targetHeights[i] - fromHeights[i]) * eased
    }
    applyColumnGeometry()
    if (t >= 1) filterTransitionStart = -1
  }
  const stepCameraGlide = (now: number) => {
    if (!cameraGlide) return
    const { fromPosition, toPosition, fromTarget, toTarget, lastFrame } = cameraGlide
    if (lastFrame !== null) cameraGlide.elapsed += THREE.MathUtils.clamp(now - lastFrame, 0, MAX_GLIDE_STEP_MS)
    cameraGlide.lastFrame = now
    const t = Math.min(cameraGlide.elapsed / FOCUS_GLIDE_MS, 1)
    const eased = easeInOut(t)
    // Pan the target while swinging and zooming around it, so the zoom stays even along the way.
    const fromOffset = fromPosition.clone().sub(fromTarget)
    const toOffset = toPosition.clone().sub(toTarget)
    const distance = fromOffset.length() * (toOffset.length() / fromOffset.length()) ** eased
    controls.target.lerpVectors(fromTarget, toTarget, eased)
    camera.position
      .copy(fromOffset.normalize().lerp(toOffset.normalize(), eased).setLength(distance))
      .add(controls.target)
    camera.lookAt(controls.target)
    if (t >= 1) cameraGlide = null
  }
  const animate = (now: number = performance.now()) => {
    frame = requestAnimationFrame(animate)
    if (!visible) return
    if (!revealed) reveal(now)
    stepSplitFade()
    stepFilterMorph(now)
    stepCameraGlide(now)
    if (!cameraGlide) controls.update()
    camera.updateMatrixWorld()
    updateFocusProjection(now)
    renderer.render(scene, camera)
  }
  animate()

  const dispose = () => {
    cancelAnimationFrame(frame)
    resizeObserver.disconnect()
    visibilityObserver.disconnect()
    renderer.domElement.removeEventListener('pointerdown', onPointerDown)
    renderer.domElement.removeEventListener('pointermove', onPointerMove)
    renderer.domElement.removeEventListener('pointerleave', onPointerLeave)
    renderer.domElement.removeEventListener('click', onCanvasClick)
    controls.removeEventListener('start', stopRotating)
    renderer.domElement.removeEventListener('wheel', onWheel)
    controls.dispose()
    disposeScene(scene)
    sectionMaterial.dispose()
    sectionEdgeMaterial.dispose()
    renderer.dispose()
    renderer.domElement.remove()
    onFocusAnchor(null)
    setTooltip(null)
  }
  return { setSelectedDate, setFilter, setInspection, setDrawerOpen, dispose }
}

/** Hover card for a day: placed beside the pointer, flipped and clamped to stay inside the window. */
function DayTooltip({ tooltip }: { tooltip: Tooltip }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const card = ref.current
    if (!card) return
    const gap = 12
    const margin = 8
    const { width, height } = card.getBoundingClientRect()
    const viewportWidth = document.documentElement.clientWidth
    const viewportHeight = document.documentElement.clientHeight
    let left = tooltip.x + gap
    if (left + width > viewportWidth - margin) left = tooltip.x - gap - width
    let top = tooltip.y - gap - height
    if (top < margin) top = tooltip.y + gap
    card.style.left = `${Math.min(Math.max(left, margin), Math.max(viewportWidth - width - margin, margin))}px`
    card.style.top = `${Math.min(Math.max(top, margin), Math.max(viewportHeight - height - margin, margin))}px`
  }, [tooltip])
  const { submission } = tooltip
  const algorithms = submission?.algorithms ?? tooltip.algorithms
  const dayLine = tooltip.filtered && tooltip.count !== tooltip.totalCount
    ? `${tooltip.count} matching (${tooltip.totalCount} total)`
    : tooltip.count
      ? `${tooltip.count} submission${tooltip.count === 1 ? '' : 's'}`
      : 'No submissions'
  return (
    <div ref={ref} className="signal-hologram-tooltip" role="status">
      <strong>{formatCalendarWeekday(tooltip.date)} {formatCalendarDate(tooltip.date)}</strong>
      <span>{submission ? (submission.score === null ? 'Not scored' : `Score ${submission.score.toFixed(1)}`) : dayLine}</span>
      {algorithms.length ? (
        <span className="signal-hologram-tooltip-title">{algorithms.join(', ')}</span>
      ) : null}
    </div>
  )
}

export default function DailyWorkTerrain({
  activity,
  algorithmOrder = [],
  shape = 'rectangular',
  inspectedDate: controlledDate,
  onInspectDate,
  selectedAlgorithms = [],
  onToggleAlgorithm,
  onClearAlgorithms,
  competencyOpen: controlledCompetencyOpen,
  onCompetencyOpenChange,
  onSelectCompetencyDay,
  error = '',
}: {
  activity?: DailyWorkActivity
  algorithmOrder?: DailyWorkAlgorithm[]
  shape?: TerrainShape
  inspectedDate?: string | null
  onInspectDate?: (date: string | null) => void
  selectedAlgorithms?: string[]
  onToggleAlgorithm?: (slug: string) => void
  onClearAlgorithms?: () => void
  competencyOpen?: boolean
  onCompetencyOpenChange?: (open: boolean) => void
  onSelectCompetencyDay?: (date: string, slug: string) => void
  error?: string
}) {
  const { theme } = useTheme()
  const containerRef = useRef<HTMLDivElement>(null)
  const sectionRef = useRef<HTMLElement>(null)
  const filterRef = useRef<HTMLDivElement>(null)
  const inspectorRef = useRef<HTMLElement>(null)
  const tetherSvgRef = useRef<SVGSVGElement>(null)
  const tetherPathRef = useRef<SVGPathElement>(null)
  const tetherNodeRef = useRef<SVGCircleElement>(null)
  const tetherRingRef = useRef<SVGCircleElement>(null)
  const tetherDockRef = useRef<SVGCircleElement>(null)
  const controllerRef = useRef<TerrainController | null>(null)
  const onInspectDateRef = useRef(onInspectDate)
  const onCompetencyOpenChangeRef = useRef(onCompetencyOpenChange)
  const selectedAlgorithmsRef = useRef(selectedAlgorithms)
  const [uncontrolledDate, setUncontrolledDate] = useState<string | null>(null)
  const inspectedDate = controlledDate !== undefined ? controlledDate : uncontrolledDate
  const inspectedDateRef = useRef<string | null>(inspectedDate)
  const [uncontrolledCompetencyOpen, setUncontrolledCompetencyOpen] = useState(false)
  const competencyOpen = controlledCompetencyOpen !== undefined ? controlledCompetencyOpen : uncontrolledCompetencyOpen
  const competencyOpenRef = useRef(competencyOpen)
  const sliceFractionRef = useRef(1)
  // The inspector's own query (same key, so one request): each submission's score colours its section.
  const daySubmissions = useHistorySubmissions(inspectedDate, inspectedDate ? selectedAlgorithms : []).data
  const sectionScores = useMemo(
    // While another day loads, the query still holds the last one.
    () => (inspectedDate && daySubmissions?.date === inspectedDate
      ? daySubmissions.submissions.map((submission) => overallScore(submission.evaluation as Record<string, unknown>))
      : null),
    [daySubmissions, inspectedDate],
  )
  const sectionScoresRef = useRef(sectionScores)
  const daySubmissionsRef = useRef(daySubmissions)
  // A clicked section's submission. A new object each time, so the inspector sees a repeat click too.
  const [sectionPick, setSectionPick] = useState<{ id: number } | null>(null)
  const algorithmNames = useMemo(
    () => new Map(algorithmOrder.map((algorithm) => [algorithm.slug, algorithm.algorithm])),
    [algorithmOrder],
  )
  const algorithmNamesRef = useRef(algorithmNames)
  const layout = useMemo(() => (activity ? dailyWorkTerrainLayout(activity, shape) : null), [activity, shape])
  const filterOptions = useMemo(
    () => (layout ? practisedAlgorithms(layout, algorithmOrder, selectedAlgorithms) : []),
    [layout, algorithmOrder, selectedAlgorithms],
  )
  const [filterOpen, setFilterOpen] = useState(false)
  const [sliceFraction, setSliceFraction] = useState(1)
  const [keyboardDate, setKeyboardDate] = useState<string | null>(null)
  const [tooltip, setTooltip] = useState<Tooltip | null>(null)
  const [webgl] = useState(webglAvailable)

  useEffect(() => { onInspectDateRef.current = onInspectDate }, [onInspectDate])
  useEffect(() => { onCompetencyOpenChangeRef.current = onCompetencyOpenChange }, [onCompetencyOpenChange])
  useEffect(() => { algorithmNamesRef.current = algorithmNames }, [algorithmNames])

  // Direct DOM update of the holographic 3D-to-2D SVG tether (zero React re-renders per frame).
  const updateTether = useCallback((anchor: ScreenPoint | null) => {
    const svg = tetherSvgRef.current
    const path = tetherPathRef.current
    const node = tetherNodeRef.current
    const ring = tetherRingRef.current
    const dock = tetherDockRef.current
    const stage = containerRef.current
    const panel = inspectorRef.current
    if (!svg || !path || !node || !ring || !dock) return
    if (!anchor || !stage || !panel || stage.clientWidth < WIDE_INSPECTOR_PX) {
      svg.style.opacity = '0'
      return
    }
    const stageRect = stage.getBoundingClientRect()
    const panelRect = panel.getBoundingClientRect()
    const dockX = panelRect.left - stageRect.left
    const panelTop = panelRect.top - stageRect.top
    const panelBottom = panelRect.bottom - stageRect.top
    if (
      panelRect.width <= 0
      || anchor.x < 12
      || anchor.y < 12
      || anchor.y > stage.clientHeight - 12
      || anchor.x >= dockX - 24
    ) {
      svg.style.opacity = '0'
      return
    }
    const dockY = Math.min(Math.max(anchor.y, panelTop + 36), Math.max(panelBottom - 36, panelTop + 36))
    const dy = dockY - anchor.y
    const elbowDx = Math.min(Math.abs(dy), Math.max((dockX - anchor.x) * 0.45, 0))
    const elbowX = anchor.x + elbowDx
    const elbowY = anchor.y + Math.sign(dy) * elbowDx
    path.setAttribute('d', `M ${anchor.x.toFixed(1)} ${anchor.y.toFixed(1)} L ${elbowX.toFixed(1)} ${elbowY.toFixed(1)} L ${dockX.toFixed(1)} ${dockY.toFixed(1)}`)
    node.setAttribute('cx', anchor.x.toFixed(1))
    node.setAttribute('cy', anchor.y.toFixed(1))
    ring.setAttribute('cx', anchor.x.toFixed(1))
    ring.setAttribute('cy', anchor.y.toFixed(1))
    dock.setAttribute('cx', dockX.toFixed(1))
    dock.setAttribute('cy', dockY.toFixed(1))
    svg.style.opacity = '1'
  }, [])

  // These callbacks reach the effect that builds the scene, so they may depend only on who owns each
  // value. Depending on the value itself rebuilt the whole scene on every click.
  const ownsDate = controlledDate === undefined
  const ownsCompetencyOpen = controlledCompetencyOpen === undefined
  const setCompetencyOpen = useCallback(
    (next: boolean) => {
      if (ownsCompetencyOpen) setUncontrolledCompetencyOpen(next)
      onCompetencyOpenChangeRef.current?.(next)
    },
    [ownsCompetencyOpen],
  )

  const setInspectedDate = useCallback(
    (next: string | null) => {
      if (next) setCompetencyOpen(false)
      if (ownsDate) setUncontrolledDate(next)
      onInspectDateRef.current?.(next)
    },
    [ownsDate, setCompetencyOpen],
  )

  const toggleCompetency = useCallback(() => {
    const next = !competencyOpenRef.current
    if (next && inspectedDateRef.current) setInspectedDate(null)
    setCompetencyOpen(next)
  }, [setCompetencyOpen, setInspectedDate])

  const inspectDay = useCallback(
    (date: string) => {
      setInspectedDate(inspectedDateRef.current === date ? null : date)
    },
    [setInspectedDate],
  )

  const selectSection = useCallback((index: number) => {
    const submission = daySubmissionsRef.current?.submissions[index]
    if (submission) setSectionPick({ id: submission.id })
  }, [])

  const sectionDetail = useCallback((index: number): SectionDetail | undefined => {
    const submission = daySubmissionsRef.current?.submissions[index]
    return submission && {
      algorithms: submission.algorithms.map((item) => item.algorithm),
      score: overallScore(submission.evaluation as Record<string, unknown>),
    }
  }, [])

  const handleSliceChange = useCallback((fraction: number) => {
    setSliceFraction(fraction)
  }, [])

  useEffect(() => {
    const container = containerRef.current
    if (!container || !layout?.activeDays || !webgl) return
    // Wait a frame: the theme's CSS variables update in an effect that runs after this one.
    const frame = requestAnimationFrame(() => {
      const controller = mountDailyWorkTerrain(
        container,
        layout,
        () => algorithmNamesRef.current,
        inspectedDateRef.current,
        selectedAlgorithmsRef.current,
        inspectDay,
        selectSection,
        sectionDetail,
        updateTether,
        theme === 'light-high-contrast',
        setTooltip,
      )
      controllerRef.current = controller
      if (inspectedDateRef.current) {
        controller.setInspection(inspectedDateRef.current, sliceFractionRef.current, sectionScoresRef.current)
      } else if (competencyOpenRef.current) {
        controller.setDrawerOpen(true)
      }
    })
    return () => {
      cancelAnimationFrame(frame)
      controllerRef.current?.dispose()
      controllerRef.current = null
    }
  }, [layout, theme, webgl, inspectDay, selectSection, sectionDetail, updateTether])

  useEffect(() => {
    selectedAlgorithmsRef.current = selectedAlgorithms
    controllerRef.current?.setFilter(selectedAlgorithms)
  }, [selectedAlgorithms])

  useEffect(() => {
    competencyOpenRef.current = competencyOpen
    controllerRef.current?.setDrawerOpen(competencyOpen)
  }, [competencyOpen])

  useEffect(() => {
    inspectedDateRef.current = inspectedDate
    sliceFractionRef.current = sliceFraction
    sectionScoresRef.current = sectionScores
    daySubmissionsRef.current = daySubmissions
    controllerRef.current?.setSelectedDate(inspectedDate)
    controllerRef.current?.setInspection(inspectedDate, sliceFraction, sectionScores)
    if (!inspectedDate) updateTether(null)
  }, [inspectedDate, sliceFraction, sectionScores, daySubmissions, updateTether])

  // Escape closes the filter popover first, then whichever HUD drawer is open.
  useEffect(() => {
    if (!filterOpen && !inspectedDate && !competencyOpen) return
    const onDocumentPointerDown = (event: PointerEvent) => {
      if (filterOpen && filterRef.current && !filterRef.current.contains(event.target as Node)) setFilterOpen(false)
    }
    const onDocumentKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (filterOpen) setFilterOpen(false)
      else if (competencyOpen) setCompetencyOpen(false)
      else setInspectedDate(null)
    }
    document.addEventListener('pointerdown', onDocumentPointerDown)
    document.addEventListener('keydown', onDocumentKeyDown)
    return () => {
      document.removeEventListener('pointerdown', onDocumentPointerDown)
      document.removeEventListener('keydown', onDocumentKeyDown)
    }
  }, [filterOpen, inspectedDate, competencyOpen, setCompetencyOpen, setInspectedDate])

  // Stretch the stage to the whole browser window: from the window's top and left edges,
  // as wide and as tall as the window.
  useLayoutEffect(() => {
    const section = sectionRef.current
    const stage = containerRef.current
    if (!section || !stage) return
    const place = () => {
      const rect = section.getBoundingClientRect()
      const pageTop = rect.top + window.scrollY
      const viewportWidth = document.documentElement.clientWidth
      const viewportHeight = window.innerHeight
      stage.style.top = `${-pageTop}px`
      stage.style.left = `${-rect.left}px`
      stage.style.width = `${viewportWidth}px`
      stage.style.height = `${viewportHeight}px`
      section.style.minHeight = `${Math.floor(viewportHeight - pageTop)}px`
    }
    place()
    const observer = new ResizeObserver(place)
    observer.observe(document.documentElement)
    window.addEventListener('resize', place)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', place)
      section.style.minHeight = ''
    }
  }, [layout, webgl])

  const filteredSummary = useMemo(() => {
    if (!layout) return { dates: [] as string[], submissions: 0 }
    if (!selectedAlgorithms.length) {
      return { dates: layout.columns.map((tile) => tile.day!.date), submissions: layout.totalSubmissions }
    }
    const dates: string[] = []
    let submissions = 0
    for (const tile of layout.columns) {
      const work = filteredTileWork(tile, selectedAlgorithms)
      if (work.count > 0) {
        dates.push(tile.day!.date)
        submissions += work.count
      }
    }
    return { dates, submissions }
  }, [layout, selectedAlgorithms])

  const activeDates = filteredSummary.dates
  const currentKeyboardDate = () =>
    (keyboardDate && activeDates.includes(keyboardDate) ? keyboardDate : null)
    ?? (inspectedDate && activeDates.includes(inspectedDate) ? inspectedDate : activeDates.at(-1))
    ?? null
  const focusDay = (date: string | null) => {
    setKeyboardDate(date)
    controllerRef.current?.setSelectedDate(date)
  }
  const onStageKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.target !== containerRef.current || !activeDates.length) return
    const current = currentKeyboardDate()
    const index = Math.max(activeDates.indexOf(current ?? ''), 0)
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (current) inspectDay(current)
      return
    }
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? activeDates.length - 1
      : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? Math.max(index - 1, 0)
      : event.key === 'ArrowRight' || event.key === 'ArrowDown' ? Math.min(index + 1, activeDates.length - 1)
      : null
    if (next === null) return
    event.preventDefault()
    focusDay(activeDates[next])
  }

  const activeDays = layout?.activeDays ?? 0
  const displayedDays = activeDates.length
  const displayedSubmissions = filteredSummary.submissions
  const showFilter = Boolean(onToggleAlgorithm && filterOptions.length)
  const showCompetency = Boolean(onSelectCompetencyDay)
  const showDock = showFilter || showCompetency

  const renderCompetencyDrawer = () =>
    showCompetency && competencyOpen && !inspectedDate ? (
      <CompetencyHud
        onSelect={(date, slug) => onSelectCompetencyDay?.(date, slug)}
        onClose={() => setCompetencyOpen(false)}
        selectedAlgorithms={selectedAlgorithms}
        onToggleAlgorithm={onToggleAlgorithm}
      />
    ) : null

  return (
    <section ref={sectionRef} className="signal-hologram" aria-label="Daily work terrain">
      {error ? <p className="coach-error" role="alert">{error}</p> : null}
      {!activity && !error ? <p className="section-meta signal-hologram-loading">Mapping daily work…</p> : null}
      {activity && !activeDays ? (
        <p className="section-meta">No submissions yet. Answer a few questions to shape the terrain.</p>
      ) : null}
      {activeDays && !webgl ? (
        <p className="section-meta">The 3D view needs WebGL, which this browser has turned off.</p>
      ) : null}
      {!(activeDays && webgl) && showCompetency ? (
        <>
          {renderCompetencyDrawer()}
          <div className="terrain-filter terrain-filter-standalone">
            <div className="terrain-filter-bar">
              <CompetencyPill open={competencyOpen} onToggle={toggleCompetency} />
            </div>
          </div>
        </>
      ) : null}
      {activeDays && webgl ? (
        <div
          ref={containerRef}
          className="signal-hologram-stage"
          role="group"
          tabIndex={0}
          onFocus={(event) => {
            if (event.target === containerRef.current) focusDay(currentKeyboardDate())
          }}
          onBlur={(event) => {
            if (event.target !== containerRef.current) return
            setKeyboardDate(null)
            controllerRef.current?.setSelectedDate(inspectedDateRef.current)
          }}
          onKeyDown={onStageKeyDown}
          aria-label={`3D daily work terrain: ${displayedDays} active day${displayedDays === 1 ? '' : 's'} and ${displayedSubmissions} submission${displayedSubmissions === 1 ? '' : 's'} across ${layout!.shape === 'square' ? `${layout!.tiles.length} day${layout!.tiles.length === 1 ? '' : 's'}` : `${layout!.weekCount} week${layout!.weekCount === 1 ? '' : 's'}`} (peak ${layout!.maxCount} in a day).${selectedAlgorithms.length ? ` Filtered to ${selectedAlgorithms.map((slug) => algorithmNames.get(slug) ?? slug).join(', ')}.` : ''}${keyboardDate ? ` Focused ${formatCalendarDate(keyboardDate)}.` : ''} Drag to rotate, pinch or hold Ctrl or Command and scroll to zoom, click or press Enter on a practised day to inspect submissions.`}
        >
          {/* Portaled to <body> so it draws above the pinned nav. */}
          {tooltip ? createPortal(<DayTooltip tooltip={tooltip} />, document.body) : null}

          {/* Real-time 3D-to-2D glowing telemetry leader connecting the inspected column to the HUD drawer. */}
          <svg ref={tetherSvgRef} className="terrain-tether" aria-hidden="true">
            <path ref={tetherPathRef} className="terrain-tether-line" />
            <circle ref={tetherRingRef} className="terrain-tether-ring" r="7" />
            <circle ref={tetherNodeRef} className="terrain-tether-node" r="3" />
            <circle ref={tetherDockRef} className="terrain-tether-dock" r="2.5" />
          </svg>

          {inspectedDate ? (
            <TerrainInspector
              key={inspectedDate}
              date={inspectedDate}
              algorithms={selectedAlgorithms}
              algorithmNames={algorithmNames}
              panelRef={inspectorRef}
              onClose={() => setInspectedDate(null)}
              onSliceChange={handleSliceChange}
              sectionPick={sectionPick}
            />
          ) : renderCompetencyDrawer()}

          {showDock ? (
            <div
              ref={filterRef}
              className="terrain-filter"
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => event.stopPropagation()}
              onWheel={(event) => event.stopPropagation()}
              onMouseEnter={() => setTooltip(null)}
            >
              {showFilter && filterOpen ? (
                <div className="terrain-filter-popover" role="group" aria-label="Filter terrain by algorithm">
                  <div className="terrain-filter-popover-header">
                    <span>Algorithms</span>
                    {selectedAlgorithms.length && onClearAlgorithms ? (
                      <button
                        type="button"
                        className="terrain-filter-clear"
                        aria-label="Clear algorithm filters"
                        onClick={onClearAlgorithms}
                      >
                        Clear all
                      </button>
                    ) : null}
                  </div>
                  <div className="terrain-filter-options">
                    {filterOptions.map((item) => {
                      const active = selectedAlgorithms.includes(item.slug)
                      return (
                        <button
                          key={item.slug}
                          type="button"
                          aria-pressed={active}
                          className={`terrain-filter-option${active ? ' terrain-filter-option-active' : ''}`}
                          onClick={() => onToggleAlgorithm?.(item.slug)}
                        >
                          <span className="terrain-filter-option-name">{item.algorithm}</span>
                          <span className="terrain-filter-option-count">{item.submissions}</span>
                        </button>
                      )
                    })}
                  </div>
                </div>
              ) : null}
              <div className="terrain-filter-bar">
                {showCompetency ? (
                  <CompetencyPill open={competencyOpen} onToggle={toggleCompetency} />
                ) : null}
                {showFilter ? (
                  <>
                    <button
                      type="button"
                      className={`terrain-filter-trigger${selectedAlgorithms.length || filterOpen ? ' terrain-filter-trigger-active' : ''}`}
                      aria-expanded={filterOpen}
                      aria-haspopup="true"
                      onClick={() => setFilterOpen((open) => !open)}
                    >
                      <svg className="terrain-filter-icon" viewBox="0 0 16 16" aria-hidden="true">
                        <path
                          d="M2 3.5h12l-4.5 5.2v3.8l-3 1.5V8.7L2 3.5z"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.4"
                          strokeLinejoin="round"
                        />
                      </svg>
                      <span>Filter</span>
                      {selectedAlgorithms.length ? (
                        <span className="terrain-filter-badge">{selectedAlgorithms.length}</span>
                      ) : null}
                    </button>
                    {selectedAlgorithms.map((slug) => (
                      <button
                        key={slug}
                        type="button"
                        className="terrain-filter-active-chip"
                        aria-label={`Remove ${algorithmNames.get(slug) ?? slug} filter`}
                        onClick={() => onToggleAlgorithm?.(slug)}
                      >
                        <span>{algorithmNames.get(slug) ?? slug}</span>
                        <span aria-hidden="true">×</span>
                      </button>
                    ))}
                    {selectedAlgorithms.length > 1 && onClearAlgorithms ? (
                      <button
                        type="button"
                        className="terrain-filter-clear-inline"
                        aria-label="Clear algorithm filters"
                        onClick={onClearAlgorithms}
                      >
                        Clear all
                      </button>
                    ) : null}
                  </>
                ) : null}
              </div>
            </div>
          ) : null}
          <p className="signal-hologram-hint" aria-hidden="true">
            Daily work · height &amp; color show submissions · drag to rotate · ⌘/Ctrl + scroll to zoom · click a column to inspect
          </p>
        </div>
      ) : null}
    </section>
  )
}
