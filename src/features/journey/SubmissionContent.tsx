type HistoryChoice = { id: string; text: string; correct: boolean }

export type HistorySubmission = {
  id: number
  createdAt: string
  modality: string
  title: string
  question: string
  choices: HistoryChoice[]
  userAnswer: string
  correctAnswer: string
  successful: boolean
  elapsedMs: number
  algorithms: { slug: string; algorithm: string }[]
  /** The calendar day it was submitted on (viewer's time zone). */
  date?: string
  evaluation: Record<string, unknown>
  /** The LLM exchanges that generated the MCQ; empty for other modalities and older questions. */
  generationTrace?: Record<string, unknown>[]
}

/** Question text with ``` fenced code shown as code blocks. */
export function QuestionText({ text }: { text: string }) {
  const parts = text.split(/```(?:[a-zA-Z0-9_-]+)?\n?/)
  return (
    <div className="history-day-question">
      {parts.map((part, index) => {
        const trimmed = part.replace(/\n+$/, '')
        if (!trimmed.trim()) return null
        return index % 2 === 1
          ? <pre key={index} className="history-day-code"><code>{trimmed}</code></pre>
          : <p key={index}>{trimmed}</p>
      })}
    </div>
  )
}

export function SubmissionAnswer({ submission, expanded = true }: { submission: HistorySubmission; expanded?: boolean }) {
  if (submission.choices.length) {
    const selectedId = submission.userAnswer.split('.')[0]?.trim()
    return (
      <ol className="history-day-choices" aria-label="Choices">
        {submission.choices.map((choice) => {
          const selected = choice.id === selectedId
          const className = [
            'history-day-choice',
            choice.correct ? 'history-day-choice-correct' : '',
            selected ? 'history-day-choice-selected' : '',
            selected && !choice.correct ? 'history-day-choice-wrong' : '',
          ].filter(Boolean).join(' ')
          return (
            <li key={choice.id} className={className}>
              <span className="history-day-choice-id">{choice.id}</span>
              <span className="history-day-choice-text">{choice.text}</span>
              <span className="history-day-choice-tags">
                {selected ? <span>Chosen</span> : null}
                {choice.correct ? <span>Correct</span> : null}
              </span>
            </li>
          )
        })}
      </ol>
    )
  }
  return (
    <div className="history-day-recall">
      <details open={expanded}>
        <summary>Answer</summary>
        <pre className="history-day-code"><code>{submission.userAnswer || '(empty)'}</code></pre>
      </details>
      {submission.correctAnswer ? (
        <details open={expanded}>
          <summary>Expected</summary>
          <pre className="history-day-code"><code>{submission.correctAnswer}</code></pre>
        </details>
      ) : null}
    </div>
  )
}
