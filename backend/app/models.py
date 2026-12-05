from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.contracts.coaching import (  # noqa: F401  (re-exported API schemas)
    FlowAttemptContext,
    GameMode,
    MultipleChoiceCard,
    MultipleChoiceChoice,
    MultipleChoiceDrillsRequest,
    MultipleChoiceDrillsResponse,
    MultipleChoiceSpecimenContext,
    MultipleChoiceSpecimenFocus,
    MultipleChoiceSpecimenFocusLine,
    SkillMapDrillsRequest,
    SkillMapNode,
    SubmissionModality,
    TemplateMode,
)
from app.contracts.evaluation import Evaluation


# ─── Request schemas ───


class InlineCompletionRequest(BaseModel):
    prefix: str = Field(max_length=8000)
    suffix: str = Field(max_length=4000)
    language: str = Field(default="python", max_length=40)
    cardTitle: str = Field(default="", max_length=200)
    prompt: str = Field(default="", max_length=3000)
    llmProvider: str = ""


class InlineCompletionResponse(BaseModel):
    prediction: str = ""


class SubmissionSignals(BaseModel):
    elapsedMs: int = Field(default=0, ge=0)
    evaluation: Evaluation | None = None
    flow: dict[str, Any] | None = None
    modality: dict[str, Any] | None = None


class AttemptCreate(BaseModel):
    cardId: str = Field(min_length=1)
    cardTitle: str | None = None
    question: str | None = None
    categoryTags: list[str] = []
    correctAnswer: str | None = None
    userAnswer: str | None = None
    mode: GameMode
    elapsedMs: int = Field(default=0, ge=0)
    sessionId: str | None = Field(default=None, max_length=80)
    flowRunId: str | None = Field(default=None, max_length=80)
    interactionId: str | None = None
    generatedCardId: str | None = None
    generatedCard: dict[str, Any] | None = None
    multipleChoiceProblemId: str | None = Field(default=None, max_length=80)
    selectedChoiceId: str | None = Field(default=None, max_length=8)
    # The stored microdrill or ladder rung this answers (from its generation response).
    exerciseId: str | None = Field(default=None, max_length=80)
    modality: SubmissionModality | None = None
    liveCoachUsed: bool = False
    activityFormat: Literal["recall", "multiple-choice", "code-completion"] | None = None
    signals: dict[str, Any] = Field(default_factory=dict)
    llmProvider: str = "openai"

    def resolved_tags(self) -> list[str]:
        """Use the card's tags when current clients omit legacy categoryTags."""
        if self.categoryTags:
            return self.categoryTags
        card_tags = (self.generatedCard or {}).get("tags")
        return [str(tag) for tag in card_tags] if isinstance(card_tags, list) else []

    def resolved_modality(self) -> SubmissionModality:
        if self.modality is not None:
            return self.modality
        if self.multipleChoiceProblemId or self.selectedChoiceId or self.activityFormat == "multiple-choice":
            return SubmissionModality.mcq
        if self.exerciseId or self.activityFormat == "code-completion":
            return SubmissionModality.microdrill
        modality_signals = self.signals.get("modality") if isinstance(self.signals, dict) else None
        if isinstance(modality_signals, dict) and modality_signals.get("kind") == "ghost-rep":
            return SubmissionModality.ghost_rep
        return SubmissionModality.total_recall

    def resolved_session_id(self) -> str:
        for value in (self.sessionId, self.flowRunId):
            if value and value.strip():
                return value.strip()
        flow_signals = self.signals.get("flow") if isinstance(self.signals, dict) else None
        if isinstance(flow_signals, dict):
            run_id = flow_signals.get("runId")
            if isinstance(run_id, str) and run_id.strip():
                return run_id.strip()[:80]
        return "0000"


# ─── Response schemas ───


class SessionWeakCard(BaseModel):
    cardId: str = Field(min_length=1)
    cardTitle: str = ""
    elapsedMs: int = Field(default=0, ge=0)


class CoachSessionPlanRequest(BaseModel):
    mode: GameMode = GameMode.main_recall
    questionType: str = ""
    orderType: str = "original"
    attempts: int = Field(default=0, ge=0)
    correctCount: int = Field(default=0, ge=0)
    avgElapsedMs: int = Field(default=0, ge=0)
    weakestCards: list[SessionWeakCard] = []
    llmProvider: str = "openai"


class CoachSessionPlanResponse(BaseModel):
    headline: str
    focusTheme: str
    warmup: str
    mainSet: str
    cooldown: str
    note: str
    llmUsed: bool = False


class CoachProviderDefaultResponse(BaseModel):
    provider: str = "openai"


class PlainEnglishPromptDetail(BaseModel):
    plainEnglish: str = ""
    interviewQuestion: str = ""
    inputExample: str = ""
    outputExample: str = ""
    explanation: str = ""
    brassTacks: str = ""
    leetcodeExamples: list[str] = []


class SkeletonApplicability(BaseModel):
    templateStrength: int = Field(ge=0, le=10)
    applicationAbstraction: int = Field(ge=0, le=10)
    summary: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    timeComplexity: str = Field(min_length=1)


class SkillMapDrillCard(BaseModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    difficulty: str = Field(default="Med.")
    prompt: str = Field(min_length=1)
    explanation: str = ""
    templatePrompts: dict[str, str] = Field(default_factory=dict)
    templateTargets: dict[str, str] = Field(default_factory=dict)
    solution: str = Field(min_length=1)
    missing: str = Field(min_length=1)
    hint: str = ""
    tags: list[str] = []
    plainEnglishPromptDetail: PlainEnglishPromptDetail = Field(default_factory=PlainEnglishPromptDetail)
    skeletonApplicability: SkeletonApplicability | None = None


class SkillMapDrillsResponse(BaseModel):
    drills: list[SkillMapDrillCard]
    llmUsed: bool = False


class CoachPracticeHistoryRequest(BaseModel):
    cardId: str = ""
    algorithms: list[str] = []
    limit: int = Field(default=6, ge=1, le=20)


class CoachPracticeHistoryEntry(BaseModel):
    attemptId: int
    sessionId: str = ""
    interactionId: str = ""
    cardId: str = ""
    cardTitle: str = ""
    question: str = ""
    correctAnswer: str = ""
    userAnswer: str = ""
    successful: bool = False
    signals: SubmissionSignals = Field(default_factory=SubmissionSignals)
    modality: str = SubmissionModality.total_recall.value
    liveCoachUsed: bool = False
    algorithmSlug: str | None = None
    generatedCard: dict[str, Any] = {}
    createdAt: str = ""


class CoachPracticeHistoryResponse(BaseModel):
    summary: dict[str, Any] = {}
    entries: list[CoachPracticeHistoryEntry] = []


FlowStage = Literal["recall", "ghost", "multiple-choice", "microdrill"]
FlowPhase = Literal["establish", "remediate", "consolidate", "challenge", "mastered"]


class FlowControlRequest(BaseModel):
    anchorCardId: str = Field(min_length=1)
    step: int = Field(default=0, ge=0)
    cycle: int = Field(default=0, ge=0)
    deckCardIds: list[str] = Field(default_factory=list)
    completedAnchorIds: list[str] = Field(default_factory=list)


class FlowModalitySummary(BaseModel):
    attempts: int
    successes: int
    latestScore: float
    bestScore: float


class FlowMasterySummary(BaseModel):
    phase: FlowPhase
    proficiency: int
    mastered: bool
    recentAverage: float
    consecutiveSuccesses: int
    successfulModalities: int
    weaknesses: list[str]
    modality: dict[str, FlowModalitySummary]


class FlowGenerationAttempt(BaseModel):
    modality: Literal["total-recall", "ghost-rep", "mcq", "microdrill"]
    successful: bool
    score: float
    weakness: str
    question: str


class FlowGenerationContext(BaseModel):
    phase: FlowPhase
    proficiency: int
    weaknessSummary: str
    recentAttempts: list[FlowGenerationAttempt]


class FlowControlResponse(BaseModel):
    stage: FlowStage
    cycle: int
    nextCardId: str | None = None
    reason: str
    focusSignal: str | None = None
    evidenceCount: int
    mastery: FlowMasterySummary
    generationContext: FlowGenerationContext


class SkillMapGhostRepSegment(BaseModel):
    algorithm: str = ""
    slug: str = ""
    workType: str = "ghost-reps"
    count: int = Field(default=0, ge=0)


class SkillMapGhostRepActivityDay(BaseModel):
    date: str = ""
    total: int = Field(default=0, ge=0)
    ghostRepCount: int = Field(default=0, ge=0)
    multipleChoiceCount: int = Field(default=0, ge=0)
    totalRecallCount: int = Field(default=0, ge=0)
    segments: list[SkillMapGhostRepSegment] = []


class SkillMapGhostRepActivity(BaseModel):
    windowStart: str = ""
    windowEnd: str = ""
    totalGhostReps: int = Field(default=0, ge=0)
    totalMultipleChoice: int = Field(default=0, ge=0)
    totalPerfectRecalls: int = Field(default=0, ge=0)
    workCount: int = Field(default=0, ge=0)
    activeDays: int = Field(default=0, ge=0)
    peakDailyCount: int = Field(default=0, ge=0)
    days: list[SkillMapGhostRepActivityDay] = []


class SkillMapGridAlgorithm(BaseModel):
    algorithm: str = ""
    slug: str = ""


class SkillMapOverviewResponse(BaseModel):
    # The daily work grid's algorithms, in order, and its work per day (Journey).
    algorithms: list[SkillMapGridAlgorithm] = []
    ghostRepActivity: SkillMapGhostRepActivity = SkillMapGhostRepActivity()


class AdminResetPracticeHistoryRequest(BaseModel):
    confirm: str = Field(min_length=1)


class AdminResetPracticeHistoryResponse(BaseModel):
    clearedTables: list[str] = []
    before: dict[str, int] = {}
    after: dict[str, int] = {}


class FlowMicroDrillRequest(BaseModel):
    cardTitle: str
    prompt: str
    target: str = Field(min_length=1)
    focus: str = ""
    rep: int = Field(default=1, ge=1)
    phase: Literal["establish", "remediate", "consolidate", "challenge", "mastered"] = "establish"
    proficiency: int = Field(default=0, ge=0, le=100)
    weaknessSummary: str = ""
    recentAttempts: list[FlowAttemptContext] = Field(default_factory=list, max_length=8)
    # The card's tags; the stored drill is filed under their algorithm.
    tags: list[str] = Field(default_factory=list)
    llmProvider: str = "openai"


class FlowMicroDrillResponse(BaseModel):
    # The stored generated exercise; submit it as exerciseId so the answer is graded against it.
    id: str = ""
    prompt: str
    language: str
    template: str
    solution: str


class SlidingWindowLadderAttempt(BaseModel):
    rungIndex: int = Field(ge=0, le=4)
    successful: bool
    strength: str = Field(default="", max_length=400)
    weakness: str = Field(default="", max_length=400)
    question: str = Field(default="", max_length=500)


class SlidingWindowLadderRequest(BaseModel):
    cardTitle: str = Field(min_length=1, max_length=200)
    cardPrompt: str = Field(default="", max_length=3000)
    cardTarget: str = Field(default="", max_length=8000)
    technique: Literal["fixed", "variable"]
    rungIndex: int = Field(ge=0, le=4)
    rep: int = Field(ge=1, le=10)
    recentAttempts: list[SlidingWindowLadderAttempt] = Field(default_factory=list, max_length=8)
    llmProvider: str = ""


class SlidingWindowLadderResponse(BaseModel):
    # The stored generated exercise; submit it as exerciseId so the answer is graded against it.
    id: str = ""
    rungTitle: str
    question: str
    starterCode: str
    solution: str
    language: str = "python"


# ─── Signal admin (/admin) ───


class SignalDefinitionDraft(BaseModel):
    """A signal as edited on /admin; the service validates it field by field."""

    key: str = Field(default="", max_length=64)
    label: str = ""
    description: str = ""
    scope: str = "general"
    source: str = "jev"
    primitive: str | None = None
    implementation: str | None = None
    instructions: str = ""
    criteria: Any = None
    scoreMap: dict[str, Any] = Field(default_factory=dict)
    role: str = "dimension"
    axis: str | None = None
    appliesWhen: str = "always"
    needsCorrectness: bool = False
    weight: float = 0.0
    displayOrder: int = 0


class SignalDefinitionUpdate(SignalDefinitionDraft):
    version: int


class SignalStatusChange(BaseModel):
    version: int


class SignalDirectiveUpdate(BaseModel):
    instructions: str = ""
    criteria: dict[str, str] = Field(default_factory=dict)
    correctnessWeight: float = 0.6
    # "jev" asks Jev the correctness question; "deterministic" lets the modality's own check decide.
    correctnessSource: str = "jev"
    version: int


class SignalTryRequest(BaseModel):
    """Try a draft against one stored item (a sample) answered with ``answer``.

    MCQ: ``answer`` is a choice id. Code modalities: the code to grade. Ghost reps also take the
    target ``reference`` the rep is typed against."""

    draft: SignalDefinitionDraft
    sampleId: str = Field(min_length=1, max_length=80)
    answer: str = Field(min_length=1, max_length=20_000)
    reference: str = Field(default="", max_length=20_000)


class SignalPreviewRequest(BaseModel):
    draft: SignalDefinitionDraft


class SettingsUpdate(BaseModel):
    value: dict[str, Any]
    version: int = Field(ge=0)
