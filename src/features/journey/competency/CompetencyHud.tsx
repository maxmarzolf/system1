import { errorMessage } from '@/api/client'
import { useCompetencyTerrain } from '@/api/queries'
import CompetencyStanding from './CompetencyStanding'
import { TREND_CHIP, TREND_LABELS, competencyFill, rankedAlgorithms, trendOf } from './competencyDisplay'

/**
 * Compact live status pill in the hologram's bottom-left dock: shows overall competency,
 * trend, and any free-fall alert at a glance, and toggles the frosted Competency HUD drawer.
 */
export function CompetencyPill({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  const query = useCompetencyTerrain()
  const terrain = query.error ? null : query.data ?? null
  const score = terrain?.overall.competency
  const trend = trendOf(terrain?.overall.trend)
  const freeFallCount = terrain?.algorithms.filter((algorithm) => algorithm.freeFall).length ?? 0

  return (
    <button
      type="button"
      className={`terrain-filter-trigger terrain-competency-trigger${open ? ' terrain-filter-trigger-active' : ''}`}
      aria-expanded={open}
      aria-haspopup="dialog"
      onClick={onToggle}
    >
      {typeof score === 'number' ? (
        <span className="terrain-competency-dot" style={{ background: competencyFill(score) }} aria-hidden="true" />
      ) : null}
      <span>Competency</span>
      {typeof score === 'number' ? (
        <span className="terrain-competency-score">{Math.round(score)}</span>
      ) : null}
      {trend ? (
        <span className={`terrain-competency-trend competency-chip-${TREND_CHIP[trend]}`}>
          {TREND_LABELS[trend]}
        </span>
      ) : null}
      {freeFallCount > 0 ? (
        <span
          className="terrain-competency-alert"
          aria-label={`${freeFallCount} decaying past threshold`}
        >
          !
        </span>
      ) : null}
    </button>
  )
}

/**
 * Floating frosted glass HUD drawer for Competency: overall standing, ranked weakest-first
 * algorithms with inline 3D filter toggles, expandable history graphs, heat strips, and Practise actions.
 */
export default function CompetencyHud({
  onSelect,
  onClose,
  selectedAlgorithms = [],
  onToggleAlgorithm,
}: {
  onSelect: (date: string, slug: string) => void
  onClose: () => void
  selectedAlgorithms?: string[]
  onToggleAlgorithm?: (slug: string) => void
}) {
  const query = useCompetencyTerrain()
  const terrain = query.error ? null : query.data ?? null
  const ranked = terrain ? rankedAlgorithms(terrain) : []
  const decay = terrain ? `${+(terrain.decayPerDay * 100).toFixed(1)}%` : ''

  return (
    <aside
      className="terrain-inspector competency-hud"
      aria-label="Competency by algorithm"
      aria-busy={!terrain && !query.error}
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
      onWheel={(event) => event.stopPropagation()}
    >
      <header className="terrain-inspector-header">
        <div className="terrain-inspector-title-group">
          <p className="terrain-inspector-eyebrow">
            <span>Competency</span>
            {decay ? <span className="terrain-inspector-filter-tag">fade {decay}/day</span> : null}
          </p>
          <p className="competency-section-note">
            Ranked weakest first. Select a row for its history and signals, or click a practised day to inspect its submissions.
          </p>
        </div>
        <button
          type="button"
          className="terrain-inspector-close"
          aria-label="Close competency panel"
          onClick={onClose}
        >
          ×
        </button>
      </header>

      <div className="terrain-inspector-body competency-hud-body">
        {query.error ? (
          <p className="coach-error" role="alert">{errorMessage(query.error, 'Competency unavailable')}</p>
        ) : null}
        {!terrain && !query.error ? <p className="section-meta">Loading competency…</p> : null}
        {terrain && !ranked.length && !terrain.unpractised.length ? (
          <p className="section-meta">No graded answers yet.</p>
        ) : null}
        {terrain && (ranked.length || terrain.unpractised.length) ? (
          <>
            {!ranked.length ? <p className="section-meta">No graded answers yet.</p> : null}
            <CompetencyStanding
              terrain={terrain}
              ranked={ranked}
              onSelect={onSelect}
              selectedAlgorithms={selectedAlgorithms}
              onToggleAlgorithm={onToggleAlgorithm}
            />
          </>
        ) : null}
      </div>
    </aside>
  )
}
