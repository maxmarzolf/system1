import type { CSSProperties } from 'react'
import type { AppTheme } from '@/app/theme'
import MarkdownCodeContent from './MarkdownCodeContent'
import type { MultipleChoiceCard, PracticeMode } from '../lib/types'
import Skeleton from '@/shared/components/Skeleton'

const QUESTION_LINES = ['w95 tall', 'w80', 'w60']

/** The left question panel for MCQ, Recall, and Ghost. */
/** The card's title under the question label, in small type. */
const Topic = ({ topic }: { topic: string }) => <p className="question_topic">TOPIC: {topic}</p>

export default function QuestionPanel({ mode, hasDeck, loading, error, onRetry, mcqCard, question, explanation, topic, syntaxTheme, theme }: {
  mode: PracticeMode
  hasDeck: boolean
  loading: boolean
  error: string
  /** Offered when a flow's targeted MCQ failed to generate. */
  onRetry: (() => void) | null
  mcqCard: MultipleChoiceCard | null
  question: string
  explanation: string | null
  /** The card's title, shown as "TOPIC: …" under the Question or Prompt label. */
  topic: string
  syntaxTheme: Record<string, CSSProperties>
  theme: AppTheme
}) {
  if (mode === 'multiple-choice') {
    return (
      <div className="panel question_panel">
        {!hasDeck ? (
          loading ? (
            <div className="question_section skeleton-group" role="status" aria-label="Generating multiple-choice question">
              <div className="question_content" aria-hidden="true">
                <span className="question_label">Question</span>
              </div>
              <Skeleton lines={QUESTION_LINES} />
            </div>
          ) : (
            <div className="question_section">
              <span className="question_label">Question</span>
              <p className="question_body question_bar">Multiple choice is unavailable right now.</p>
              <p className="hint">{error || 'No question set was returned.'}</p>
              {onRetry && <button type="button" className="secondary" onClick={onRetry}>Retry MCQ</button>}
            </div>
          )
        ) : mcqCard ? (
          <div className="question_section">
            <div className="question_content">
              <span className="question_label">Question</span>
              <Topic topic={topic} />
              <div className="question_body">
                <MarkdownCodeContent text={mcqCard.question} syntaxTheme={syntaxTheme} theme={theme} editorBlocks />
              </div>
            </div>
          </div>
        ) : null}
      </div>
    )
  }

  return (
    <div className="panel question_panel">
      {!hasDeck ? (
        loading ? (
          <div className="question_section skeleton-group" role="status" aria-label="Loading question">
            <span className="question_label" aria-hidden="true">Question</span>
            <Skeleton lines={QUESTION_LINES} />
          </div>
        ) : (
          <div className="question_section">
            <span className="question_label">Question</span>
            <p className="question_body question_bar">The skill-map deck is unavailable right now.</p>
            <p className="hint">{error || 'No drills were returned.'}</p>
          </div>
        )
      ) : (
        <div className="drill-fade-in">
          <div className="question_section">
            <div className="question_content">
              <span className="question_label">Question</span>
              <Topic topic={topic} />
              <p className="question_body">{question}</p>
              {explanation !== null && <p className="hint">{explanation}</p>}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
