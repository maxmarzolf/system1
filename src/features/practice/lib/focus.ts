import { playlistQuestionsToSkillMap, type PracticePlaylist } from '@/shared/data/playlists'
import type { SkillMapNode } from '@/shared/data/skill-map'
import { patternLabelFromSlug, patternToSlug } from './patterns'

/**
 * What the practice page was asked to drill, read from its URL:
 * `?playlist=`, `?focusPattern=`, or `?focusTag=`.
 * With none of them it is a random core-algorithm deck.
 */
export type PracticeFocus = {
  focusedPatternSlug: string
  focusedTagSlug: string
  focusedPatternLabel: string
  requestedPlaylist: PracticePlaylist | null
  /** Waiting on the served algorithm catalog before a focused pattern can be resolved. */
  focusedCardPending: boolean
  /** The algorithm catalog is in and has no such pattern. */
  focusedCardNotFound: boolean
  requestedSkillMap: SkillMapNode[]
  requestedSkillMapSignature: string
  requestedQuestionType: string
}

export function resolvePracticeFocus({
  searchParams,
  playlists,
  skillMap,
  skillMapResolved,
}: {
  searchParams: URLSearchParams
  playlists: PracticePlaylist[]
  skillMap: SkillMapNode[]
  skillMapResolved: boolean
}): PracticeFocus {
  const param = (name: string) => searchParams.get(name)?.trim() || ''
  const focusedPatternSlug = param('focusPattern')
  const focusedTagSlug = param('focusTag')
  const requestedPlaylistSlug = param('playlist')

  const requestedPlaylist = playlists.find((playlist) => playlist.slug === requestedPlaylistSlug) ?? null
  const focusedPatternNode = skillMap.find((node) => patternToSlug(node.algorithm) === focusedPatternSlug) ?? null
  const patternFocused = Boolean(focusedPatternSlug && !requestedPlaylist)

  const requestedSkillMap = (() => {
    if (requestedPlaylist) return playlistQuestionsToSkillMap(requestedPlaylist)
    if (!focusedPatternNode) return skillMap
    return [focusedPatternNode]
  })()

  return {
    focusedPatternSlug,
    focusedTagSlug,
    focusedPatternLabel: focusedPatternNode?.algorithm ?? patternLabelFromSlug(focusedPatternSlug),
    requestedPlaylist,
    focusedCardPending: patternFocused && !skillMapResolved,
    focusedCardNotFound: patternFocused && skillMapResolved && !focusedPatternNode,
    requestedSkillMap,
    requestedSkillMapSignature: JSON.stringify(requestedSkillMap),
    requestedQuestionType: requestedPlaylist
      ? `playlist:${requestedPlaylist.slug}`
      : focusedTagSlug
        ? `tag:${focusedTagSlug}`
        : focusedPatternSlug
          ? 'skill-map-core-algorithm'
          : 'skill-map',
  }
}
