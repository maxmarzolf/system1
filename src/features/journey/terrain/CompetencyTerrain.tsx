import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { errorMessage } from '@/api/client'
import { useCompetencyTerrain } from '@/api/queries'
import { formatCalendarDate } from '@/shared/lib/dailyWork'
import { dayTicks, nearestCell, terrainGrid, type CompetencyCell, type CompetencyTerrainData } from './terrainLayout'
import { useTheme } from '@/app/theme'
import type { DailyWorkActivity } from '../DailyWorkHistory'
import { activityFillerWeeks, activityWeeks } from '../activityGrid'

type Tooltip =
  | { kind: 'terrain'; x: number; y: number; cell: CompetencyCell; algorithm: string }
  | { kind: 'activity'; x: number; y: number; date: string; count: number }
type ViewMode = 'terrain' | 'activity'
type HologramController = {
  setMode: (mode: ViewMode, immediate?: boolean) => void
  setSelectedDate: (date: string | null) => void
  dispose: () => void
}

// World units: X spreads algorithms, the floor's depth is days, height is competency.
const ALGORITHM_SPACING = 1.6
const TIME_DEPTH = 9
const SCORE_HEIGHT = 4.5
const TIME_TICKS = 5
const POINT_SIZE = 0.32
// Landscape resolution and smoothing.
const LANDSCAPE_SUBDIVISIONS = 6 // mesh samples between neighbouring algorithms (geometry only)
const WIRE_ROWS = 48 // at most this many day rows get a wire, however long the history
// Reveal: the terrain rises from flat while the camera eases in; dots and labels follow.
const REVEAL_MS = 1600
const REVEAL_MS_REDUCED = 400 // reduced motion: a plain fade
const REVEAL_DOLLY = 0.35 // the camera starts this much farther out
const MORPH_MS = 1050
const easeOutCubic = (t: number) => 1 - (1 - t) ** 3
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

/** A crisp round dot used for every point (no halo). */
const dotTexture = () => {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 64
  const context = canvas.getContext('2d')!
  context.fillStyle = '#ffffff'
  context.beginPath()
  context.arc(32, 32, 26, 0, Math.PI * 2)
  context.fill()
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

/** Camera-facing monospace text. */
const textSprite = (text: string, color: THREE.Color, worldHeight = 0.2, weight = 400) => {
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

const compact = (label: string) => (label.length > 18 ? `${label.slice(0, 17)}…` : label)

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

/**
 * Build the terrain for ``terrain`` inside ``container`` and start rendering.
 * Colors come from the theme's CSS variables at call time. Returns a cleanup.
 */
function mountHologram(
  container: HTMLDivElement,
  terrain: CompetencyTerrainData,
  activity: DailyWorkActivity | undefined,
  selectedDate: string | null,
  onSelectDate: (date: string) => void,
  light: boolean,
  setTooltip: (tooltip: Tooltip | null) => void,
): HologramController {
  let renderer: THREE.WebGLRenderer
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  } catch {
    return { setMode: () => {}, setSelectedDate: () => {}, dispose: () => {} }
  }
  const blending = THREE.NormalBlending
  const accent = cssColor('--hc-accent', '#6fc3df')
  const partial = cssColor('--hc-warning', '#cca700')
  const failing = cssColor('--hc-error', '#f48771')
  // Peaks (high competency) glow in the accent color, falling through warning to error in the valleys.
  const competencyColor = (competency: number) => {
    const t = 1 - Math.min(Math.max(competency / 100, 0), 1)
    return t < 0.5 ? accent.clone().lerp(partial, t / 0.5) : partial.clone().lerp(failing, (t - 0.5) / 0.5)
  }
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.setClearColor(0x000000, 0)
  renderer.domElement.className = 'signal-hologram-canvas'
  container.appendChild(renderer.domElement)

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 300)
  const algorithms = terrain.algorithms
  const grid = terrainGrid(terrain)
  const dayCount = terrain.days.length
  const width = Math.max(algorithms.length - 1, 1) * ALGORITHM_SPACING
  const xOf = (algorithmIndex: number) => (algorithms.length > 1 ? algorithmIndex * ALGORITHM_SPACING - width / 2 : 0)
  // The newest day sits at the front, nearest the viewer.
  const zOf = (dayIndex: number) => (dayCount > 1 ? dayIndex / (dayCount - 1) - 0.5 : 0.5) * TIME_DEPTH
  const yOf = (competency: number) => (competency / 100) * SCORE_HEIGHT
  // Before an algorithm's first practice the surface rests on the floor.
  const heightAt = (algorithmIndex: number, dayIndex: number) => grid.cells[algorithmIndex]?.[dayIndex]?.competency ?? 0

  const hologram = new THREE.Group()
  scene.add(hologram)
  const terrainShape = new THREE.Group()
  hologram.add(terrainShape)

  // The landscape: one vertex row per day, and a column per algorithm with mesh samples between.
  // Heights are the server's competency values; between two algorithms the mesh only eases from
  // one column's value to the next so the surface reads as one piece.
  const rowCount = Math.max(dayCount, 2)
  const columnCount = Math.max(algorithms.length - 1, 1) * LANDSCAPE_SUBDIVISIONS + 1
  const dayOfRow = (row: number) => Math.min(row, dayCount - 1)
  const columnHeight = (column: number, row: number) => {
    const at = algorithms.length > 1 ? column / LANDSCAPE_SUBDIVISIONS : 0
    const left = Math.min(Math.floor(at), algorithms.length - 1)
    const right = Math.min(left + 1, algorithms.length - 1)
    const blend = (1 - Math.cos((at - left) * Math.PI)) / 2
    return heightAt(left, dayOfRow(row)) * (1 - blend) + heightAt(right, dayOfRow(row)) * blend
  }
  const vertexAt = (column: number, row: number) => {
    const competency = columnHeight(column, row)
    return {
      x: (column / (columnCount - 1)) * width - width / 2,
      y: yOf(competency),
      z: (row / (rowCount - 1) - 0.5) * TIME_DEPTH,
      color: competencyColor(competency),
    }
  }
  const surfacePositions: number[] = []
  const surfaceColors: number[] = []
  for (let row = 0; row < rowCount; row += 1) {
    for (let column = 0; column < columnCount; column += 1) {
      const vertex = vertexAt(column, row)
      surfacePositions.push(vertex.x, vertex.y, vertex.z)
      surfaceColors.push(vertex.color.r, vertex.color.g, vertex.color.b)
    }
  }
  const surfaceIndex: number[] = []
  for (let row = 0; row + 1 < rowCount; row += 1) {
    for (let column = 0; column + 1 < columnCount; column += 1) {
      const a = row * columnCount + column
      const c = a + columnCount
      surfaceIndex.push(a, c, a + 1, a + 1, c, c + 1)
    }
  }
  const surfaceGeometry = new THREE.BufferGeometry()
  surfaceGeometry.setAttribute('position', new THREE.Float32BufferAttribute(surfacePositions, 3))
  surfaceGeometry.setAttribute('color', new THREE.Float32BufferAttribute(surfaceColors, 3))
  surfaceGeometry.setIndex(surfaceIndex)
  const surfaceOpacity = light ? 0.32 : 0.24
  const surfaceMaterial = new THREE.MeshBasicMaterial({
    vertexColors: true,
    transparent: true,
    opacity: 0,
    side: THREE.DoubleSide,
    blending,
    depthWrite: false,
  })
  const surface = new THREE.Mesh(surfaceGeometry, surfaceMaterial)
  terrainShape.add(surface)

  // Wireframe over the surface: up to WIRE_ROWS day rows, and each algorithm plus the half-steps between.
  const wirePositions: number[] = []
  const wireColors: number[] = []
  const addWire = (from: ReturnType<typeof vertexAt>, to: ReturnType<typeof vertexAt>) => {
    wirePositions.push(from.x, from.y, from.z, to.x, to.y, to.z)
    wireColors.push(from.color.r, from.color.g, from.color.b, to.color.r, to.color.g, to.color.b)
  }
  const halfStep = Math.max(LANDSCAPE_SUBDIVISIONS / 2, 1)
  const rowStep = Math.max(Math.ceil(rowCount / WIRE_ROWS), 1)
  for (let row = 0; row < rowCount; row += rowStep) {
    for (let column = 0; column + 1 < columnCount; column += 1) addWire(vertexAt(column, row), vertexAt(column + 1, row))
  }
  for (let column = 0; column < columnCount; column += halfStep) {
    for (let row = 0; row + 1 < rowCount; row += 1) addWire(vertexAt(column, row), vertexAt(column, row + 1))
  }
  const wireGeometry = new THREE.BufferGeometry()
  wireGeometry.setAttribute('position', new THREE.Float32BufferAttribute(wirePositions, 3))
  wireGeometry.setAttribute('color', new THREE.Float32BufferAttribute(wireColors, 3))
  const wireOpacity = light ? 0.8 : 0.7
  const wireMaterial = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0, blending, depthWrite: false })
  terrainShape.add(new THREE.LineSegments(wireGeometry, wireMaterial))

  // A dot on each day an algorithm was practised, at that day's competency.
  const positions: number[] = []
  const colors: number[] = []
  for (const { cell, algorithmIndex, dayIndex } of grid.observed) {
    const color = competencyColor(cell.competency)
    positions.push(xOf(algorithmIndex), yOf(cell.competency), zOf(dayIndex))
    colors.push(color.r, color.g, color.b)
  }
  const pointGeometry = new THREE.BufferGeometry()
  pointGeometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  pointGeometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
  const dot = dotTexture()
  const pointMaterial = new THREE.PointsMaterial({
    size: POINT_SIZE,
    map: dot,
    vertexColors: true,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    blending,
    sizeAttenuation: true,
  })
  const pointCloud = new THREE.Points(pointGeometry, pointMaterial)
  terrainShape.add(pointCloud)

  // The same hologram becomes the history's week-by-week calendar. Every tile starts inside
  // the terrain at its day (and, when possible, its practised algorithm).
  const activityDays = activity?.days ?? []
  const weeks = activityWeeks(activityDays)
  const activityColumns = Math.max(weeks.length + activityFillerWeeks(weeks.length), 1)
  const activityRows = 7
  const tilePitch = 0.78
  const terrainDates = new Map(terrain.days.map((date, index) => [date, index]))
  const algorithmIndices = new Map(algorithms.map((algorithm, index) => [algorithm.slug, index]))
  const overallCompetency = new Map(terrain.overall.days.map((day) => [day.date, day.competency]))
  const tiles = Array.from({ length: activityColumns * activityRows }, (_, slot) => {
    const column = Math.floor(slot / activityRows)
    const row = slot % activityRows
    const day = weeks[column]?.[row] ?? null
    const count = day?.segments.reduce((total, segment) => total + segment.count, 0) ?? 0
    const destination = new THREE.Vector3(
      (column - (activityColumns - 1) / 2) * tilePitch,
      0.04,
      (row - (activityRows - 1) / 2) * tilePitch,
    )
    const dayIndex = day ? terrainDates.get(day.date) : undefined
    const practiced = day?.segments.filter((segment) => segment.count > 0)
      .map((segment) => dayIndex === undefined ? null : grid.cells[algorithmIndices.get(segment.slug) ?? -1]?.[dayIndex])
      .filter((cell): cell is CompetencyCell => Boolean(cell)) ?? []
    const competency = practiced.length
      ? practiced.reduce((sum, cell) => sum + cell.competency, 0) / practiced.length
      : day ? overallCompetency.get(day.date) : undefined
    const algorithmIndex = day?.segments.map((segment) => algorithmIndices.get(segment.slug)).find((index) => index !== undefined)
      ?? slot % Math.max(algorithms.length, 1)
    const origin = new THREE.Vector3(
      xOf(algorithmIndex),
      dayIndex === undefined ? 0.04 : yOf(heightAt(algorithmIndex, dayIndex)) + 0.04,
      dayIndex === undefined ? -TIME_DEPTH / 2 : zOf(dayIndex),
    )
    return { day, count, competency, origin, destination }
  })
  const tileGeometry = () => new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2)
  const tileFrameMaterial = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false })
  const tileFillMaterial = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false })
  const tileFrames = new THREE.InstancedMesh(tileGeometry(), tileFrameMaterial, tiles.length)
  const tileFills = new THREE.InstancedMesh(tileGeometry(), tileFillMaterial, tiles.length)
  tileFrames.renderOrder = 1
  tileFills.renderOrder = 2
  tileFrames.frustumCulled = false
  tileFills.frustumCulled = false
  tileFrames.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  tileFills.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
  const frameColor = cssColor('--hc-fg-dim', '#7c8791').multiplyScalar(0.5)
  const selectedColor = cssColor('--hc-fg', '#ffffff')
  const backgroundColor = cssColor('--hc-bg', '#080b11')
  // Match the history grid's white hover outline without changing a tile's competency tint.
  const outlineShape = new THREE.Shape()
  outlineShape.moveTo(-0.5, -0.5)
  outlineShape.lineTo(0.5, -0.5)
  outlineShape.lineTo(0.5, 0.5)
  outlineShape.lineTo(-0.5, 0.5)
  outlineShape.closePath()
  const outlineHole = new THREE.Path()
  outlineHole.moveTo(-0.38, -0.38)
  outlineHole.lineTo(-0.38, 0.38)
  outlineHole.lineTo(0.38, 0.38)
  outlineHole.lineTo(0.38, -0.38)
  outlineHole.closePath()
  outlineShape.holes.push(outlineHole)
  const hoverMaterial = new THREE.MeshBasicMaterial({ color: selectedColor, transparent: true, opacity: 0, side: THREE.DoubleSide, depthTest: false, depthWrite: false })
  const hoverOutline = new THREE.Mesh(new THREE.ShapeGeometry(outlineShape).rotateX(-Math.PI / 2), hoverMaterial)
  hoverOutline.name = 'daily-work-hover-outline'
  hoverOutline.renderOrder = 3
  hoverOutline.visible = false
  let hoveredTileIndex: number | null = null
  const hoverMatrix = new THREE.Matrix4()
  const positionHoverOutline = () => {
    if (hoveredTileIndex === null) return
    tileFrames.getMatrixAt(hoveredTileIndex, hoverMatrix)
    hoverMatrix.decompose(hoverOutline.position, hoverOutline.quaternion, hoverOutline.scale)
    hoverOutline.position.y += 0.008
    hoverOutline.scale.x *= 1.08
    hoverOutline.scale.z *= 1.08
  }
  const setHoveredTile = (index: number | null) => {
    if (hoveredTileIndex === index) return
    hoveredTileIndex = index
    hoverOutline.visible = index !== null && tileFrames.visible
    positionHoverOutline()
  }
  for (const [index, tile] of tiles.entries()) {
    const color = tile.competency === undefined ? accent : competencyColor(tile.competency)
    tileFills.setColorAt(index, backgroundColor.clone().lerp(color, tile.count ? 0.32 : tile.day ? 0.07 : 0.02))
  }
  const setSelectedDate = (date: string | null) => {
    for (const [index, tile] of tiles.entries()) {
      const color = tile.day?.date === date ? selectedColor
        : tile.count ? competencyColor(tile.competency ?? 100)
        : tile.day ? frameColor : frameColor.clone().multiplyScalar(0.5)
      tileFrames.setColorAt(index, color)
    }
    if (tileFrames.instanceColor) tileFrames.instanceColor.needsUpdate = true
  }
  setSelectedDate(selectedDate)
  const tileTransform = new THREE.Object3D()
  const placeTiles = (spread: number, height: number) => {
    for (const [index, tile] of tiles.entries()) {
      tileTransform.position.copy(tile.origin)
      tileTransform.position.y *= height
      tileTransform.position.lerp(tile.destination, spread)
      const size = 0.01 + (tilePitch * 0.91 - 0.01) * spread
      tileTransform.scale.set(size, 1, size)
      tileTransform.updateMatrix()
      tileFrames.setMatrixAt(index, tileTransform.matrix)
      tileTransform.position.y += 0.002
      tileTransform.scale.set(size * 0.83, 1, size * 0.83)
      tileTransform.updateMatrix()
      tileFills.setMatrixAt(index, tileTransform.matrix)
    }
    tileFrames.instanceMatrix.needsUpdate = true
    tileFills.instanceMatrix.needsUpdate = true
    // InstancedMesh raycasts against a cached bounding sphere. The calendar spreads far beyond
    // its terrain origins, so the old sphere would make the latest weeks impossible to hover.
    tileFills.boundingSphere = null
    positionHoverOutline()
  }
  placeTiles(0, 1)
  hologram.add(tileFrames, tileFills, hoverOutline)

  // Labels: algorithms (with today's competency) along the front, days down the side. They sit
  // outside the rising group so they never squash during the reveal.
  const labels: THREE.Sprite[] = []
  algorithms.forEach((algorithm, index) => {
    const label = textSprite(`${compact(algorithm.name)} ${Math.round(algorithm.competency)}`, accent, 0.22)
    label.position.set(xOf(index), -0.05, TIME_DEPTH / 2 + 0.55)
    labels.push(label)
  })
  for (const dayIndex of dayTicks(dayCount, TIME_TICKS)) {
    const label = textSprite(formatCalendarDate(terrain.days[dayIndex]), accent, 0.2)
    label.position.set(-width / 2 - 1.25, 0, zOf(dayIndex))
    labels.push(label)
  }
  for (const label of labels) {
    ;(label.material as THREE.SpriteMaterial).opacity = 0
    scene.add(label)
  }
  terrainShape.scale.y = 0.001
  let morph = 0
  let revealFade = 0
  let revealPoints = 0
  let revealLabels = 0
  let revealHeight = 0.001
  let tileSpread = -1
  let tileHeight = -1
  const applyMorph = (progress: number) => {
    morph = progress
    const height = 1 - phase(progress, 0, 0.65)
    const terrainStrength = 1 - phase(progress, 0.3, 0.78)
    const tileStrength = phase(progress, 0.28, 0.78)
    const spread = easeOutCubic(phase(progress, 0.5, 1))
    terrainShape.visible = terrainStrength > 0.001
    terrainShape.scale.y = Math.max(revealHeight * height, 0.001)
    surfaceMaterial.opacity = surfaceOpacity * revealFade * terrainStrength
    wireMaterial.opacity = wireOpacity * revealFade * terrainStrength
    pointMaterial.opacity = revealPoints * terrainStrength
    for (const label of labels) (label.material as THREE.SpriteMaterial).opacity = revealLabels * terrainStrength
    tileFrames.visible = tileFills.visible = tileStrength > 0.001
    tileFrameMaterial.opacity = 0.55 * tileStrength
    tileFillMaterial.opacity = 0.95 * tileStrength
    hoverOutline.visible = hoveredTileIndex !== null && tileStrength > 0.001
    hoverMaterial.opacity = 0.95 * tileStrength
    if (tileSpread !== spread || tileHeight !== height) {
      placeTiles(spread, height)
      tileSpread = spread
      tileHeight = height
    }
  }
  applyMorph(0)

  const target = new THREE.Vector3(0, SCORE_HEIGHT * 0.22, 0.6)
  // Default view direction; the distance is fitted to the window in resize().
  const viewDirection = new THREE.Vector3(width * 0.5 + 4, SCORE_HEIGHT * 1.5, TIME_DEPTH * 0.78 + 3.5).sub(target).normalize()
  const sceneRadius = Math.hypot(width / 2 + 1.5, SCORE_HEIGHT / 2, TIME_DEPTH / 2 + 1)
  let userMoved = false
  let viewMode: ViewMode = 'terrain'
  let savedCamera: { position: THREE.Vector3; up: THREE.Vector3 } | null = null
  let cameraTransition: {
    position: THREE.Vector3
    up: THREE.Vector3
    destination: THREE.Vector3
    destinationUp: THREE.Vector3
    fromMorph: number
    toMorph: number
    start: number
  } | null = null
  const controls = new OrbitControls(camera, renderer.domElement)
  const stopRotating = () => {
    controls.autoRotate = false
    userMoved = true
  }
  controls.target.copy(target)
  controls.enableDamping = true
  controls.minDistance = 4
  controls.maxDistance = 40
  controls.maxPolarAngle = Math.PI * 0.49
  let revealed = false
  const resumeRotation = () => viewMode === 'terrain' && !reduceMotion && !userMoved && revealed
  controls.autoRotate = false // starts once the reveal settles
  controls.autoRotateSpeed = 0.5
  // The canvas fills the window, so plain wheel/trackpad scrolling must keep scrolling the page:
  // zoom only on pinch (sent as ctrl+wheel) or Ctrl/Cmd + scroll, and let vertical swipes scroll on touch.
  controls.enableZoom = false
  renderer.domElement.style.touchAction = 'pan-y'
  const offset = new THREE.Vector3()
  const onWheel = (event: WheelEvent) => {
    if (viewMode === 'activity' || (!event.ctrlKey && !event.metaKey)) return
    event.preventDefault()
    stopRotating()
    offset.subVectors(camera.position, controls.target)
    const distance = THREE.MathUtils.clamp(offset.length() * Math.exp(event.deltaY * 0.0025), controls.minDistance, controls.maxDistance)
    camera.position.copy(controls.target).add(offset.setLength(distance))
  }
  renderer.domElement.addEventListener('wheel', onWheel, { passive: false })
  controls.addEventListener('start', stopRotating)

  let fittedDistance = 20
  let dolly = reduceMotion ? 0 : REVEAL_DOLLY
  const placeCamera = () => camera.position.copy(target).addScaledVector(viewDirection, fittedDistance * (1 + dolly))
  let activityDistance = 20
  const overheadPosition = () => target.clone().add(new THREE.Vector3(0, activityDistance, 0.001))
  const resize = () => {
    const { clientWidth, clientHeight } = container
    if (!clientWidth || !clientHeight) return
    renderer.setSize(clientWidth, clientHeight, false)
    camera.aspect = clientWidth / clientHeight
    camera.updateProjectionMatrix()
    // Frame the whole landscape in whichever of the window's dimensions is tighter.
    const verticalHalfFov = THREE.MathUtils.degToRad(camera.fov / 2)
    const horizontalHalfFov = Math.atan(Math.tan(verticalHalfFov) * camera.aspect)
    fittedDistance = (sceneRadius / Math.sin(Math.min(verticalHalfFov, horizontalHalfFov))) * 0.8
    const historyWidth = document.querySelector<HTMLElement>('.daily-work-history .activity-grid-weeks')?.getBoundingClientRect().width ?? 0
    const availableWidth = Math.min(historyWidth || clientWidth * 0.9, clientWidth * 0.9)
    const widthDistance = activityColumns * tilePitch * clientHeight / (2 * Math.tan(verticalHalfFov) * availableWidth)
    const depthDistance = (activityRows * tilePitch / 2 + Math.abs(target.z)) / Math.tan(verticalHalfFov) * 1.12
    activityDistance = Math.max(widthDistance, depthDistance)
    if (viewMode === 'activity') {
      if (cameraTransition) cameraTransition.destination.copy(overheadPosition())
      else {
        camera.position.copy(overheadPosition())
        camera.lookAt(target)
      }
    } else if (!userMoved && !cameraTransition) placeCamera()
  }
  resize()
  const resizeObserver = new ResizeObserver(resize)
  resizeObserver.observe(container)

  const setMode = (mode: ViewMode, immediate = false) => {
    if (mode === viewMode && !immediate) return
    if (mode === 'activity' && viewMode === 'terrain' && !cameraTransition) {
      savedCamera = { position: camera.position.clone(), up: camera.up.clone() }
    }
    viewMode = mode
    controls.autoRotate = false
    controls.enabled = false
    setTooltip(null)
    setHoveredTile(null)
    const destination = mode === 'activity'
      ? overheadPosition()
      : savedCamera?.position.clone() ?? target.clone().addScaledVector(viewDirection, fittedDistance)
    const destinationUp = mode === 'activity' ? new THREE.Vector3(0, 0, -1) : savedCamera?.up.clone() ?? new THREE.Vector3(0, 1, 0)
    if (immediate) {
      cameraTransition = null
      applyMorph(mode === 'activity' ? 1 : 0)
      camera.position.copy(destination)
      camera.up.copy(destinationUp)
      camera.lookAt(target)
      controls.enabled = mode === 'terrain'
      controls.autoRotate = resumeRotation()
      return
    }
    cameraTransition = {
      position: camera.position.clone(),
      up: camera.up.clone(),
      destination,
      destinationUp,
      fromMorph: morph,
      toMorph: mode === 'activity' ? 1 : 0,
      start: performance.now(),
    }
  }

  // Hover: a dot shows its practised day; anywhere else on the surface shows the nearest day's cell.
  const algorithmName = (index: number) => algorithms[index]?.name ?? ''
  const show = (event: PointerEvent, cell: CompetencyCell | null | undefined) => {
    if (!cell) return false
    controls.autoRotate = false // hold still while details are showing
    setTooltip({ kind: 'terrain', x: event.clientX, y: event.clientY, cell, algorithm: algorithmName(algorithms.findIndex((item) => item.slug === cell.algorithm)) })
    return true
  }
  const raycaster = new THREE.Raycaster()
  raycaster.params.Points = { threshold: 0.18 }
  const pointer = new THREE.Vector2()
  const pointAt = (event: PointerEvent | MouseEvent) => {
    const rect = renderer.domElement.getBoundingClientRect()
    pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1)
    raycaster.setFromCamera(pointer, camera)
  }
  const onPointerMove = (event: PointerEvent) => {
    pointAt(event)
    if (viewMode === 'activity') {
      const hit = raycaster.intersectObject(tileFills)[0]
      const tile = hit?.instanceId === undefined ? undefined : tiles[hit.instanceId]
      setHoveredTile(tile ? hit.instanceId ?? null : null)
      renderer.domElement.style.cursor = tile?.count ? 'pointer' : 'default'
      setTooltip(tile?.day ? { kind: 'activity', x: event.clientX, y: event.clientY, date: tile.day.date, count: tile.count } : null)
      return
    }
    const hit = raycaster.intersectObject(pointCloud)[0]
    if (hit?.index !== undefined && show(event, grid.observed[hit.index]?.cell)) return
    const ground = raycaster.intersectObject(surface)[0]
    if (ground) {
      const column = algorithms.length > 1 ? (ground.point.x + width / 2) / ALGORITHM_SPACING : 0
      const row = dayCount > 1 ? (ground.point.z / TIME_DEPTH + 0.5) * (dayCount - 1) : 0
      if (show(event, nearestCell(grid, column, row))) return
    }
    setTooltip(null)
    // Resume spinning once off the terrain, unless the user has taken over the camera.
    controls.autoRotate = resumeRotation()
  }
  const onPointerLeave = () => {
    setTooltip(null)
    setHoveredTile(null)
    renderer.domElement.style.cursor = ''
    controls.autoRotate = resumeRotation()
  }
  const onCanvasClick = (event: MouseEvent) => {
    if (viewMode !== 'activity' || morph < 0.95) return
    pointAt(event)
    const hit = raycaster.intersectObject(tileFills)[0]
    const tile = hit?.instanceId === undefined ? undefined : tiles[hit.instanceId]
    if (tile?.count && tile.day) onSelectDate(tile.day.date)
  }
  renderer.domElement.addEventListener('pointermove', onPointerMove)
  renderer.domElement.addEventListener('pointerleave', onPointerLeave)
  renderer.domElement.addEventListener('click', onCanvasClick)

  // Only animate while the card is on screen.
  let visible = true
  const visibilityObserver = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting
  })
  visibilityObserver.observe(container)
  let frame = 0
  const clock = new THREE.Clock()
  // Compile the shaders now, while everything is still transparent, so the first visible frames
  // don't hitch (three.js otherwise compiles lazily on the first render).
  renderer.compile(scene, camera)
  const revealMs = reduceMotion ? REVEAL_MS_REDUCED : REVEAL_MS
  let revealStart = -1
  const reveal = (now: number) => {
    if (revealStart < 0) revealStart = now
    const t = Math.min((now - revealStart) / revealMs, 1)
    revealFade = reduceMotion ? t : easeOutCubic(phase(t, 0, 0.45))
    revealPoints = reduceMotion ? t : easeOutCubic(phase(t, 0.55, 1))
    revealLabels = reduceMotion ? t : easeOutCubic(phase(t, 0.35, 0.9))
    revealHeight = reduceMotion ? 1 : Math.max(easeOutCubic(phase(t, 0.1, 0.85)), 0.001)
    applyMorph(morph)
    if (!userMoved && viewMode === 'terrain') {
      dolly = reduceMotion ? 0 : REVEAL_DOLLY * (1 - easeOutCubic(t))
      placeCamera()
    }
    if (t >= 1) {
      revealed = true
      controls.autoRotate = resumeRotation()
    }
  }
  const animate = (now: number = performance.now()) => {
    frame = requestAnimationFrame(animate)
    if (!visible) return
    if (!revealed) reveal(now)
    const elapsed = clock.getElapsedTime()
    if (!reduceMotion && revealed) pointMaterial.size = POINT_SIZE * (1 + 0.08 * Math.sin(elapsed * 2.2))
    if (cameraTransition) {
      const t = Math.min(Math.max((now - cameraTransition.start) / (reduceMotion ? 250 : MORPH_MS), 0), 1)
      const eased = easeOutCubic(t)
      applyMorph(THREE.MathUtils.lerp(cameraTransition.fromMorph, cameraTransition.toMorph, eased))
      camera.position.copy(cameraTransition.position).lerp(cameraTransition.destination, eased)
      camera.up.copy(cameraTransition.up).lerp(cameraTransition.destinationUp, eased).normalize()
      camera.lookAt(target)
      if (t === 1) {
        cameraTransition = null
        controls.enabled = viewMode === 'terrain'
        controls.autoRotate = resumeRotation()
      }
    } else if (viewMode === 'terrain') controls.update()
    renderer.render(scene, camera)
  }
  animate()

  const dispose = () => {
    cancelAnimationFrame(frame)
    resizeObserver.disconnect()
    visibilityObserver.disconnect()
    renderer.domElement.removeEventListener('pointermove', onPointerMove)
    renderer.domElement.removeEventListener('pointerleave', onPointerLeave)
    renderer.domElement.removeEventListener('click', onCanvasClick)
    controls.removeEventListener('start', stopRotating)
    renderer.domElement.removeEventListener('wheel', onWheel)
    controls.dispose()
    disposeScene(scene)
    renderer.dispose()
    renderer.domElement.remove()
    setTooltip(null)
  }
  return { setMode, setSelectedDate, dispose }
}

/** Hover card for a day: placed beside the pointer, flipped and clamped to stay inside the window. */
function DotTooltip({ tooltip }: { tooltip: Tooltip }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const card = ref.current
    if (!card) return
    const gap = 12
    const margin = 8
    const { width, height } = card.getBoundingClientRect()
    const viewportWidth = document.documentElement.clientWidth
    const viewportHeight = document.documentElement.clientHeight
    // Prefer above-right of the pointer; flip below / to the left when there isn't room.
    let left = tooltip.x + gap
    if (left + width > viewportWidth - margin) left = tooltip.x - gap - width
    let top = tooltip.y - gap - height
    if (top < margin) top = tooltip.y + gap
    card.style.left = `${Math.min(Math.max(left, margin), Math.max(viewportWidth - width - margin, margin))}px`
    card.style.top = `${Math.min(Math.max(top, margin), Math.max(viewportHeight - height - margin, margin))}px`
  }, [tooltip])
  return (
    <div ref={ref} className="signal-hologram-tooltip" role="status">
      {tooltip.kind === 'activity' ? (
        <>
          <strong>{formatCalendarDate(tooltip.date)}</strong>
          <span>{tooltip.count} submission{tooltip.count === 1 ? '' : 's'}</span>
        </>
      ) : (
        <>
          <strong>{tooltip.algorithm}</strong>
          <span>competency {tooltip.cell.competency.toFixed(1)} / 100</span>
          <span>{formatCalendarDate(tooltip.cell.date)}</span>
          {tooltip.cell.observed ? (
            <span>{tooltip.cell.answers} answer{tooltip.cell.answers === 1 ? '' : 's'} · {tooltip.cell.signals} signals averaged</span>
          ) : (
            <span className="signal-hologram-tooltip-title">Not practised: decayed from {formatCalendarDate(tooltip.cell.lastPractised)}</span>
          )}
        </>
      )}
    </div>
  )
}

export default function CompetencyTerrain({
  activity,
  selectedDate = null,
  onSelectDate,
}: {
  activity?: DailyWorkActivity
  selectedDate?: string | null
  onSelectDate?: (date: string) => void
}) {
  const { theme } = useTheme()
  const containerRef = useRef<HTMLDivElement>(null)
  const sectionRef = useRef<HTMLElement>(null)
  const controllerRef = useRef<HologramController | null>(null)
  const modeRef = useRef<ViewMode>('terrain')
  const selectDateRef = useRef(onSelectDate)
  const selectedDateRef = useRef(selectedDate)
  const [viewMode, setViewMode] = useState<ViewMode>('terrain')
  const [keyboardDate, setKeyboardDate] = useState<string | null>(null)
  const query = useCompetencyTerrain()
  const terrain = query.error ? null : query.data ?? null
  const error = query.error ? errorMessage(query.error, 'Competency terrain unavailable') : ''
  const [tooltip, setTooltip] = useState<Tooltip | null>(null)
  const [webgl] = useState(webglAvailable)

  useEffect(() => { selectDateRef.current = onSelectDate }, [onSelectDate])

  useEffect(() => {
    const container = containerRef.current
    if (!container || !terrain?.cells.length || !webgl) return
    // Wait a frame: the theme's CSS variables update in an effect that runs after this one.
    const frame = requestAnimationFrame(() => {
      const controller = mountHologram(container, terrain, activity, selectedDateRef.current,
        (date) => selectDateRef.current?.(date), theme === 'light-high-contrast', setTooltip)
      controllerRef.current = controller
      if (modeRef.current === 'activity') controller.setMode('activity', true)
    })
    return () => {
      cancelAnimationFrame(frame)
      controllerRef.current?.dispose()
      controllerRef.current = null
    }
  }, [terrain, activity, theme, webgl])

  useEffect(() => {
    modeRef.current = viewMode
    controllerRef.current?.setMode(viewMode)
  }, [viewMode])

  useEffect(() => {
    selectedDateRef.current = selectedDate
    controllerRef.current?.setSelectedDate(selectedDate)
  }, [selectedDate])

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
      // Exactly as tall as the snap area (window minus the snap offset): a taller section lets the
      // browser scroll freely inside it instead of snapping. The bottom margin then pushes the next
      // section far enough down that, snapped, the stage and its /do and /build buttons are off screen.
      section.style.minHeight = `${Math.floor(viewportHeight - pageTop)}px`
      section.style.marginBottom = `${Math.ceil(pageTop)}px`
      // Journey snaps every section to where this first one starts, so the top snap point is
      // exactly the unscrolled page (measured, since the nav's size and margin vary by page).
      document.documentElement.style.setProperty('--journey-snap-padding', `${pageTop}px`)
    }
    place()
    const observer = new ResizeObserver(place)
    observer.observe(document.documentElement)
    window.addEventListener('resize', place)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', place)
      section.style.minHeight = ''
      section.style.marginBottom = ''
      document.documentElement.style.removeProperty('--journey-snap-padding')
    }
  }, [terrain, webgl])

  const cellCount = terrain?.cells.length ?? 0
  const first = terrain?.days[0]
  const last = terrain?.days.at(-1)
  const decayPercent = terrain ? `${+(terrain.decayPerDay * 100).toFixed(1)}%` : ''
  const summary = terrain
    ? `${terrain.algorithms.map((algorithm) => `${algorithm.name} ${Math.round(algorithm.competency)}`).join(', ')}${first && last ? `; ${formatCalendarDate(first)} – ${formatCalendarDate(last)}` : ''}`
    : ''
  const activeDates = activity?.days.filter((day) => day.segments.some((segment) => segment.count > 0)).map((day) => day.date) ?? []
  const currentKeyboardDate = () => keyboardDate ?? (selectedDate && activeDates.includes(selectedDate) ? selectedDate : activeDates.at(-1)) ?? null
  const focusActivityDay = (date: string | null) => {
    setKeyboardDate(date)
    controllerRef.current?.setSelectedDate(date)
  }
  const onActivityKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (viewMode !== 'activity' || !activeDates.length) return
    const current = currentKeyboardDate()
    const index = Math.max(activeDates.indexOf(current ?? ''), 0)
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (current) onSelectDate?.(current)
      return
    }
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? activeDates.length - 1
      : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? Math.max(index - 1, 0)
      : event.key === 'ArrowRight' || event.key === 'ArrowDown' ? Math.min(index + 1, activeDates.length - 1)
      : null
    if (next === null) return
    event.preventDefault()
    focusActivityDay(activeDates[next])
  }

  return (
    <section ref={sectionRef} className="signal-hologram" aria-label="Competency terrain">
      {error ? <p className="coach-error" role="alert">{error}</p> : null}
      {!terrain && !error ? <p className="section-meta signal-hologram-loading">Mapping competency…</p> : null}
      {terrain && !cellCount ? <p className="section-meta">No graded answers yet. Answer a few questions to shape the terrain.</p> : null}
      {cellCount && !webgl ? (
        <p className="section-meta">The 3D view needs WebGL, which this browser has turned off.</p>
      ) : null}
      {cellCount && webgl ? (
        <>
          {activity && onSelectDate ? (
            <div className="journey-view-picker" role="group" aria-label="Journey view">
              <button type="button" aria-pressed={viewMode === 'terrain'} onClick={() => setViewMode('terrain')}>Terrain</button>
              <button type="button" aria-pressed={viewMode === 'activity'} onClick={() => setViewMode('activity')}>Daily work</button>
            </div>
          ) : null}
          <div
            ref={containerRef}
            className={`signal-hologram-stage${viewMode === 'activity' ? ' signal-hologram-stage-activity' : ''}`}
            role={viewMode === 'activity' ? 'button' : 'img'}
            tabIndex={viewMode === 'activity' ? 0 : undefined}
            onFocus={() => {
              if (viewMode === 'activity') focusActivityDay(currentKeyboardDate())
            }}
            onBlur={() => {
              setKeyboardDate(null)
              controllerRef.current?.setSelectedDate(selectedDateRef.current)
            }}
            onKeyDown={onActivityKeyDown}
            aria-label={viewMode === 'activity'
              ? `Daily work calendar hologram: ${activity?.days.length ?? 0} days in weekly columns, oldest to newest. ${keyboardDate ? `Focused ${formatCalendarDate(keyboardDate)}. ` : ''}Use arrow keys to move between practised days and Enter to see submissions.`
              : `3D terrain of competency per algorithm per day; peaks are strong, and days without practice decay ${decayPercent} per day. Today: ${summary}. Drag to rotate; pinch or hold Ctrl or Command and scroll to zoom.`}
          >
            {/* Portaled to <body> so it draws above the pinned nav. */}
            {tooltip ? createPortal(<DotTooltip tooltip={tooltip} />, document.body) : null}
            <p className="signal-hologram-hint" aria-hidden="true">{viewMode === 'activity'
              ? 'Daily work hologram · week by week · color shows competency · click a bright day for submissions'
              : `Peaks are strong · unpractised days fade ${decayPercent}/day · drag to rotate · ⌘/Ctrl + scroll to zoom · hover for details`}</p>
          </div>
        </>
      ) : null}
    </section>
  )
}
