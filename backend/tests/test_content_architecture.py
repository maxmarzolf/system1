from __future__ import annotations

from pathlib import Path


BACKEND_APP = Path(__file__).parents[1] / "app"
MIGRATIONS = BACKEND_APP / "migrations" / "versions"


def _runtime_source() -> str:
    chunks: list[str] = []
    for path in sorted([*BACKEND_APP.rglob("*.py"), *MIGRATIONS.glob("*.sql")]):
        chunks.append(path.read_text())
    return "\n".join(chunks)


def test_runtime_has_no_practice_content_tables() -> None:
    source = _runtime_source()
    for table_name in (
        "practice_item",
        "practice_item_focus_profile",
        "practice_item_generation_event",
        "practice_item_related_problem",
        "playlist_item",
        "playlist_ordering",
        "generated_skill_map_cards",
    ):
        assert f" {table_name}" not in source
        assert f"({table_name}" not in source
        assert f"{table_name} " not in source


def test_runtime_generated_content_targets_recall_question() -> None:
    source = (BACKEND_APP / "services" / "coach_orchestration_service.py").read_text()
    repository = (BACKEND_APP / "repositories" / "unified_catalog_repository.py").read_text()

    assert "upsert_generated_recall_question" in source
    assert "INSERT INTO recall_question" in repository
    assert "INSERT INTO generated_skill_map_cards" not in repository


def test_submission_write_path_links_its_question() -> None:
    repository = (BACKEND_APP / "repositories" / "attempts_repository.py").read_text()
    questions = (BACKEND_APP / "repositories" / "question_repository.py").read_text()
    migrations = "\n".join(path.read_text() for path in sorted(MIGRATIONS.glob("*.py")))

    # Every submission is written with the one question column its modality names.
    assert "link_question(" in repository and "flow_context, {column}" in repository
    assert "SELECT problem_slug FROM recall_question WHERE problem_slug = $1 AND target_kind = 'catalog'" in questions
    assert "submission_one_question_check" in migrations
    assert "submission_question_modality_check" in migrations
