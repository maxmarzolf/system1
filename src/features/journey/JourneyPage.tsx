import { Suspense, lazy, useState } from 'react'
import { errorMessage } from '@/api/client'
import { DEFAULT_JOURNEY_SETTINGS, useJourneySettings, useSkillMapOverview } from '@/api/queries'
import { viewerTimeZone } from '@/shared/lib/dailyWork'
import TopNav from '@/app/TopNav'
import type { DailyWorkActivity, DailyWorkAlgorithm } from './activityGrid'

// three.js is large; load the 3D daily work terrain only when this page renders it.
const DailyWorkTerrain = lazy(() => import('./terrain/DailyWorkTerrain'))

type SkillMapOverview = {
  algorithms: DailyWorkAlgorithm[]
  ghostRepActivity: DailyWorkActivity
}

// The terrain shows a year of daily practice.
const ACTIVITY_DAYS = 365

export default function JourneyPage() {
  const overviewQuery = useSkillMapOverview<SkillMapOverview>(ACTIVITY_DAYS, viewerTimeZone())
  const journeySettingsQuery = useJourneySettings()
  const skillMapOverview = overviewQuery.error ? null : overviewQuery.data ?? null
  const terrainShape = journeySettingsQuery.data?.terrainShape ?? (journeySettingsQuery.isPending ? null : DEFAULT_JOURNEY_SETTINGS.terrainShape)
  const [inspectedDate, setInspectedDate] = useState<string | null>(null)
  const [competencyOpen, setCompetencyOpen] = useState(false)
  const [selectedAlgorithms, setSelectedAlgorithms] = useState<string[]>([])

  const toggleAlgorithm = (slug: string) => {
    setSelectedAlgorithms((current) => (current.includes(slug) ? current.filter((item) => item !== slug) : [...current, slug]))
  }
  const clearAlgorithms = () => {
    setSelectedAlgorithms([])
  }
  // A practised day clicked in Competency HUD: isolate that algorithm on the 3D terrain and inspect that day.
  const openDay = (date: string, slug: string) => {
    setSelectedAlgorithms([slug])
    setCompetencyOpen(false)
    setInspectedDate(date)
  }

  return (
    <div className="app app-history">
      <TopNav pinned />
      <Suspense
        fallback={(
          <section className="signal-hologram" aria-label="Daily work terrain">
            <p className="section-meta signal-hologram-loading">Mapping daily work…</p>
          </section>
        )}
      >
        <DailyWorkTerrain
          activity={terrainShape ? skillMapOverview?.ghostRepActivity : undefined}
          algorithmOrder={skillMapOverview?.algorithms ?? []}
          shape={terrainShape ?? DEFAULT_JOURNEY_SETTINGS.terrainShape}
          inspectedDate={inspectedDate}
          onInspectDate={setInspectedDate}
          selectedAlgorithms={selectedAlgorithms}
          onToggleAlgorithm={toggleAlgorithm}
          onClearAlgorithms={clearAlgorithms}
          competencyOpen={competencyOpen}
          onCompetencyOpenChange={setCompetencyOpen}
          onSelectCompetencyDay={openDay}
          error={overviewQuery.error ? errorMessage(overviewQuery.error, 'Daily work terrain unavailable') : ''}
        />
      </Suspense>
    </div>
  )
}
