import { useEffect, useState } from 'react'

/**
 * What is open around the practice card: Zen mode, the related-problems drawer,
 * the tag list, the header controls and the Ladder.
 */
export function usePracticePanels({ relatedKey }: {
  /** The related drawer closes whenever this changes (a different card or problem set). */
  relatedKey: string
}) {
  const [zen, setZen] = useState(false)
  const [relatedOpen, setRelatedOpen] = useState(false)
  const [relatedFor, setRelatedFor] = useState(relatedKey)
  const [tagsExpanded, setTagsExpanded] = useState(false)
  const [controlsOpen, setControlsOpen] = useState(true)
  const [ladderCardId, setLadderCardId] = useState<string | null>(null)

  if (relatedFor !== relatedKey) {
    setRelatedFor(relatedKey)
    setRelatedOpen(false)
  }

  useEffect(() => {
    if (!zen) return
    const handler = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setZen(false)
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [zen])

  return {
    zen,
    relatedOpen,
    tagsExpanded,
    controlsOpen,
    ladderCardId,
    toggleZen: () => {
      if (!zen) {
        setRelatedOpen(false)
        setTagsExpanded(false)
      }
      setZen((current) => !current)
    },
    toggleRelated: () => {
      setRelatedOpen((open) => !open)
    },
    closeRelated: () => setRelatedOpen(false),
    toggleTags: () => setTagsExpanded((expanded) => !expanded),
    closeTags: () => setTagsExpanded(false),
    toggleControls: () => setControlsOpen((open) => !open),
    toggleLadder: (cardId: string) => {
      setRelatedOpen(false)
      setLadderCardId((current) => (current === cardId ? null : cardId))
    },
    closeLadder: () => setLadderCardId(null),
  }
}

export type PracticePanels = ReturnType<typeof usePracticePanels>
