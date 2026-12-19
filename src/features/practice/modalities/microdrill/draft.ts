import type { DraftCardContext, ModalityDraft } from '@/features/practice/submission/submission'
import type { FlowMicroDrill } from '@/features/practice/lib/types'

/** A microdrill answer: the filled template, graded against the stored drill. */
export const microdrillDraft = (
  drill: FlowMicroDrill,
  answer: string,
  timing: { elapsedMs: number },
  context: DraftCardContext,
): ModalityDraft => ({
  modality: 'microdrill',
  card: context.card,
  question: drill.prompt,
  answer,
  reference: drill.solution,
  ...timing,
  exerciseId: drill.id,
  supportLayer: 'none',
})
