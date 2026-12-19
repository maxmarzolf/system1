import { storedSetting } from '../lib/storedSetting'

export const CORE_ALGORITHM_FAMILIES = [
  { slug: 'sliding-window', name: 'Sliding Window' },
  { slug: 'two-pointers', name: 'Two Pointers' },
  { slug: 'binary-search', name: 'Binary Search' },
  { slug: 'trees', name: 'Trees' },
  { slug: 'graphs', name: 'Graphs' },
  { slug: 'backtracking', name: 'Backtracking' },
  { slug: 'dynamic-programming', name: 'Dynamic Programming' },
  { slug: 'heap', name: 'Heap / Priority Queue' },
  { slug: 'union-find', name: 'Union Find' },
  { slug: 'intervals', name: 'Intervals' },
  { slug: 'prefix-sums', name: 'Prefix Sums' },
  { slug: 'monotonic-stack', name: 'Monotonic Stack' },
  { slug: 'stacks-queues', name: 'Stacks / Queues' },
  { slug: 'linked-lists', name: 'Linked Lists' },
  { slug: 'matrix-grid', name: 'Matrix / Grid' },
  { slug: 'trie', name: 'Trie' },
  { slug: 'sorting', name: 'Sorting' },
] as const

export type CoreAlgorithmFamilySlug = (typeof CORE_ALGORITHM_FAMILIES)[number]['slug']
export const ALL_CORE_FAMILY_SLUGS: CoreAlgorithmFamilySlug[] = CORE_ALGORITHM_FAMILIES.map(({ slug }) => slug)

export type PracticeDeckTuning = {
  coreFamiliesOnly: boolean
  selectedCoreFamilies: CoreAlgorithmFamilySlug[]
}

export const PRACTICE_DECK_TUNING_STORAGE_KEY = 'system1-practice-deck-v1'

export const defaultPracticeDeckTuning: PracticeDeckTuning = {
  coreFamiliesOnly: false,
  selectedCoreFamilies: ALL_CORE_FAMILY_SLUGS,
}

export const practiceDeckTuningSetting = storedSetting<PracticeDeckTuning>(
  PRACTICE_DECK_TUNING_STORAGE_KEY,
  defaultPracticeDeckTuning,
  (parsed) => {
    const selectedCoreFamilies = Array.isArray(parsed.selectedCoreFamilies)
      ? CORE_ALGORITHM_FAMILIES.filter(({ slug }) => parsed.selectedCoreFamilies?.includes(slug)).map(({ slug }) => slug)
      : []
    return {
      coreFamiliesOnly: typeof parsed.coreFamiliesOnly === 'boolean'
        ? parsed.coreFamiliesOnly
        : defaultPracticeDeckTuning.coreFamiliesOnly,
      selectedCoreFamilies: selectedCoreFamilies.length > 0 ? selectedCoreFamilies : ALL_CORE_FAMILY_SLUGS,
    }
  },
)

export const loadStoredPracticeDeckTuning = practiceDeckTuningSetting.load
