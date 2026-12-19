"""Response schemas for endpoints that used to return untyped dicts.

Every route declares a ``response_model``, so the OpenAPI document describes every
payload and the frontend types are generated from it (``npm run gen:api``).
Models allow extra fields so a new field from a service is passed through rather
than silently dropped; declare it here to make it part of the contract.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.evaluation import Evaluation


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class HealthResponse(ApiModel):
    ok: bool


# ─── Attempts and history ───


class AttemptSubmitResponse(ApiModel):
    saved: bool
    attemptId: int | None = None
    successful: bool
    evaluation: Evaluation
    feedbackUnavailable: dict[str, Any] | None = None


class HistoryChoice(ApiModel):
    id: str
    text: str
    correct: bool


class HistoryAlgorithm(ApiModel):
    slug: str
    algorithm: str


class HistorySubmission(ApiModel):
    id: int
    createdAt: str
    modality: str
    title: str
    question: str
    choices: list[HistoryChoice]
    userAnswer: str
    correctAnswer: str
    successful: bool
    elapsedMs: int
    algorithms: list[HistoryAlgorithm]
    # The calendar day (in the requested time zone) it was submitted on.
    date: str
    # The stored evaluation exactly as saved (see app.contracts.evaluation); {} when none.
    evaluation: dict[str, Any]
    flow: dict[str, Any]
    # The LLM exchanges that generated the MCQ (prompt, payload, reply, usage, timing); [] otherwise.
    generationTrace: list[dict[str, Any]] = []


class HistorySubmissionsResponse(ApiModel):
    # The day asked for, or null when only algorithms were.
    date: str | None
    # The algorithm slugs asked for (deduplicated); empty for every algorithm.
    algorithms: list[str]
    submissions: list[HistorySubmission]


class CompetencySignal(ApiModel):
    key: str
    label: str
    average: float
    answers: int


class CompetencyOverallDay(ApiModel):
    date: str
    competency: float


class CompetencyOverall(ApiModel):
    # Today's overall competency; null before any graded answer.
    competency: float | None
    # Points gained or lost since a week ago, and its band: improving | maintaining | regressing.
    weekChange: float | None
    trend: str | None
    days: list[CompetencyOverallDay]


class UnpractisedAlgorithm(ApiModel):
    slug: str
    name: str


class CompetencyAlgorithm(ApiModel):
    slug: str
    name: str
    answers: int
    # Today's competency (decayed since the last practice).
    competency: float
    lastPractised: str
    # The last practised day's average, before any decay.
    lastAverage: float
    daysSince: int
    # strong | learn (was never strong) | review (was strong, has decayed)
    standing: str
    # Decaying for more than freeFallDays days.
    freeFall: bool
    # The signals with the highest and lowest all-time average for this algorithm (up to 3 each).
    strongestSignals: list[CompetencySignal]
    weakestSignals: list[CompetencySignal]


class CompetencyCell(ApiModel):
    algorithm: str
    date: str
    competency: float
    # Practised that day; otherwise the competency is the last practised day's, decayed.
    observed: bool
    answers: int
    signals: int
    # That day's average across every scored signal; null on days without practice.
    average: float | None
    lastPractised: str
    standing: str


class CompetencyTerrainResponse(ApiModel):
    decayPerDay: float
    freeFallDays: int
    # The average of every practised algorithm's competency, per day.
    overall: CompetencyOverall
    algorithms: list[CompetencyAlgorithm]
    # Known algorithms and playlists with no graded answers yet, in catalog order.
    unpractised: list[UnpractisedAlgorithm]
    days: list[str]
    cells: list[CompetencyCell]


# ─── Catalog ───


class PlaylistQuestion(ApiModel):
    title: str
    coreShape: str
    methods: list[str]


class PlaylistCatalogEntry(ApiModel):
    slug: str
    title: str
    description: str
    showOnSkillMap: bool
    staticDeck: bool
    questions: list[PlaylistQuestion]


class PlaylistCatalogResponse(ApiModel):
    playlists: list[PlaylistCatalogEntry]


# ─── /admin signals ───


class AdminSignal(ApiModel):
    key: str
    modality: str
    scope: str
    label: str
    description: str = ""
    source: str
    primitive: str | None = None
    implementation: str | None = None
    instructions: str = ""
    criteria: Any = None
    scoreMap: dict[str, Any] = Field(default_factory=dict)
    role: str
    axis: str | None = None
    appliesWhen: str
    needsCorrectness: bool
    weight: float
    displayOrder: int
    status: str
    version: int
    createdAt: str | None = None
    updatedAt: str | None = None
    archivedAt: str | None = None
    # Only in the catalog listing.
    jevQuestion: dict[str, Any] | None = None
    effectiveShare: float | None = None


class CorrectnessDirective(ApiModel):
    modality: str
    instructions: str
    criteria: dict[str, str]
    correctnessWeight: float
    # "jev" asks Jev; "deterministic" lets the modality's own check decide (ghost reps).
    correctnessSource: str = "jev"
    version: int
    updatedAt: str | None = None
    # Only in the catalog listing.
    labels: list[str] | None = None
    weightShare: float | None = None


class AdminAlgorithm(ApiModel):
    slug: str
    name: str


class DeterministicImplementation(ApiModel):
    name: str
    label: str
    description: str
    # The app measurements it reads (see app.core.signals.measurements); unavailable without them.
    requires: list[str] = []


class SignalAdminCatalog(ApiModel):
    modality: str
    stateFields: list[str]
    directive: CorrectnessDirective
    signals: list[AdminSignal]
    algorithms: list[AdminAlgorithm]
    implementations: list[DeterministicImplementation]


class SignalVersion(ApiModel):
    """One version of a signal: its content (API field names), how it was made, and how many graded rows used it."""

    version: int
    content: dict[str, Any]
    action: str
    restoredFrom: int | None = None
    createdAt: str
    graded: int


class SignalVersionRestored(ApiModel):
    version: int
    restoredFrom: int


class SignalRevision(ApiModel):
    id: int
    subject: str
    action: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    createdAt: str


class McqChoice(ApiModel):
    id: str
    text: str


class SignalSample(ApiModel):
    """A stored item a signal draft can be tried against."""

    id: str
    title: str
    prompt: str
    reference: str
    # MCQ only.
    choices: list[McqChoice] = []
    correctChoiceId: str | None = None


class SignalPreview(ApiModel):
    question: dict[str, Any] | None = None


class SettingsSection(ApiModel):
    value: dict[str, Any]
    version: int


class AdminSettings(ApiModel):
    grading: SettingsSection
    generation: SettingsSection
    practice: SettingsSection
    journey: SettingsSection


class PracticeSettings(ApiModel):
    mcqQuestionCount: int
    playlistOrder: str
    ghostScriptEnabled: bool
    disabledModalities: list[str] = []
    disabledAlgorithms: list[str] = []


class JourneySettings(ApiModel):
    terrainShape: Literal["rectangular", "square"] = "rectangular"


class SignalResultJson(ApiModel):
    key: str = ""
    label: str = ""
    role: str = ""
    status: str
    raw: Any = None
    score: float | None = None
    confidence: float | None = None
    note: str = ""


class SignalTryResult(ApiModel):
    state: dict[str, Any]
    answeredCorrectly: bool
    applies: bool
    question: dict[str, Any] | None = None
    answer: dict[str, Any] | None = None
    result: SignalResultJson
    model: str | None = None
    requestId: str | None = None
    usage: dict[str, Any] | None = None
