import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import PracticePage from './PracticePage'
import { ThemeProvider } from '@/app/theme'
import { mockFetch } from '@/test/fetch'
import { evaluation, pressKey, submitKey, typeCode } from '@/test/app'

const SLOW = { timeout: 6000 }

const PATH_SUM_CARD = {
  id: 'core-algorithm-tree_has_path_sum',
  title: 'Root-to-Leaf Path Sum',
  difficulty: 'Easy' as const,
  prompt: 'Carry remaining target down the recursive path.',
  solution: [
    'def tree_has_path_sum(root, target):',
    '    if not root:',
    '        return False',
    '    if not root.left and not root.right:',
    '        return root.val == target',
    '    return tree_has_path_sum(root.left, target - root.val) or tree_has_path_sum(root.right, target - root.val)',
  ].join('\n'),
  missing: '# core algorithm complete',
  hint: 'Carry remaining target down the recursive path.',
  tags: ['skill-map', 'core-algorithm', 'trees'],
}

/**
 * The text of the mounted editor. CodeMirror mounts in an effect just after the panel's label is
 * on the page, so wait for the editor itself; its text is right from the moment it mounts.
 */
const mountedEditorText = async () => {
  const content = await waitFor(() => {
    const element = document.querySelector('.cm-content')
    expect(element).not.toBeNull()
    return element!
  }, SLOW)
  return content.textContent
}

const ADAPTED_PATH_SUM = PATH_SUM_CARD.solution.replaceAll('tree_has_path_sum', 'root_path_sum')

describe('learner target adaptation in ghost reps', () => {
  it('prefills learner signature and ghosts adapted recursive calls after recall miss', async () => {
    const attempts: Record<string, unknown>[] = []
    mockFetch([
      { match: '/api/coach/provider-default', body: { provider: 'openai' } },
      { match: '/api/catalog/playlists', body: { playlists: [] } },
      { match: '/api/skill-map', body: [] },
      { match: '/api/coach/problem-drills', body: { drills: [PATH_SUM_CARD], llmUsed: false } },
      {
        method: 'POST',
        match: '/api/coach/adapt-target',
        body: {
          adaptedTarget: ADAPTED_PATH_SUM,
          adaptedBy: 'naming',
          viable: true,
          namingMap: { tree_has_path_sum: 'root_path_sum' },
          reason: '',
        },
      },
      {
        method: 'POST',
        match: '/api/coach/flow-control',
        respond: () => {
          const latest = attempts.at(-1)
          const stage = !latest ? 'recall' : latest.modality === 'total-recall' ? 'ghost' : 'recall'
          return {
            stage,
            cycle: 1,
            nextCardId: null,
            reason: 'Test flow',
            focusSignal: null,
            evidenceCount: attempts.length,
            mastery: {
              phase: latest ? 'remediate' : 'establish',
              proficiency: 50,
              mastered: false,
              recentAverage: 50,
              consecutiveSuccesses: 0,
              successfulModalities: 1,
              weaknesses: [],
              modality: {},
            },
            generationContext: {
              phase: latest ? 'remediate' : 'establish',
              proficiency: 50,
              weaknessSummary: '',
              recentAttempts: [],
            },
          }
        },
      },
      {
        method: 'POST',
        match: '/api/attempts',
        respond: (_url, init) => {
          const body = JSON.parse(String(init?.body))
          attempts.push(body)
          const successful = body.modality === 'ghost-rep'
          return { saved: true, attemptId: attempts.length, successful, evaluation: evaluation(successful) }
        },
      },
    ])

    render(
      <ThemeProvider>
        <MemoryRouter initialEntries={[{ pathname: '/practice', state: { startFlow: true } }]}>
          <PracticePage />
        </MemoryRouter>
      </ThemeProvider>,
    )

    await screen.findByText('Type the full algorithm from memory', undefined, SLOW)
    expect(await mountedEditorText()).not.toContain('def ')
    typeCode([
      'def root_path_sum(root, target):',
      '    if not root:',
      '        return False',
      '    if not root.left and not root.right:',
    ].join('\n'))
    submitKey()

    await waitFor(() => expect(attempts).toHaveLength(1), SLOW)
    await waitFor(() => expect(document.querySelector('.recall-submit-summary:not(.recall-submit-summary-loading)')).not.toBeNull(), SLOW)

    // Continue into targeted Ghost Rep.
    pressKey('Enter', { metaKey: true })

    // Only lines 5 and 6 should be targeted (line 1 with def root_path_sum stays prefilled).
    expect(await screen.findByText('Type only the 2 targeted lines from memory', undefined, SLOW)).toBeInTheDocument()
    const editorText = await mountedEditorText()
    expect(editorText).toContain('def root_path_sum(root, target):')
    expect(editorText).not.toContain('def tree_has_path_sum')
    expect(editorText).toContain('root_path_sum(root.left, target - root.val)')

    // Complete the adapted ghost rep and verify full adaptedTarget is sent for persistence.
    typeCode(ADAPTED_PATH_SUM)
    submitKey()
    await waitFor(() => expect(attempts).toHaveLength(2), SLOW)
    expect(attempts[1]).toMatchObject({
      modality: 'ghost-rep',
      adaptedTarget: ADAPTED_PATH_SUM,
    })
    expect(String(attempts[1].correctAnswer)).toContain('root_path_sum(root.left')
  }, 30000)
})
