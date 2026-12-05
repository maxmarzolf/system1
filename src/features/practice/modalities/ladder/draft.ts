import type { DraftCardContext, ModalityDraft } from '@/features/practice/submission/submission'
import type { LadderQuestion } from './WindowLadderPanel'

/** A Ladder rung answer, graded against the stored rung (which knows its technique, rung and rep). */
export const ladderDraft = (
  question: LadderQuestion,
  answer: string,
  timing: { elapsedMs: number },
  context: DraftCardContext,
): ModalityDraft => ({
  modality: 'ladder',
  card: context.card,
  question: question.question,
  answer,
  reference: question.solution,
  ...timing,
  exerciseId: question.id,
  supportLayer: 'none',
})
