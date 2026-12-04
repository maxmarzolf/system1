from __future__ import annotations

from collections import Counter
from typing import Any, TypedDict

from app.contracts.coaching import SkillMapNode
from app.domain.readiness import summarize_readiness
from app.domain.rubric_summary import summarize_submission_rubrics
from app.contracts.evaluation import evaluation_feedback
from app.core.taxonomy import algorithm_slug, slugify


class AttemptHistoryEntry(TypedDict, total=False):
    algorithmSlug: str | None
    signals: dict[str, Any]
    question: str
    successful: bool
    modality: str


class AttemptHistorySummary(TypedDict, total=False):
    attemptCount: int
    successRate: float
    weakestAlgorithm: str
    repeatedErrorTags: list[str]
    recentPrimaryFocuses: list[str]
    recentQuestions: list[str]
    readiness: float
    daysSinceLastSubmit: int | None
    stale: bool
    dimensionSummary: dict[str, Any]


class PatternProgressSummary(TypedDict, total=False):
    pattern: str
    attemptCount: int
    successRate: float
    readiness: float
    repeatedErrorTags: list[str]
    latestPrimaryFocus: str
    latestQuestion: str
    stale: bool
    dimensionSummary: dict[str, Any]


class SkillMapProgressSummary(TypedDict):
    overall: dict[str, Any]
    patterns: dict[str, PatternProgressSummary]


def summarize_attempt_history(history: list[AttemptHistoryEntry]) -> AttemptHistorySummary:
    readiness_summary = summarize_readiness(history)
    dimension_summary = summarize_submission_rubrics(history)
    if not history:
        return {
            "attemptCount": 0,
            "successRate": 0,
            "weakestAlgorithm": "",
            "repeatedErrorTags": [],
            "recentPrimaryFocuses": [],
            "recentQuestions": [],
            "readiness": readiness_summary["readiness"],
            "daysSinceLastSubmit": readiness_summary["daysSinceLastSubmit"],
            "stale": readiness_summary["stale"],
            "dimensionSummary": dimension_summary,
        }

    successes = [bool(item.get("successful")) for item in history]
    algorithm_outcomes: dict[str, list[bool]] = {}
    error_counts: Counter[str] = Counter()
    primary_focuses: list[str] = []
    recent_questions: list[str] = []
    for item in history:
        if item.get("algorithmSlug"):
            algorithm_outcomes.setdefault(str(item["algorithmSlug"]), []).append(bool(item.get("successful")))
        signals = item.get("signals", {})
        feedback = evaluation_feedback(signals.get("evaluation")) if isinstance(signals, dict) else {}
        for tag in feedback.get("errorTags", []) if isinstance(feedback, dict) else []:
            error_counts[str(tag)] += 1
        if isinstance(feedback, dict) and feedback.get("primaryFocus"):
            primary_focuses.append(str(feedback["primaryFocus"]))
        if item.get("question"):
            recent_questions.append(str(item["question"]))

    weakest_algorithm = ""
    weakest_rate = 101.0
    for slug, values in algorithm_outcomes.items():
        rate = (sum(values) / len(values)) * 100
        if rate < weakest_rate:
            weakest_rate = rate
            weakest_algorithm = slug

    return {
        "attemptCount": len(history),
        "successRate": round((sum(successes) / len(successes)) * 100, 1),
        "weakestAlgorithm": weakest_algorithm,
        "repeatedErrorTags": [tag for tag, count in error_counts.most_common(3) if count >= 2],
        "recentPrimaryFocuses": primary_focuses[:3],
        "recentQuestions": recent_questions[:3],
        "readiness": readiness_summary["readiness"],
        "daysSinceLastSubmit": readiness_summary["daysSinceLastSubmit"],
        "stale": readiness_summary["stale"],
        "dimensionSummary": dimension_summary,
    }


def summarize_skill_map_progress(
    skill_map: list[SkillMapNode], history: list[AttemptHistoryEntry]
) -> SkillMapProgressSummary:
    progress_by_pattern: dict[str, PatternProgressSummary] = {}
    # Each pattern's algorithm slug: an answer counts toward the pattern its question practises.
    algorithm_of: dict[str, str] = {}

    for node in skill_map:
        slug = slugify(getattr(node, "algorithm", ""))
        if not slug:
            continue
        algorithm_of[slug] = algorithm_slug(getattr(node, "algorithm", ""))
        progress_by_pattern[slug] = {
            "pattern": getattr(node, "algorithm", slug),
            "attemptCount": 0,
            "successRate": 0.0,
            "readiness": 0.0,
            "repeatedErrorTags": [],
            "latestPrimaryFocus": "",
            "latestQuestion": "",
            "stale": False,
            "dimensionSummary": {},
        }

    outcome_buckets: dict[str, list[bool]] = {slug: [] for slug in progress_by_pattern}
    error_counts: dict[str, Counter[str]] = {slug: Counter() for slug in progress_by_pattern}

    for item in history:
        item_algorithm = item.get("algorithmSlug")
        signals = item.get("signals", {})
        feedback = evaluation_feedback(signals.get("evaluation")) if isinstance(signals, dict) else {}
        for slug, summary in progress_by_pattern.items():
            if algorithm_of[slug] != item_algorithm:
                continue
            summary["attemptCount"] += 1
            outcome_buckets[slug].append(bool(item.get("successful")))
            for tag in feedback.get("errorTags", []) if isinstance(feedback, dict) else []:
                error_counts[slug][str(tag)] += 1
            if not summary["latestPrimaryFocus"] and isinstance(feedback, dict):
                summary["latestPrimaryFocus"] = str(feedback.get("primaryFocus", "")).strip()
            if not summary["latestQuestion"]:
                summary["latestQuestion"] = str(item.get("question", "")).strip()

    weak_patterns: list[str] = []
    for slug, summary in progress_by_pattern.items():
        outcomes = outcome_buckets[slug]
        attempts = int(summary["attemptCount"])
        pattern_history = [item for item in history if item.get("algorithmSlug") == algorithm_of[slug]]
        readiness_summary = summarize_readiness(pattern_history)
        if outcomes:
            summary["successRate"] = round((sum(outcomes) / len(outcomes)) * 100, 1)
        summary["repeatedErrorTags"] = [tag for tag, count in error_counts[slug].most_common(3) if count >= 2]
        summary["readiness"] = readiness_summary["readiness"]
        summary["stale"] = readiness_summary["stale"]
        summary["dimensionSummary"] = summarize_submission_rubrics(pattern_history)
        if attempts > 0 and float(summary["successRate"]) < 100:
            weak_patterns.append(slug)

    overall_attempts = len(history)
    overall_success_rate = round(
        (sum(bool(item.get("successful")) for item in history) / overall_attempts) * 100, 1
    ) if overall_attempts else 0.0

    return {
        "overall": {
            "attemptCount": overall_attempts,
            "successRate": overall_success_rate,
            "weakPatterns": weak_patterns[:5],
            "readiness": summarize_readiness(history)["readiness"],
            "dimensionSummary": summarize_submission_rubrics(history),
        },
        "patterns": progress_by_pattern,
    }
