import { useEffect, useMemo, useRef, useState } from 'react'
import { vs, vscDarkPlus } from 'react-syntax-highlighter/dist/esm/styles/prism'
import { FLOW_STAGES, disabledStages, type FlowStage } from './flow/practiceFlow'
import RelatedLeetCodeDrawer from './components/RelatedLeetCodeDrawer'
import { resolveRelatedLeetCodeSet } from '@/shared/data/related-leetcode'
import { loadStoredCodeEditorTuning, saveStoredCodeEditorTuning } from '@/shared/settings/codeEditorTuning'
import { loadStoredPracticeDeckTuning } from '@/shared/settings/practiceDeckTuning'
import { DEFAULT_PRACTICE_SETTINGS, usePracticeSettings } from '@/api/queries'
import { useConfiguredProviderLabel } from '@/shared/lib/llmProviderDefault'
import TopNav from '@/app/TopNav'
import { useTheme } from '@/app/theme'
import SlidingWindowLadder from './modalities/ladder/WindowLadderPanel'
import { slidingWindowTechnique } from './modalities/ladder/windowLadderPlan'
import MicroDrillCard from './modalities/microdrill/MicroDrillCard'
import { buildFlowFocusSummary, buildFlowGhostScaffold, buildFlowGhostTarget, computeLineReview, firstIncompleteGhostLineNumber, toMultipleChoiceFocusLines } from './lib/lineReview'
import { usePracticeFlowControls, usePracticeFlowState, type FlowChange } from './flow/usePracticeFlow'
import { useMultipleChoiceAttempt } from './modalities/mcq/useMultipleChoiceAttempt'
import { useRecallAttempt, type RecallSubmitted } from './modalities/recall/useRecallAttempt'
import { usePracticeHotkeys } from './hooks/usePracticeHotkeys'
import { useMultipleChoiceHotkeys } from './modalities/mcq/useMultipleChoiceHotkeys'
import { usePracticePanels } from './hooks/usePracticePanels'
import { usePracticeFocus } from './hooks/usePracticeFocus'
import MultipleChoicePanel from './modalities/mcq/MultipleChoicePanel'
import QuestionPanel from './components/QuestionPanel'
import RecallPanel from './modalities/recall/RecallPanel'
import type { StuckPivotTarget } from './modalities/recall/LiveAiCoach'
import SubmissionFailureModal from './components/SubmissionFailureModal'
import { useFlowMultipleChoiceDeck, useRecallDeck } from './hooks/useDecks'
import { flowMultipleChoiceRequest, requestAdaptTarget } from './api'
import { submitAnswer, type ModalityDraft } from './submission/submission'
import { mcqDraft } from './modalities/mcq/draft'
import { recallDraft } from './modalities/recall/draft'
import { microdrillDraft } from './modalities/microdrill/draft'
import { ladderDraft } from './modalities/ladder/draft'
import { canContinueFlow, resolvePrimaryAction, type PrimaryActionKind } from './lib/primaryAction'
import { derivePracticeTargets } from './lib/targets'
import { focusMicroDrillInput } from './lib/markdownText'
import { describeCard } from './lib/cardMeta'
import { questionTypeLabel, questionTypeOf } from './lib/questionType'
import { useDoubleTapArrows } from '@/shared/lib/useDoubleTapArrows'
import { INLINE_FEEDBACK_ENABLED, emptySkillMapCard, EMPTY_FLOW_MICRODRILL_ACTION_STATE, type PracticeMode, type SupportLayer, type TemplateMode } from './lib/types'

function PracticePage() {
  const autoStartedDeckRef = useRef<string | null>(null)
  const { theme } = useTheme()
  const { focus: practiceFocus } = usePracticeFocus()
  const [inlineEnabled, setInlineEnabled] = useState(false)
  const flowState = usePracticeFlowState()
  const practiceFlow = flowState.flow
  const flowMicroDrillPrimaryActionRef = useRef<() => void>(() => undefined)

  const configuredProviderLabel = useConfiguredProviderLabel()
  // Always "Auto": an empty provider lets the server use its configured one.
  const requestLlmProvider = ''
  const [codeEditorTuning, setCodeEditorTuning] = useState(() => loadStoredCodeEditorTuning())
  const [practiceDeckTuning] = useState(loadStoredPracticeDeckTuning)
  const syntaxTheme = theme === 'light-high-contrast' ? vs : vscDarkPlus
  // Playlist order and disabled modalities are server settings (/admin).
  const practiceSettingsQuery = usePracticeSettings()
  const practiceSettings = practiceSettingsQuery.data ?? DEFAULT_PRACTICE_SETTINGS
  // Modalities switched off on /admin are never offered: not as a Flow stage or the ladder.
  const disabledModalities = practiceSettings.disabledModalities
  const offStages = useMemo(() => disabledStages(disabledModalities), [disabledModalities])
  const flowStageContentRef = useRef<HTMLDivElement | null>(null)
  const { focusedCardPending, focusedCardNotFound } = practiceFocus
  const recallDeck = useRecallDeck(practiceFocus, practiceSettings.playlistOrder, requestLlmProvider, practiceDeckTuning.coreFamiliesOnly, practiceDeckTuning.selectedCoreFamilies)
  const filteredDeck = recallDeck.deck
  const skillMapLoading = recallDeck.loading
  const currentTemplateMode: TemplateMode = 'algorithm'

  useEffect(() => {
    saveStoredCodeEditorTuning(codeEditorTuning)
  }, [codeEditorTuning])

  const card = (practiceFlow ? filteredDeck.find(item => item.id === practiceFlow.anchorCardId) : filteredDeck[0]) ?? filteredDeck[0] ?? emptySkillMapCard
  const ladderTechnique = slidingWindowTechnique(card)
  const { practiceTarget, inlineTaskProgression, practicePrompt } = useMemo(() => derivePracticeTargets(card), [card])
  const effectivePracticeTarget = practiceFlow?.adaptedTarget?.trim() || practiceTarget
  const flowMcqDeck = useFlowMultipleChoiceDeck(
    practiceFlow?.stage === 'multiple-choice'
      ? flowMultipleChoiceRequest({ flow: practiceFlow, card, prompt: practicePrompt, target: effectivePracticeTarget, context: flowState.generationContext, llmProvider: requestLlmProvider })
      : null,
    practiceFlow ? { runId: practiceFlow.runId, step: practiceFlow.step } : null,
  )
  const flowMultipleChoiceDeck = flowMcqDeck.deck
  const flowMultipleChoiceCard = flowMultipleChoiceDeck[0] ?? null
  const isFlowActive = practiceFlow !== null
  const currentPracticeMode: PracticeMode = practiceFlow?.stage === 'multiple-choice' ? 'multiple-choice' : 'recall'
  const effectiveSupportLayer: SupportLayer = practiceFlow?.stage === 'ghost' ? 'ghost-reps' : 'none'
  const activeCardId = currentPracticeMode === 'multiple-choice' ? flowMultipleChoiceCard?.id ?? '' : card.id
  const skeletonReference = card.skeletonApplicability ?? null

  const flowGhostTarget = useMemo(
    () => buildFlowGhostTarget(practiceFlow?.focus.missedLines ?? []),
    [practiceFlow]
  )
  const flowGhostScaffold = useMemo(
    () => buildFlowGhostScaffold(effectivePracticeTarget, practiceFlow?.focus.missedLines ?? []),
    [practiceFlow, effectivePracticeTarget]
  )
  const activeRecallTarget = practiceFlow?.stage === 'ghost' && flowGhostTarget ? flowGhostTarget : effectivePracticeTarget

  const hasRecallDeck = filteredDeck.length > 0
  const hasMultipleChoiceDeck = flowMultipleChoiceDeck.length > 0
  const hasDeck = currentPracticeMode === 'multiple-choice' ? hasMultipleChoiceDeck : hasRecallDeck
  const cardMeta = describeCard({
    card,
    mcqCard: flowMultipleChoiceCard,
    mode: currentPracticeMode,
    flow: practiceFlow,
    inlineEnabled,
    hasDeck,
  })
  const activeDeck = currentPracticeMode === 'multiple-choice' ? flowMcqDeck : recallDeck
  const activeLoading = activeDeck.loading
  const activeError = activeDeck.error
  const isGhostRepsEnabled = effectiveSupportLayer === 'ghost-reps'
  const recall = useRecallAttempt({
    blocked: !hasDeck,
    active: currentPracticeMode === 'recall',
    flowFocus: practiceFlow?.focus ?? null,
    ghostStage: practiceFlow?.stage === 'ghost',
    ghostScaffold: flowGhostScaffold,
    adaptedTarget: practiceFlow?.adaptedTarget ?? null,
    supportLayer: effectiveSupportLayer,
    inlineEnabled,
    target: activeRecallTarget,
    templateMode: currentTemplateMode,
    historyKey: cardMeta.recallHistoryKey,
    providerLabel: configuredProviderLabel,
    save: (payload) => submit(recallDraft(payload, { ...cardContext, question: practicePrompt })),
    flowVersion: flowState.versionRef,
    onSubmitted: (result) => handleRecallSubmitted(result),
  })
  const mainPhase = recall.phase
  const currentInlineTask = inlineEnabled && mainPhase === 'typing' && !isGhostRepsEnabled
    ? inlineTaskProgression[recall.inlineTaskProgress]
    : undefined
  const flowMcq = useMultipleChoiceAttempt()
  const mcqView = flowMcq.viewOf(flowMultipleChoiceCard)
  const flowControls = usePracticeFlowControls(flowState, {
    card,
    deck: filteredDeck,
    canStart: hasRecallDeck && offStages.length < FLOW_STAGES.length,
    onChange: (change) => handleFlowChange(change),
  })

  // Every entry into Practice automatically starts Coach's adaptive Flow once the deck and settings are ready.
  const deckKey = hasRecallDeck ? `${recallDeck.loadedAt}:${filteredDeck[0]?.id ?? ''}` : null
  useEffect(() => {
    if (!deckKey) {
      autoStartedDeckRef.current = null
      return
    }
    if (autoStartedDeckRef.current === deckKey || skillMapLoading || focusedCardPending || focusedCardNotFound || practiceSettingsQuery.isPending) return
    if (offStages.length >= FLOW_STAGES.length) return
    autoStartedDeckRef.current = deckKey
    void flowControls.start()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deckKey, skillMapLoading, focusedCardPending, focusedCardNotFound, practiceSettingsQuery.isPending, offStages.length])

  // If the current Flow stage was switched off on /admin, jump to the first enabled stage (or stop if none remain).
  useEffect(() => {
    if (!practiceFlow || !offStages.includes(practiceFlow.stage)) return
    const next = FLOW_STAGES.find((stage) => !offStages.includes(stage))
    if (next) void flowControls.activateStage(next)
    else flowControls.stop()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [practiceFlow?.stage, offStages])

  const targetedGhostLineCount = practiceFlow?.focus.missedLines.filter((line) => line.expected.trim().length > 0).length ?? 0
  const relatedLeetCodeSet = useMemo(
    () => currentPracticeMode === 'recall'
      ? resolveRelatedLeetCodeSet({
          title: card.title,
          examples: card.plainEnglishPromptDetail?.leetcodeExamples ?? [],
        })
      : null,
    [card.plainEnglishPromptDetail?.leetcodeExamples, card.title, currentPracticeMode]
  )

  const panels = usePracticePanels({
    relatedKey: `${card.id}:${relatedLeetCodeSet?.heading ?? ''}`,
  })
  const ladderActive = panels.ladderCardId === card.id && ladderTechnique !== null && !disabledModalities.includes('ladder')

  /**
   * Every modality submits the same way: it describes its answer as a draft, the page adds the
   * flow context and provider. Flow control reads the saved result when choosing the next step.
   */
  const submit = async (draft: ModalityDraft, { inFlow = true } = {}) => {
    const flowSignals = inFlow ? flowState.signals() ?? null : null
    const saved = await submitAnswer({ ...draft, flowSignals, llmProvider: requestLlmProvider })
    return saved
  }
  const cardContext = { card }

  const resetPerCardInteraction = () => {
    recall.reset()
    flowMcq.resetCard()
    panels.closeTags()
  }

  /** Reset the card on screen whenever the flow starts, moves or stops. */
  const handleFlowChange = (change: FlowChange) => {
    if (change === 'start') panels.closeLadder()
    flowMcq.resetAll(false)
    resetPerCardInteraction()
  }

  /** Put the cursor in a newly selected Recall or Ghost editor. */
  const focusStageEditor = (toStage: FlowStage) => {
    if (toStage !== 'recall' && toStage !== 'ghost') return
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
      const firstTargetLine = toStage === 'ghost'
        ? firstIncompleteGhostLineNumber(flowGhostScaffold, practiceFlow?.focus.missedLines ?? [])
        : null
      if (firstTargetLine) recall.editorRef.current?.focusLine(firstTargetLine)
      else recall.editorRef.current?.focusEnd()
    }))
  }

  const toggleInlineHelper = () => {
    if (!INLINE_FEEDBACK_ENABLED) return
    setInlineEnabled((prev) => !prev)
    if (mainPhase !== 'preview') {
      resetPerCardInteraction()
      if (practiceFlow?.stage === 'recall') recall.start()
    }
  }

  useEffect(() => {
    resetPerCardInteraction()
    if (practiceFlow?.stage === 'recall' || practiceFlow?.stage === 'ghost') {
      recall.start()
      focusStageEditor(practiceFlow.stage)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeCardId, currentPracticeMode, practiceFlow?.cycle, practiceFlow?.stage, practiceFlow?.step])

  const toggleAiCompletion = () => {
    setCodeEditorTuning((prev) => ({ ...prev, aiCompletion: !prev.aiCompletion }))
  }

  const handleRecallSubmitted = async ({ sound, lineReviews, submittedCode }: RecallSubmitted) => {
    if (!practiceFlow || practiceFlow.stage !== 'recall') return
    const initialMissed = toMultipleChoiceFocusLines(lineReviews)
    const initialFocus = { sequenceStage: 'recall' as const, focusSummary: buildFlowFocusSummary(card.title, initialMissed), missedLines: initialMissed }
    if (sound && submittedCode.trim()) {
      const nextAdapted = submittedCode.trim() !== practiceTarget.trim() ? submittedCode.trim() : null
      flowState.setFocus(initialFocus, nextAdapted)
      return
    }
    if (!submittedCode.trim()) {
      flowState.setFocus(initialFocus)
      return
    }
    const flowVersion = flowState.versionRef.current
    const adapted = await requestAdaptTarget({
      cardId: card.id,
      cardTitle: card.title,
      prompt: practicePrompt,
      referenceTarget: effectivePracticeTarget,
      learnerCode: submittedCode,
      allowLlm: true,
      llmProvider: requestLlmProvider,
    })
    if (flowState.versionRef.current !== flowVersion) return
    const targetCode = adapted.adaptedTarget.trim() || effectivePracticeTarget
    const { reviews } = computeLineReview(targetCode, submittedCode)
    const adaptedMissed = toMultipleChoiceFocusLines(reviews)
    const nextAdapted = targetCode !== practiceTarget ? targetCode : null
    flowState.setFocus(
      { sequenceStage: 'recall', focusSummary: buildFlowFocusSummary(card.title, adaptedMissed), missedLines: adaptedMissed },
      nextAdapted,
    )
  }

  const availableStuckPivots = useMemo<StuckPivotTarget[]>(
    () => (['ghost', 'microdrill', 'multiple-choice'] as StuckPivotTarget[]).filter((stage) => !offStages.includes(stage)),
    [offStages],
  )

  const stuckPivotingRef = useRef(false)
  const handleStuckPivot = async (targetStage: StuckPivotTarget, frontierLine: number) => {
    if (stuckPivotingRef.current) return
    stuckPivotingRef.current = true
    try {
      const learnerInput = recall.input
      const adapted = learnerInput.trim()
        ? await requestAdaptTarget({
            cardId: card.id,
            cardTitle: card.title,
            prompt: practicePrompt,
            referenceTarget: effectivePracticeTarget,
            learnerCode: learnerInput,
            allowLlm: true,
            llmProvider: requestLlmProvider,
          })
        : { adaptedTarget: effectivePracticeTarget, adaptedBy: 'none' as const, viable: true, namingMap: {}, reason: '' }
      const targetCode = adapted.adaptedTarget.trim() || effectivePracticeTarget
      const { reviews } = computeLineReview(targetCode, learnerInput)
      let missedLines = toMultipleChoiceFocusLines(reviews)
      if (missedLines.length === 0) {
        const refLines = targetCode.replace(/\r\n/g, '\n').split('\n')
        const expected = (refLines[frontierLine - 1] ?? '').trimEnd()
        if (expected.trim()) {
          missedLines = [{ lineNumber: frontierLine, expected, actual: '', status: 'missing' }]
        }
      }
      const focus = {
        sequenceStage: 'recall' as const,
        focusSummary: buildFlowFocusSummary(card.title, missedLines),
        missedLines,
      }
      const nextAdapted = targetCode !== practiceTarget ? targetCode : null
      await flowControls.activateStage(targetStage, focus, nextAdapted)
    } finally {
      stuckPivotingRef.current = false
    }
  }

  const submitMultipleChoice = async () => {
    const mcqCard = flowMultipleChoiceCard
    if (currentPracticeMode !== 'multiple-choice' || !mcqCard || !hasDeck) return
    await flowMcq.submit(
      mcqCard,
      (selectedChoice, elapsedMs) => submit(mcqDraft(mcqCard, selectedChoice.id, { elapsedMs })),
    )
  }

  const latestSubmittedAttempt = recall.latest
  const latestSubmittedWasGhostRep = latestSubmittedAttempt?.supportLayer === 'ghost-reps'
  const totalRecallEvaluationPending = currentPracticeMode === 'recall'
    && mainPhase === 'typing'
    && recall.evaluating
    && effectiveSupportLayer !== 'ghost-reps'
  const flowMicroDrillActionKey = practiceFlow?.stage === 'microdrill'
    ? `${practiceFlow.runId}-${practiceFlow.step}`
    : ''
  const primaryActionState = {
    ladderActive,
    flowStage: practiceFlow?.stage ?? null,
    microDrill: flowState.microDrillAction.interactionKey === flowMicroDrillActionKey
      ? flowState.microDrillAction
      : EMPTY_FLOW_MICRODRILL_ACTION_STATE,
    hasDeck,
    practiceMode: currentPracticeMode,
    mainPhase,
    stageSubmitted: recall.stageSubmitted,
    coachLoading: recall.evaluating,
    mcqSubmitted: mcqView.submitted,
    mcqSelected: Boolean(mcqView.selectedChoice),
    mcqGrading: flowMcq.grading,
    hasAnsweredCurrent: false,
    sessionFinished: false,
    latestSubmittedWasGhostRep,
    recallEvaluationPending: totalRecallEvaluationPending,
    recallInputEmpty: recall.submissionInput.trim().length === 0,
    mainCloseEnough: recall.closeEnough,
  }
  const primaryCardAction = resolvePrimaryAction(primaryActionState)
  const primaryActionHandlers: Record<PrimaryActionKind, () => void> = {
    'microdrill-submit': () => flowMicroDrillPrimaryActionRef.current(),
    'mcq-submit': () => void submitMultipleChoice(),
    'recall-start': recall.start,
    'recall-submit': () => void recall.submit(),
    'ghost-repeat': recall.repeat,
    'recall-revise': recall.revise,
  }

  usePracticeHotkeys({
    onSubmitKey: () => {
      if (!primaryCardAction || primaryCardAction.disabled) return
      primaryActionHandlers[primaryCardAction.kind]()
    },
    onContinueKey: () => {
      if (!canContinueFlow(primaryActionState)) return false
      void flowControls.advance()
      return true
    },
    recallActive: currentPracticeMode === 'recall',
    inlineAvailable: currentPracticeMode === 'recall' && !isGhostRepsEnabled,
    onToggleAiCompletion: toggleAiCompletion,
    onToggleInline: toggleInlineHelper,
    onRevealMcqFeedback: () => {
      if (currentPracticeMode !== 'multiple-choice' || !mcqView.submitted || mcqView.correct) return false
      flowMcq.revealIncorrectFeedback(flowMultipleChoiceCard)
      return true
    },
  })

  useMultipleChoiceHotkeys({
    enabled: currentPracticeMode === 'multiple-choice' && !mcqView.submitted,
    choiceIds: flowMultipleChoiceCard?.choices.map((choice) => choice.id) ?? [],
    onChoose: flowMcq.select,
  })

  const microDrillEditorReady = practiceFlow?.stage === 'microdrill'
    && flowState.microDrillAction.interactionKey === flowMicroDrillActionKey
    && flowState.microDrillAction.ready
    && !flowState.microDrillAction.submitted

  useEffect(() => {
    if (!microDrillEditorReady) return
    const frame = window.requestAnimationFrame(() => focusMicroDrillInput(flowStageContentRef.current))
    return () => window.cancelAnimationFrame(frame)
  }, [microDrillEditorReady, flowMicroDrillActionKey])

  const questionType = questionTypeOf(currentPracticeMode, effectiveSupportLayer)
  // Every modified double arrow switches modality inside the active Flow.
  useDoubleTapArrows(['ArrowUp', 'ArrowLeft', 'ArrowRight', 'ArrowDown'], (key) => {
    const stage: FlowStage = key === 'ArrowUp' ? 'recall'
      : key === 'ArrowLeft' ? 'microdrill'
        : key === 'ArrowRight' ? 'ghost'
          : 'multiple-choice'
    if (offStages.includes(stage)) return
    if (ladderActive) panels.closeLadder()
    void flowControls.activateStage(stage)
  })

  const everyFlowStageOff = !ladderActive && offStages.length === FLOW_STAGES.length

  const stage = ladderActive && ladderTechnique ? (
    <SlidingWindowLadder
      key={card.id}
      cardId={card.id}
      cardTitle={card.title}
      cardPrompt={practicePrompt}
      cardTarget={effectivePracticeTarget}
      technique={ladderTechnique}
      provider={requestLlmProvider}
      theme={theme}
      onClose={panels.closeLadder}
      onSave={(question, answer, elapsedMs) => submit(
        ladderDraft(question, answer, { elapsedMs }, cardContext),
        { inFlow: false },
      )}
    />
  ) : everyFlowStageOff ? (
    <p className="flow-submit-error" role="status">
      Total recall, ghost reps, multiple choice and microdrills are switched off in /admin.
    </p>
  ) : practiceFlow?.stage === 'microdrill' ? (
    <MicroDrillCard
      key={flowMicroDrillActionKey}
      title={card.title} prompt={practicePrompt} target={effectivePracticeTarget} tags={card.tags}
      focus={practiceFlow.focus.focusSummary} rep={practiceFlow.step + 1}
      context={flowState.generationContext}
      provider={requestLlmProvider} theme={theme} syntaxTheme={syntaxTheme}
      actionKey={flowMicroDrillActionKey}
      primaryActionRef={flowMicroDrillPrimaryActionRef}
      onPrimaryActionStateChange={flowState.setMicroDrillAction}
      onSave={(drill, answer, elapsedMs) => submit(microdrillDraft(drill, answer, { elapsedMs }, cardContext))}
    />
  ) : (
    <div className="card-grid">
      <QuestionPanel
        mode={currentPracticeMode}
        hasDeck={hasDeck}
        loading={activeLoading}
        error={activeError}
        onRetry={currentPracticeMode === 'multiple-choice' ? flowMcqDeck.retry : null}
        mcqCard={flowMultipleChoiceCard}
        question={practicePrompt}
        explanation={skeletonReference ? skeletonReference.explanation : null}
        topic={cardMeta.headerTitle}
        syntaxTheme={syntaxTheme}
        theme={theme}
      />
      {currentPracticeMode === 'multiple-choice' ? (
        <MultipleChoicePanel
          hasDeck={hasDeck}
          loading={activeLoading}
          error={activeError}
          card={flowMultipleChoiceCard}
          attempt={flowMcq}
          locked={false}
          syntaxTheme={syntaxTheme}
        />
      ) : (
        <RecallPanel
          hasDeck={hasDeck}
          loading={activeLoading}
          error={activeError}
          attempt={recall}
          target={effectivePracticeTarget}
          theme={theme}
          tuning={codeEditorTuning}
          ghostReps={isGhostRepsEnabled}
          ghostScriptEnabled={practiceSettingsQuery.data?.ghostScriptEnabled === true}
          ghostStageLines={practiceFlow?.stage === 'ghost' && targetedGhostLineCount > 0 ? targetedGhostLineCount : null}
          inlineEnabled={inlineEnabled}
          inlineTask={currentInlineTask}
          inFlow={isFlowActive}
          locked={false}
          evaluating={totalRecallEvaluationPending}
          aiCompletion={{ cardId: card.id, cardTitle: card.title, prompt: practicePrompt, provider: requestLlmProvider, historyKey: cardMeta.recallHistoryKey, tags: card.tags }}
          availablePivots={availableStuckPivots}
          onStuckPivot={handleStuckPivot}
        />
      )}
    </div>
  )

  return (
    <div className={['app', panels.relatedOpen && relatedLeetCodeSet ? 'app-side-drawer-open' : '', panels.zen ? 'app-zen-mode' : ''].filter(Boolean).join(' ')}>
      {recall.failure && <SubmissionFailureModal failure={recall.failure} onClose={recall.dismissFailure} />}
      <TopNav questionType={questionTypeLabel(questionType, practiceFlow?.stage ?? null)} practiceHistoryHref={cardMeta.historyHref} />

      {focusedCardNotFound || focusedCardPending ? (
        <div className="card-shell">
          <section className="card">
            <div
              className={focusedCardNotFound ? 'flow-stage-stack flow-stage-stack-not-found' : 'flow-stage-stack'}
              role={focusedCardNotFound ? 'status' : undefined}
              aria-busy={focusedCardPending || undefined}
            >
              {focusedCardNotFound && 'Card not Found'}
            </div>
          </section>
        </div>
      ) : (
        <div className={['card-shell', currentPracticeMode === 'multiple-choice' ? 'card-shell-mcq' : '', relatedLeetCodeSet ? 'card-shell-has-drawer' : ''].filter(Boolean).join(' ')}>
          <section className="card">
            <div className="flow-stage-stack">
              <div ref={flowStageContentRef} className="flow-stage-content">
                {flowState.recommendationError && <p className="flow-submit-error" role="alert">{flowState.recommendationError}</p>}
                {isFlowActive && recall.error && mainPhase === 'typing' && <p className="flow-submit-error" role="alert">{recall.error}</p>}
                {stage}
              </div>
            </div>
          </section>
          {relatedLeetCodeSet && (
            <RelatedLeetCodeDrawer relatedSet={relatedLeetCodeSet} open={panels.relatedOpen} onClose={panels.closeRelated} />
          )}
        </div>
      )}
    </div>
  )
}

export default PracticePage
