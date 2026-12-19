import { useEffect, useState, type RefObject } from 'react'
import { errorMessage } from '@/api/client'
import { useHistorySubmissions } from '@/api/queries'
import EvaluationResult from '@/shared/evaluation/EvaluationResult'
import type { Evaluation } from '@/shared/evaluation/evaluation'
import { formatLongCalendarDate } from '@/shared/lib/dailyWork'
import { modalityLabel } from '@/shared/modality'
import ModelCallDetails from '../ModelCallDetails'
import {
  QuestionText,
  SubmissionAnswer,
  type HistorySubmission,
} from '../SubmissionContent'
import SubmissionSignalDetails from '../SubmissionSignalDetails'
import { asRecord, asRecords, formatElapsed, overallScore } from '../traceFormat'

type InspectorTab = 'summary' | 'signals' | 'calls'

const timeFormatter = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })

const modelCallCount = (submission: HistorySubmission) => {
  const evaluation = asRecord(submission.evaluation)
  return (
    asRecords(submission.generationTrace).length
    + asRecords(evaluation.llmTrace).length
    + asRecords(evaluation.jevTrace).length
  )
}

const sliceFractionFor = (index: number, total: number) =>
  total <= 1 ? 1 : 0.92 - (index / (total - 1)) * 0.77

/**
 * Floating holographic HUD drawer showing the submissions behind a clicked 3D column.
 * Reuses the same `/api/history/submissions` TanStack Query cache as Submission Detail below.
 */
export default function TerrainInspector({
  date,
  algorithms,
  algorithmNames,
  panelRef,
  onClose,
  onSliceChange,
  sectionPick = null,
}: {
  date: string
  algorithms: string[]
  algorithmNames: Map<string, string>
  panelRef: RefObject<HTMLElement | null>
  onClose: () => void
  onSliceChange: (sliceFraction: number) => void
  /** The submission whose section was last clicked on the 3D column. */
  sectionPick?: { id: number } | null
}) {
  const query = useHistorySubmissions(date, algorithms)
  const error = query.error ? errorMessage(query.error, 'Unable to load submissions') : ''
  const loaded = !error ? query.data ?? null : null
  const updating = Boolean(loaded) && query.isPlaceholderData
  const submissions = (loaded?.submissions ?? []) as HistorySubmission[]
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [tab, setTab] = useState<InspectorTab>('summary')
  // A section clicked on the column selects its submission, as clicking its pill does.
  const [handledPick, setHandledPick] = useState(sectionPick)
  if (sectionPick !== handledPick) {
    setHandledPick(sectionPick)
    if (sectionPick) {
      setSelectedId(sectionPick.id)
      setTab('summary')
    }
  }

  const activeIndex = Math.max(
    submissions.findIndex((item) => item.id === selectedId),
    0,
  )
  const active = submissions[activeIndex] ?? null
  const sliceFraction = sliceFractionFor(activeIndex, submissions.length)

  useEffect(() => {
    onSliceChange(sliceFraction)
  }, [onSliceChange, sliceFraction])

  // The picked submission's pill can be scrolled out of the rail.
  useEffect(() => {
    if (!sectionPick) return
    panelRef.current?.querySelector('.terrain-inspector-pill-active')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [panelRef, sectionPick])

  const correct = submissions.filter((item) => item.successful).length
  const filterLabel = algorithms.map((slug) => algorithmNames.get(slug) ?? slug).join(', ')
  const score = active ? overallScore(active.evaluation) : null
  const calls = active ? modelCallCount(active) : 0
  const hasEvaluation = Boolean(active && Object.keys(asRecord(active.evaluation)).length)

  const selectSubmission = (submission: HistorySubmission) => {
    setSelectedId(submission.id)
    setTab('summary')
  }

  return (
    <aside
      ref={panelRef}
      className={`terrain-inspector${updating ? ' terrain-inspector-updating' : ''}`}
      aria-label={`Submission inspector for ${formatLongCalendarDate(date)}`}
      aria-busy={Boolean((!loaded || updating) && !error)}
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
      onWheel={(event) => event.stopPropagation()}
    >
      <header className="terrain-inspector-header">
        <div className="terrain-inspector-title-group">
          <p className="terrain-inspector-eyebrow">
            <span>Telemetry</span>
            {filterLabel ? <span className="terrain-inspector-filter-tag">{filterLabel}</span> : null}
          </p>
          <h3 className="terrain-inspector-date">{formatLongCalendarDate(date)}</h3>
          {loaded ? (
            <p className="terrain-inspector-summary">
              {submissions.length} submission{submissions.length === 1 ? '' : 's'}
              {submissions.length ? ` · ${correct} passed` : ''}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          className="terrain-inspector-close"
          aria-label="Close submission inspector"
          onClick={onClose}
        >
          ×
        </button>
      </header>

      {error ? <p className="coach-error terrain-inspector-message" role="alert">{error}</p> : null}
      {!loaded && !error ? <p className="section-meta terrain-inspector-message">Loading submissions…</p> : null}
      {loaded && !submissions.length ? (
        <p className="section-meta terrain-inspector-message">
          {filterLabel ? `No ${filterLabel} submissions on this day.` : 'No submissions recorded on this day.'}
        </p>
      ) : null}

      {active ? (
        <>
          {submissions.length > 1 ? (
            <div className="terrain-inspector-rail" role="group" aria-label="Submissions on this day">
              {submissions.map((submission, index) => {
                const isCurrent = submission.id === active.id
                const itemScore = overallScore(submission.evaluation)
                return (
                  <button
                    key={submission.id}
                    type="button"
                    aria-pressed={isCurrent}
                    className={[
                      'terrain-inspector-pill',
                      submission.successful ? 'terrain-inspector-pill-pass' : 'terrain-inspector-pill-fail',
                      isCurrent ? 'terrain-inspector-pill-active' : '',
                    ].filter(Boolean).join(' ')}
                    onClick={() => selectSubmission(submission)}
                  >
                    <span className="terrain-inspector-pill-dot" aria-hidden="true">
                      {submission.successful ? '✓' : '✗'}
                    </span>
                    <span>#{index + 1}</span>
                    <span className="terrain-inspector-pill-type">{modalityLabel(submission.modality)}</span>
                    {itemScore !== null ? (
                      <span className="terrain-inspector-pill-score">{Math.round(itemScore)}</span>
                    ) : null}
                  </button>
                )
              })}
            </div>
          ) : null}

          <div className="terrain-inspector-active-meta">
            <span className={`history-day-result${active.successful ? ' history-day-result-pass' : ' history-day-result-fail'}`}>
              {active.successful ? '✓ Correct' : '✗ Missed'}
            </span>
            <span className="history-day-badge">{modalityLabel(active.modality)}</span>
            {active.algorithms.map((algorithm) => (
              <span key={algorithm.slug} className="history-day-badge history-day-badge-dim">
                {algorithm.algorithm}
              </span>
            ))}
            <span className="terrain-inspector-time">
              {active.createdAt ? (
                <time dateTime={active.createdAt}>{timeFormatter.format(new Date(active.createdAt))}</time>
              ) : null}
              {formatElapsed(active.elapsedMs) ? <span>{formatElapsed(active.elapsedMs)}</span> : null}
              {score !== null ? <span>{score.toFixed(1)}</span> : null}
            </span>
          </div>

          {active.title ? <h4 className="terrain-inspector-submission-title">{active.title}</h4> : null}

          <div className="terrain-inspector-tabs" role="tablist" aria-label="Submission details">
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'summary'}
              className={`terrain-inspector-tab${tab === 'summary' ? ' terrain-inspector-tab-active' : ''}`}
              onClick={() => setTab('summary')}
            >
              Summary
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'signals'}
              className={`terrain-inspector-tab${tab === 'signals' ? ' terrain-inspector-tab-active' : ''}`}
              onClick={() => setTab('signals')}
            >
              Signals
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'calls'}
              className={`terrain-inspector-tab${tab === 'calls' ? ' terrain-inspector-tab-active' : ''}`}
              onClick={() => setTab('calls')}
            >
              Model calls
              {calls ? <span className="terrain-inspector-tab-count">{calls}</span> : null}
            </button>
          </div>

          <div className="terrain-inspector-body" role="tabpanel">
            {tab === 'summary' ? (
              <div className="terrain-inspector-summary-pane">
                {hasEvaluation ? <EvaluationResult evaluation={active.evaluation as Evaluation} compact /> : null}
                {active.question ? <QuestionText text={active.question} /> : null}
                <SubmissionAnswer submission={active} expanded />
              </div>
            ) : null}
            {tab === 'signals' ? <SubmissionSignalDetails evaluation={active.evaluation} /> : null}
            {tab === 'calls' ? (
              <ModelCallDetails generationTrace={active.generationTrace} evaluation={active.evaluation} />
            ) : null}
          </div>
        </>
      ) : null}
    </aside>
  )
}
