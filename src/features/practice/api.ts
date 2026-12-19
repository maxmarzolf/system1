/**
 * The practice page's requests: loading and generating decks, building MCQ generation requests,
 * Saving attempts lives in ./submission.
 */
import { api, unwrap } from '@/api/client'
import type { SkillMapNode } from '@/shared/data/skill-map'
import { ALL_CORE_FAMILY_SLUGS } from '@/shared/settings/practiceDeckTuning'
import type { CoreAlgorithmFamilySlug } from '@/shared/settings/practiceDeckTuning'
import type { McqFlowMode, PlaylistOrder } from '@/api/queries'
import type { FlowGenerationContext } from './flow/practiceFlow'
import { getPrimaryPatternTag, patternLabelFromSlug } from './lib/patterns'
import { MULTIPLE_CHOICE_DIFFICULTY, type Flashcard, type MultipleChoiceDrillsRequest, type MultipleChoiceDrillsResponse, type MultipleChoiceSpecimenContext, type PracticeFlowState, type SkillMapDrillsRequest, type SkillMapDrillsResponse } from './lib/types'

// ── Deck loaders. useDecks caches and deduplicates them with TanStack Query. ──

export const requestSkillMapDrills = async (body: SkillMapDrillsRequest) =>
  unwrap(await api.POST('/api/coach/skill-map-drills', { body }), 'Unable to generate skill map drills') as unknown as SkillMapDrillsResponse

export const requestCoreAlgorithmDrills = async (algorithmSlug: string) =>
  unwrap(
    await api.GET('/api/coach/problem-drills/{algorithm_slug}', { params: { path: { algorithm_slug: algorithmSlug } } }),
    'Unable to load core algorithms',
  ) as unknown as SkillMapDrillsResponse

export const requestRandomCoreAlgorithmDrills = async (
  count = 10,
  coreFamiliesOnly = false,
  selectedCoreFamilies: readonly CoreAlgorithmFamilySlug[] = ALL_CORE_FAMILY_SLUGS,
) => unwrap(await api.GET('/api/coach/problem-drills', {
  params: { query: {
    count,
    ...(coreFamiliesOnly ? { coreFamiliesOnly: true } : {}),
    ...(coreFamiliesOnly && selectedCoreFamilies.length < ALL_CORE_FAMILY_SLUGS.length ? { family: [...selectedCoreFamilies] } : {}),
  } },
}), 'Unable to load core algorithms') as unknown as SkillMapDrillsResponse

export const requestCoreAlgorithmDrillsByTag = async (tagSlug: string, count = 10) =>
  unwrap(
    await api.GET('/api/coach/problem-drills', { params: { query: { tag: tagSlug, count } } }),
    'Unable to load tagged core algorithms',
  ) as unknown as SkillMapDrillsResponse

export const requestStaticPlaylistDrills = async (playlistSlug: string, order: PlaylistOrder) =>
  unwrap(
    await api.GET('/api/coach/playlist-drills/{playlist_slug}', {
      params: { path: { playlist_slug: playlistSlug }, query: { order } },
    }),
    'Unable to load static playlist',
  ) as unknown as SkillMapDrillsResponse

export const requestMultipleChoiceDrills = async (body: MultipleChoiceDrillsRequest) =>
  unwrap(
    await api.POST('/api/coach/multiple-choice-drills', { body }),
    'Unable to generate multiple choice questions',
  ) as unknown as MultipleChoiceDrillsResponse

export type AdaptTargetResult = {
  adaptedTarget: string
  adaptedBy: 'none' | 'naming' | 'idiom'
  viable: boolean
  namingMap: Record<string, string>
  reason: string
}

export const requestAdaptTarget = async (body: {
  cardId: string
  cardTitle: string
  prompt: string
  referenceTarget: string
  learnerCode: string
  allowLlm?: boolean
  llmProvider?: string
}): Promise<AdaptTargetResult> => {
  try {
    const result = unwrap(
      await api.POST('/api/coach/adapt-target', {
        body: {
          cardId: body.cardId,
          cardTitle: body.cardTitle,
          prompt: body.prompt,
          referenceTarget: body.referenceTarget,
          learnerCode: body.learnerCode,
          allowLlm: body.allowLlm ?? true,
          llmProvider: body.llmProvider ?? '',
        },
      }),
      'Unable to adapt target',
    ) as Partial<AdaptTargetResult>
    if (result?.adaptedTarget?.trim()) {
      return {
        adaptedTarget: result.adaptedTarget,
        adaptedBy: result.adaptedBy ?? 'none',
        viable: result.viable ?? true,
        namingMap: result.namingMap ?? {},
        reason: result.reason ?? '',
      }
    }
  } catch {
    // Graceful fallback: keep the reference target if adaptation fails or is offline.
  }
  return {
    adaptedTarget: body.referenceTarget,
    adaptedBy: 'none',
    viable: true,
    namingMap: {},
    reason: '',
  }
}

export const requestSkillMapDrillsStream = async (
  body: SkillMapDrillsRequest,
  onDrill: (drill: Flashcard, index: number, total: number) => void,
): Promise<SkillMapDrillsResponse> => {
  const { response } = await api.POST('/api/coach/skill-map-drills-stream', { body, parseAs: 'stream' })
  if (!response.ok || !response.body) throw new Error('Streaming unavailable')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  const drills: Flashcard[] = []

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''

    let eventType = ''
    let eventData = ''
    for (const line of lines) {
      if (line.startsWith('event: ')) {
        eventType = line.slice(7).trim()
      } else if (line.startsWith('data: ')) {
        eventData = line.slice(6)
      } else if (line === '' && eventType && eventData) {
        const parsed = JSON.parse(eventData)
        if (eventType === 'drill') {
          drills.push(parsed.drill as Flashcard)
          onDrill(parsed.drill as Flashcard, parsed.index as number, parsed.total as number)
        } else if (eventType === 'error') {
          throw new Error(parsed.message || 'Stream error')
        }
        eventType = ''
        eventData = ''
      }
    }
  }
  if (drills.length === 0) throw new Error('No drills received')
  return { drills, llmUsed: true }
}

// ── MCQ generation requests ──

/** The card's skill-map entry for generation: its pattern plus the card and up to four tags. */
const cardSkillMap = (algorithm: string, card: { title: string; tags: string[] }): SkillMapNode[] => [{
  algorithm,
  skills: [card.title, ...card.tags.filter((tag) => tag !== 'skill-map').slice(0, 4)],
}]

/** What MCQ generation needs to know about the recall card it starts from. */
export function cardSpecimen(card: Flashcard, prompt: string, target: string): MultipleChoiceSpecimenContext {
  const patternTag = getPrimaryPatternTag(card.tags)
  return {
    cardId: card.id,
    cardTitle: card.title,
    algorithm: patternTag ? patternLabelFromSlug(patternTag) : card.title,
    prompt,
    target,
    tags: card.tags,
  }
}

/** A standalone MCQ set about one card. */
export function multipleChoiceDeckRequest(
  specimen: MultipleChoiceSpecimenContext,
  { count, flowMode, llmProvider }: { count: number; flowMode: McqFlowMode; llmProvider: string },
): MultipleChoiceDrillsRequest {
  return {
    questionType: `skill-map-mcq:card:${flowMode}`,
    count,
    skillMap: cardSkillMap(specimen.algorithm, { title: specimen.cardTitle, tags: specimen.tags }),
    difficulty: MULTIPLE_CHOICE_DIFFICULTY,
    sourceMode: 'card',
    flowMode,
    specimen,
    llmProvider,
  }
}

/** The single MCQ a flow asks for, aimed at the lines missed on the last recall. */
export function flowMultipleChoiceRequest({
  flow,
  card,
  prompt,
  target,
  context,
  llmProvider,
}: {
  flow: PracticeFlowState
  card: Flashcard
  prompt: string
  target: string
  context: FlowGenerationContext
  llmProvider: string
}): MultipleChoiceDrillsRequest {
  const patternTag = getPrimaryPatternTag(card.tags)
  const algorithm = (patternTag ? patternLabelFromSlug(patternTag) : card.title) || 'Algorithm'
  return {
    questionType: `skill-map-mcq:card:progressive:flow-${flow.runId}-step-${flow.step}`,
    count: 1,
    skillMap: cardSkillMap(algorithm, card),
    difficulty: context.phase === 'challenge' || context.phase === 'mastered' ? 'Hard' : MULTIPLE_CHOICE_DIFFICULTY,
    sourceMode: 'card',
    flowMode: 'progressive',
    specimen: {
      cardId: card.id,
      cardTitle: card.title,
      algorithm,
      prompt,
      target,
      tags: card.tags,
      focus: {
        sequenceStage: 'multiple-choice',
        focusSummary: flow.focus.focusSummary,
        missedLines: flow.focus.missedLines,
        ...context,
      },
    },
    llmProvider,
  }
}
