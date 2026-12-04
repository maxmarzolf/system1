from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from app.contracts.evaluation import Evaluation
from app.contracts.question_rows import CodeQuestion
from app.contracts.submission import SubmissionRecord
from app.models import AttemptCreate
from app.services import submission_store
from app.services.read_models import common as read_common, history, overview
from app.services.read_models.overview import build_skill_map_overview


def test_create_attempt_forwards_multiple_choice_metadata(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _insert(**kwargs):
        captured.update(kwargs)
        return {"id": 91}

    monkeypatch.setattr(submission_store, "insert_submission_attempt_row", _insert)
    body = AttemptCreate.model_validate({
        "cardId": "mcq-1",
        "mode": "main-recall",
        "elapsedMs": 875,
        "modality": "mcq",
        "targetSource": "skill-map",
        "targetControl": "user",
        "formatControl": "user",
    })

    evaluation = Evaluation.model_validate({"version": 1, "verdict": "needs-work"})
    record = SubmissionRecord(user_answer="A. x", mcq_question_id="mcq-1")
    result = asyncio.run(submission_store.create_attempt(body, successful=False, evaluation=evaluation, record=record))

    assert result == {"saved": True, "attemptId": 91}
    assert captured["modality"] == "mcq"
    assert captured["record"] is record and captured["card_id"] is None
    assert "target_source" not in captured
    # The evaluation is written relationally beside the submission; no flow was sent.
    assert captured["elapsed_ms"] == 875
    assert captured["evaluation"] == evaluation.to_stored()
    assert captured["flow_context"] is None
    assert captured["modality_context"] == {"kind": "mcq"}


def test_create_attempt_normalizes_legacy_activity_format(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _insert(**kwargs):
        captured.update(kwargs)
        return {"id": 92}

    monkeypatch.setattr(submission_store, "insert_submission_attempt_row", _insert)
    body = AttemptCreate.model_validate({
        "cardId": "mcq-legacy",
        "mode": "main-recall",
        "activityFormat": "multiple-choice",
    })

    result = asyncio.run(submission_store.create_attempt(
        body, successful=True, evaluation=Evaluation(verdict="sound"), record=SubmissionRecord(user_answer="A", mcq_question_id="mcq-legacy"),
    ))

    assert result == {"saved": True, "attemptId": 92}
    assert captured["session_id"] == "0000"
    assert captured["modality"] == "mcq"


def test_create_attempt_persists_flow_and_modality_signals(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _insert(**kwargs):
        captured.update(kwargs)
        return {"id": 93}

    monkeypatch.setattr(submission_store, "insert_submission_attempt_row", _insert)
    body = AttemptCreate.model_validate({
        "cardId": "flow-card",
        "mode": "main-recall",
        "elapsedMs": 1500,
        "modality": "ghost-rep",
        "signals": {
            "flow": {
                "runId": "flow-1",
                "anchorCardId": "flow-card",
                "stage": "ghost",
                "step": 1,
                "cycle": 1,
            },
            "modality": {
                "missedLineCount": 2,
                "kind": "client-value-ignored",
            },
        },
    })

    record = SubmissionRecord(user_answer="x", code_question=CodeQuestion(target="x"))
    result = asyncio.run(submission_store.create_attempt(body, successful=True, evaluation=Evaluation(verdict="sound"), record=record))

    assert result == {"saved": True, "attemptId": 93}
    assert captured["session_id"] == "flow-1"
    assert captured["modality"] == "ghost-rep"
    assert captured["elapsed_ms"] == 1500
    assert captured["evaluation"] == Evaluation(verdict="sound").to_stored()
    assert captured["flow_context"] == {
        "runId": "flow-1",
        "anchorCardId": "flow-card",
        "stage": "ghost",
        "step": 1,
        "cycle": 1,
    }
    # The server sets the kind; the client's is ignored.
    assert captured["modality_context"] == {"kind": "ghost-rep", "missedLineCount": 2}


def test_create_attempt_prefers_explicit_session_id_over_flow_signal(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _insert(**kwargs):
        captured.update(kwargs)
        return {"id": 94}

    monkeypatch.setattr(submission_store, "insert_submission_attempt_row", _insert)
    body = AttemptCreate.model_validate({
        "cardId": "flow-card",
        "mode": "main-recall",
        "sessionId": "flow-session-explicit",
        "flowRunId": "flow-run-fallback",
        "signals": {"flow": {"runId": "flow-signal-fallback"}},
    })

    record = SubmissionRecord(user_answer="x", code_question=CodeQuestion(target="x"))
    result = asyncio.run(submission_store.create_attempt(body, successful=True, evaluation=Evaluation(verdict="sound"), record=record))

    assert result == {"saved": True, "attemptId": 94}
    assert captured["session_id"] == "flow-session-explicit"


def test_skill_map_overview_groups_all_modalities_as_daily_work() -> None:
    now = datetime.now(timezone.utc)
    today = now.replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    five_days_ago = today - timedelta(days=5)

    overview = build_skill_map_overview(
        algorithm_rows=[
            {"algorithm_id": 1, "algorithm_slug": "sliding-window", "algorithm_name": "Sliding Window"},
            {"algorithm_id": 2, "algorithm_slug": "binary-search", "algorithm_name": "Binary Search"},
        ],
        attempt_rows=[
            {
                "tracked_card_id": "sw-1",
                "card_title": "Window",
                "category_tags": ["skill-map", "sliding-window"],
                "successful": True,
                "created_at": five_days_ago,
                "modality": "ghost-rep",
                "live_coach_used": False,
                "signals": {},
            },
            {
                "tracked_card_id": "bs-1",
                "card_title": "Search",
                "category_tags": ["skill-map", "binary-search", "left-right-bounds"],
                "successful": True,
                "created_at": yesterday,
                "modality": "ghost-rep",
                "live_coach_used": False,
                "signals": {},
            },
            {
                "tracked_card_id": "bs-1",
                "card_title": "Search",
                "category_tags": ["skill-map", "binary-search"],
                "successful": False,
                "created_at": today,
                "live_coach_used": False,
                "signals": {},
            },
            {
                "tracked_card_id": "bs-mcq-1",
                "card_title": "Binary Search MCQ",
                "category_tags": ["skill-map", "binary-search"],
                "successful": True,
                "created_at": today,
                "modality": "mcq",
                "live_coach_used": False,
                "signals": {},
            },
            {
                "tracked_card_id": "sw-1",
                "card_title": "Window",
                "category_tags": ["skill-map", "sliding-window", "fixed-vs-variable-window"],
                "successful": True,
                "created_at": today,
                "modality": "total-recall",
                "live_coach_used": False,
                "signals": {},
            },
            {
                "tracked_card_id": "bs-1",
                "card_title": "Search Microdrill",
                "category_tags": ["skill-map", "binary-search", "search-on-answer"],
                "successful": False,
                "created_at": today,
                "modality": "microdrill",
                "live_coach_used": False,
                "signals": {},
            },
        ],
    )

    activity = overview["ghostRepActivity"]
    today_bucket = next(day for day in activity["days"] if day["date"] == today.date().isoformat())
    yesterday_bucket = next(day for day in activity["days"] if day["date"] == yesterday.date().isoformat())

    assert activity["totalGhostReps"] == 2
    assert activity["totalMultipleChoice"] == 1
    assert activity["totalPerfectRecalls"] == 1
    assert activity["workCount"] == 6
    assert today_bucket["ghostRepCount"] == 0
    assert today_bucket["multipleChoiceCount"] == 1
    assert today_bucket["totalRecallCount"] == 2
    assert today_bucket["segments"] == [
        {
            "algorithm": "Binary Search",
            "slug": "binary-search",
            "workType": "total-recall",
            "count": 1,
        },
        {
            "algorithm": "Binary Search",
            "slug": "binary-search",
            "workType": "multiple-choice",
            "count": 1,
        },
        {
            "algorithm": "Binary Search",
            "slug": "binary-search",
            "workType": "microdrill",
            "count": 1,
        },
        {
            "algorithm": "Sliding Window",
            "slug": "sliding-window",
            "workType": "total-recall",
            "count": 1,
        },
    ]
    assert yesterday_bucket["segments"] == [
        {
            "algorithm": "Binary Search",
            "slug": "binary-search",
            "workType": "ghost-reps",
            "count": 1,
        }
    ]
    # The grid's rows: catalog algorithms in order, then the static playlists.
    assert overview["algorithms"][:2] == [
        {"algorithm": "Sliding Window", "slug": "sliding-window"},
        {"algorithm": "Binary Search", "slug": "binary-search"},
    ]
    assert {"algorithm": "Google", "slug": "google"} in overview["algorithms"]
    assert "algorithms" not in activity


def test_skill_map_overview_files_playlist_work_under_its_playlist() -> None:
    now = datetime.now(timezone.utc)

    overview = build_skill_map_overview(
        algorithm_rows=[
            {"algorithm_id": 1, "algorithm_slug": "sliding-window", "algorithm_name": "Sliding Window"},
        ],
        attempt_rows=[
            {
                "tracked_card_id": "playlist-google-1-two-sum",
                "card_title": "1. Two Sum",
                "category_tags": ["skill-map", "static-playlist", "google", "arrays-hash-maps"],
                "successful": True,
                "created_at": now,
                "modality": "total-recall",
                "live_coach_used": False,
                "signals": {},
            },
            {
                "tracked_card_id": "playlist-skeletons-bfs-skeleton",
                "card_title": "BFS Skeleton",
                "category_tags": ["skill-map", "static-playlist", "google-skeletons", "graphs", "bfs-skeleton"],
                "successful": True,
                "created_at": now,
                "modality": "total-recall",
                "live_coach_used": False,
                "signals": {},
            }
        ],
    )

    assert all(item["slug"] != "arrays-hash-maps" for item in overview["algorithms"])

    today_bucket = next(
        day for day in overview["ghostRepActivity"]["days"]
        if day["date"] == now.date().isoformat()
    )
    assert overview["ghostRepActivity"]["totalPerfectRecalls"] == 2
    assert today_bucket["totalRecallCount"] == 2
    assert today_bucket["total"] == 2
    assert [segment["slug"] for segment in today_bucket["segments"]] == [
        "google",
        "skeletons",
    ]


def _activity_row(created_at: datetime) -> dict[str, object]:
    return {
        "created_at": created_at,
        "category_tags": ["skill-map", "sliding-window"],
        "modality": "mcq",
        "successful": True,
    }


def test_an_answer_tagged_with_several_algorithms_counts_once_toward_the_first() -> None:
    today = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    row = {**_activity_row(today), "category_tags": ["skill-map", "linked-lists", "two-pointers"], "modality": "ghost-rep"}
    activity = overview._build_ghost_rep_activity(
        [row], {"linked-lists": "Linked Lists", "two-pointers": "Two Pointers"}, window_days=1,
    )
    (day,) = activity["days"]
    assert day["total"] == 1
    assert [segment["slug"] for segment in day["segments"]] == ["linked-lists"]


def test_daily_activity_groups_by_the_viewers_calendar_day() -> None:
    now = datetime.now(timezone.utc)
    # 01:00 UTC today is the previous evening in New York (UTC-4 or UTC-5).
    late_evening = now.replace(hour=1, minute=0, second=0, microsecond=0)
    rows = [_activity_row(late_evening)]
    slugs = {"sliding-window": "Sliding Window"}

    utc = overview._build_ghost_rep_activity(rows, slugs, window_days=7)
    new_york = overview._build_ghost_rep_activity(
        rows, slugs, window_days=7, tz=read_common.resolve_timezone("America/New_York"),
    )

    def active(activity):
        return [day["date"] for day in activity["days"] if day["total"]]

    assert active(utc) == [late_evening.date().isoformat()]
    assert active(new_york) == [(late_evening.date() - timedelta(days=1)).isoformat()]


def test_all_time_activity_starts_at_the_first_attempt() -> None:
    now = datetime.now(timezone.utc)
    first = now - timedelta(days=90)
    rows = [_activity_row(first), _activity_row(now)]

    activity = overview._build_ghost_rep_activity(rows, {"sliding-window": "Sliding Window"}, window_days=None)

    assert activity["windowStart"] == first.date().isoformat()
    assert len(activity["days"]) == 91
    assert sum(day["total"] for day in activity["days"]) == 2


def test_unknown_timezones_fall_back_to_utc() -> None:
    assert read_common.resolve_timezone("Not/AZone") is timezone.utc
    assert read_common.resolve_timezone(None) is timezone.utc
    assert str(read_common.resolve_timezone("Europe/Paris")) == "Europe/Paris"


def test_competency_terrain_names_algorithms_and_shapes_query_rows(monkeypatch) -> None:
    from datetime import date

    from app.services import app_settings_service

    captured: dict[str, object] = {}

    async def _terrain(**kwargs):
        captured.update(kwargs)
        return [
            {"algorithm": "heap", "day": date(2026, 1, 1), "observed": True, "answers": 2, "signals": 8,
             "average": 70.0, "competency": 70.0, "last_practised": date(2026, 1, 1),
             "last_average": 70.0, "days_since": 0, "standing": "strong", "free_fall": False},
            {"algorithm": "heap", "day": date(2026, 1, 2), "observed": False, "answers": 0, "signals": 0,
             "average": None, "competency": 68.6, "last_practised": date(2026, 1, 1),
             "last_average": 70.0, "days_since": 1, "standing": "review", "free_fall": True},
            {"algorithm": "skeletons", "day": date(2026, 1, 2), "observed": True, "answers": 1, "signals": 4,
             "average": 40.0, "competency": 40.0, "last_practised": date(2026, 1, 2),
             "last_average": 40.0, "days_since": 0, "standing": "learn", "free_fall": False},
            {"algorithm": "sliding-window", "day": date(2026, 1, 2), "observed": True, "answers": 1, "signals": 4,
             "average": 90.0, "competency": 90.0, "last_practised": date(2026, 1, 2),
             "last_average": 90.0, "days_since": 0, "standing": "strong", "free_fall": False},
        ]

    async def _algorithm_rows():
        return [
            {"algorithm_slug": "sliding-window", "algorithm_name": "Sliding Window"},
            {"algorithm_slug": "trees", "algorithm_name": "Trees"},
            {"algorithm_slug": "heap", "algorithm_name": "Heap"},
        ]

    async def _grading():
        return app_settings_service.GradingSettingsModel(competencyDecayPerDay=0.05, competencyFreeFallDays=7)

    async def _signals(**kwargs):
        captured["signals"] = kwargs
        return [
            {"algorithm": "heap", "key": "correctness", "label": "Correct", "average": 90.0, "answers": 2, "side": "strongest", "position": 1},
            {"algorithm": "heap", "key": "speed", "label": "Speed", "average": 30.0, "answers": 1, "side": "weakest", "position": 1},
        ]

    monkeypatch.setattr(history, "fetch_competency_signals", _signals)

    async def _overall(**kwargs):
        captured["overall"] = kwargs
        return [
            {"day": date(2026, 1, 1), "competency": 70.0, "algorithms": 1, "week_change": 0.0, "trend": "maintaining"},
            {"day": date(2026, 1, 2), "competency": 66.2, "algorithms": 3, "week_change": -3.8, "trend": "regressing"},
        ]

    monkeypatch.setattr(history, "fetch_competency_overall", _overall)

    monkeypatch.setattr(history, "fetch_competency_terrain", _terrain)
    monkeypatch.setattr(history, "fetch_algorithm_rows", _algorithm_rows)
    monkeypatch.setattr(history.app_settings_service, "grading", _grading)

    terrain = asyncio.run(history.get_competency_terrain("America/New_York"))

    assert captured["timezone_name"] == "America/New_York"
    assert captured["decay_per_day"] == 0.05
    assert captured["strong_at"] == history.STRONG_COMPETENCY
    assert captured["free_fall_days"] == 7
    tags = captured["tag_slugs"]
    assert tags["heap"] == "heap" and tags["heap-priority-queue"] == "heap" and tags["sliding-window"] == "sliding-window"
    assert "dp" not in tags  # an alias whose algorithm isn't known is left out
    assert captured["signals"]["per_side"] == history.SIGNALS_PER_SIDE and captured["signals"]["tag_slugs"] == tags
    assert terrain["decayPerDay"] == 0.05
    # Catalog order, today's (latest) competency, answers summed.
    sliding, heap, skeletons = terrain["algorithms"]
    assert sliding == {
        "slug": "sliding-window", "name": "Sliding Window", "kind": "algorithm", "answers": 1, "competency": 90.0,
        "lastPractised": "2026-01-02", "lastAverage": 90.0, "daysSince": 0, "standing": "strong",
        "freeFall": False, "strongestSignals": [], "weakestSignals": [],
    }
    assert heap["freeFall"] is True
    assert heap["strongestSignals"] == [{"key": "correctness", "label": "Correct", "average": 90.0, "answers": 2}]
    assert heap["weakestSignals"] == [{"key": "speed", "label": "Speed", "average": 30.0, "answers": 1}]
    assert terrain["freeFallDays"] == 7
    assert captured["overall"]["decay_per_day"] == 0.05 and captured["overall"]["tag_slugs"] == tags
    assert captured["overall"]["steady_within"] == history.STEADY_WITHIN_POINTS
    assert terrain["overall"] == {
        "competency": 66.2,
        "weekChange": -3.8,
        "trend": "regressing",
        "days": [{"date": "2026-01-01", "competency": 70.0}, {"date": "2026-01-02", "competency": 66.2}],
    }
    # Known but never practised, in catalog order (a static playlist with no answers included).
    assert terrain["unpractised"][0] == {"slug": "trees", "name": "Trees", "kind": "algorithm"}
    assert {"slug": "google", "name": "Google", "kind": "playlist"} in terrain["unpractised"]
    assert (heap["competency"], heap["daysSince"], heap["lastPractised"], heap["standing"]) == (68.6, 1, "2026-01-01", "review")
    assert (skeletons["kind"], skeletons["name"], skeletons["standing"]) == ("playlist", "Skeletons", "learn")
    assert terrain["days"] == ["2026-01-01", "2026-01-02"]
    assert terrain["cells"][1] == {
        "algorithm": "heap", "date": "2026-01-02", "competency": 68.6, "observed": False,
        "answers": 0, "signals": 0, "average": None, "lastPractised": "2026-01-01", "standing": "review",
    }


def test_competency_terrain_falls_back_to_utc_for_unknown_timezones(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _terrain(**kwargs):
        captured.update(kwargs)
        return []

    async def _no_algorithms():
        return []

    monkeypatch.setattr(history, "fetch_competency_terrain", _terrain)
    monkeypatch.setattr(history, "fetch_algorithm_rows", _no_algorithms)

    async def _no_signals(**_kwargs):
        return []

    monkeypatch.setattr(history, "fetch_competency_signals", _no_signals)
    monkeypatch.setattr(history, "fetch_competency_overall", _no_signals)

    async def _grading():
        return history.app_settings_service.GradingSettingsModel()

    monkeypatch.setattr(history.app_settings_service, "grading", _grading)
    terrain = asyncio.run(history.get_competency_terrain("Not/AZone"))
    assert terrain["decayPerDay"] == 0.02
    assert terrain["overall"] == {"competency": None, "weekChange": None, "trend": None, "days": []}
    assert captured["timezone_name"] == "UTC"
    assert terrain["algorithms"] == [] and terrain["cells"] == []


def test_create_attempt_needs_the_question_it_answered() -> None:
    body = AttemptCreate.model_validate({"cardId": "c", "mode": "main-recall"})
    try:
        asyncio.run(submission_store.create_attempt(body, successful=True, evaluation=Evaluation(verdict="sound"), record=None))
    except ValueError as error:
        assert "question" in str(error)
    else:  # pragma: no cover - the assertion above is the test
        raise AssertionError("expected a ValueError")
