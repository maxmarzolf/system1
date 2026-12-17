from __future__ import annotations

import asyncio
import inspect
import sys
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

import asyncpg
import pytest
from alembic.script import ScriptDirectory

from app import database
from app.config import settings
from app.core.signals.defaults import MODALITY_DEFAULTS
from app.core.signals.mcq import DEFAULT_MCQ_DEFINITIONS
from app.core.taxonomy_catalog import ALGORITHMS
from app.migrations import runner
from app.repositories.question_repository import SUBMISSION_WITH_QUESTION
from app.repositories.submission_signal_repository import fetch_evaluations

BASELINE_SQL = runner.MIGRATIONS_DIR / "versions" / "0001_baseline.sql"


# ---------------------------------------------------------------------------
# Startup and migration wiring
# ---------------------------------------------------------------------------


def test_startup_migrates_then_seeds_under_an_advisory_lock() -> None:
    source = inspect.getsource(database.connect)
    order = [
        source.index("pg_advisory_lock"),
        source.index("upgrade_to_head("),
        source.index("_seed_catalog(pool)"),
        source.index("seed_signal_definitions()"),
        source.index("pg_advisory_unlock"),
    ]
    assert order == sorted(order)
    assert "schema.sql" not in inspect.getsource(database)


def test_migrations_form_one_linear_chain_from_the_baseline() -> None:
    script = ScriptDirectory.from_config(runner.alembic_config(settings.database_url))
    assert len(script.get_heads()) == 1
    revisions = list(script.walk_revisions("base", "heads"))
    assert revisions[-1].revision == "0001"
    assert revisions[-1].down_revision is None
    assert [rev.revision for rev in reversed(revisions)] == sorted(rev.revision for rev in revisions)


@pytest.mark.integration
def test_practice_question_tables_share_a_question_column() -> None:
    async def columns() -> dict[str, set[str]]:
        await _boot()
        rows = await _fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'recall_question'"
        )
        result = {"recall_question": {row["column_name"] for row in rows}}
        for table in ("ghost_question", "microdrill_question", "mcq_question"):
            rows = await _fetch(
                "SELECT column_name FROM information_schema.columns "
                f"WHERE table_schema = 'public' AND table_name = '{table}'"
            )
            result[table] = {row["column_name"] for row in rows}
        return result

    actual = _run_integration(columns)
    assert actual["recall_question"] == {
        "id", "problem_slug", "title", "question", "target", "target_kind",
        "card", "content_hash", "created_at", "algorithm_slug", "card_id",
    }
    for table in ("ghost_question", "microdrill_question", "mcq_question"):
        assert "question" in actual[table]
        assert "prompt" not in actual[table]
    assert "question_text" not in actual["mcq_question"]


def test_baseline_is_idempotent_sql_with_the_current_columns() -> None:
    schema = BASELINE_SQL.read_text(encoding="utf-8")
    assert "signal_spec JSONB NOT NULL DEFAULT '{}'::jsonb" in schema
    assert "migration_key" not in schema
    for line in schema.splitlines():
        stripped = line.strip().upper()
        if stripped.startswith("CREATE "):
            assert "IF NOT EXISTS" in stripped, line
    # The one non-CREATE statement (the submission -> problem FK) is guarded.
    assert "IF NOT EXISTS (\n        SELECT 1\n        FROM pg_constraint" in schema


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ],
)
def test_async_database_url(url: str, expected: str) -> None:
    assert runner.async_database_url(url) == expected


def test_alembic_config_escapes_percent_in_passwords() -> None:
    config = runner.alembic_config("postgresql://u:p%40ss@h/db")
    assert config.get_main_option("sqlalchemy.url") == "postgresql+asyncpg://u:p%40ss@h/db"


# ---------------------------------------------------------------------------
# Seeding (pure parts)
# ---------------------------------------------------------------------------


def test_catalog_hash_is_stable_and_sensitive_to_content() -> None:
    rows = database._taxonomy_rows()
    assert database._catalog_hash(rows, {"b": {2, 1}}) == database._catalog_hash(rows, {"b": {1, 2}})
    assert database._catalog_hash(rows, "x") != database._catalog_hash(rows, "y")


def test_taxonomy_rows_cover_every_algorithm() -> None:
    rows = database._taxonomy_rows()
    assert {slug for slug, _name, _order in rows["algorithm"]} == set(ALGORITHMS)
    assert set(rows) == {"algorithm", "recall_question"}


def test_seed_taxonomy_prunes_stale_rows_but_never_problems_with_submissions() -> None:
    source = inspect.getsource(database._write_taxonomy)
    assert "NOT EXISTS (SELECT 1 FROM recall_question q WHERE q.problem_slug = p.problem_slug AND q.target_kind IS DISTINCT FROM 'catalog')" in source
    assert "NOT EXISTS (SELECT 1 FROM ghost_question q WHERE q.problem_slug = p.problem_slug)" in source
    assert "problem_skill" not in source
    assert "executemany" in source


def test_admin_reset_preserves_static_practice_items() -> None:
    from app.repositories import admin_repository

    source = inspect.getsource(admin_repository.truncate_practice_history_tables)

    assert "recall_question WHERE target_kind = 'catalog' AND card->>'sourceType' = 'generated-llm'" in source
    assert "TRUNCATE TABLE" in source


# ---------------------------------------------------------------------------
# Integration: the local dev database
# ---------------------------------------------------------------------------


def _run_integration(coro_factory: Callable[[], Awaitable[object]]) -> object:
    try:
        return asyncio.run(coro_factory())
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")


async def _fetch(query: str, *args: object) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(settings.database_url)
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def _boot() -> None:
    await database.connect()
    await database.disconnect()


async def _startup_twice_and_read() -> tuple[list[asyncpg.Record], list[asyncpg.Record], int, int, str]:
    snapshots = []
    for _ in range(2):
        await _boot()
        snapshots.append(await _fetch(
            "SELECT modality, count(*) AS signals FROM signal_definition GROUP BY modality ORDER BY modality"
        ))
    conn = await asyncpg.connect(settings.database_url)
    try:
        ids = [row["submission_id"] for row in await conn.fetch("SELECT submission_id FROM submission_evaluation")]
        unstamped = sum("signalSpec" not in evaluation for evaluation in (await fetch_evaluations(conn, ids)).values())
    finally:
        await conn.close()
    migration_key_columns = (await _fetch(
        "SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_name = 'submission' AND column_name = 'migration_key'"
    ))[0]["n"]
    version = (await _fetch("SELECT version_num FROM alembic_version"))[0]["version_num"]
    return snapshots[0], snapshots[1], unstamped, migration_key_columns, version


@pytest.mark.integration
def test_startup_is_idempotent_and_seeds_every_modalitys_signals() -> None:
    first, second, unstamped, migration_key_columns, version = _run_integration(_startup_twice_and_read)

    assert [dict(row) for row in first] == [dict(row) for row in second]
    stored = {row["modality"]: row["signals"] for row in second}
    for modality, defaults in MODALITY_DEFAULTS.items():
        assert stored.get(modality, 0) >= len(defaults.definitions)
    assert unstamped == 0
    assert migration_key_columns == 0
    script = ScriptDirectory.from_config(runner.alembic_config(settings.database_url))
    assert version == script.get_current_head()


@pytest.mark.integration
def test_submission_context_cleanup_keeps_legacy_mcqs_identifiable() -> None:
    async def _check() -> tuple[set[str], int]:
        await _boot()
        columns = await _fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'submission' AND column_name = ANY($1::text[])",
            ["question_type", "template_mode", "support_layer", "modality", "session_id", "interaction_id"],
        )
        misclassified = await _fetch(
            f"SELECT COUNT(*) AS count FROM {SUBMISSION_WITH_QUESTION} a "
            "WHERE a.multiple_choice_problem_id IS NOT NULL AND a.modality <> 'mcq'"
        )
        return {row["column_name"] for row in columns}, misclassified[0]["count"]

    columns, misclassified = _run_integration(_check)
    assert columns == set()
    assert misclassified == 0


async def _boot_with_seeders_tracked(monkeypatch: pytest.MonkeyPatch, *, stale: bool) -> tuple[list[str], str]:
    await _boot()  # make sure the stored hash matches the code
    if stale:
        conn = await asyncpg.connect(settings.database_url)
        try:
            await conn.execute("UPDATE seed_state SET hash = 'stale' WHERE key = $1", database.CATALOG_SEED_KEY)
        finally:
            await conn.close()

    calls: list[str] = []
    real_seed_taxonomy = database._seed_taxonomy

    async def _tracked_seed_taxonomy(*args, **kwargs):
        calls.append("taxonomy")
        await real_seed_taxonomy(*args, **kwargs)

    monkeypatch.setattr(database, "_seed_taxonomy", _tracked_seed_taxonomy)
    await _boot()
    stored = (await _fetch("SELECT hash FROM seed_state WHERE key = $1", database.CATALOG_SEED_KEY))[0]["hash"]
    return calls, stored


@pytest.mark.integration
def test_unchanged_catalog_skips_the_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, stored = _run_integration(lambda: _boot_with_seeders_tracked(monkeypatch, stale=False))

    assert calls == []
    assert len(stored) == 64


@pytest.mark.integration
def test_changed_catalog_hash_reseeds_and_stores_the_new_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, stored = _run_integration(lambda: _boot_with_seeders_tracked(monkeypatch, stale=True))

    assert calls == ["taxonomy"]
    assert stored != "stale" and len(stored) == 64


async def _retire_core_problems() -> tuple[bool, bool]:
    await database.connect()
    pool = database.get_pool()
    kept_slug, free_slug = "fx-retired-core-kept", "fx-retired-core-free"
    submission_id = question_id = None
    try:
        async with pool.acquire() as conn:
            for slug in (kept_slug, free_slug):
                await conn.execute(
                    """
                    INSERT INTO recall_question (problem_slug, algorithm_slug, title, target, target_kind, card, content_hash)
                    VALUES ($1, (SELECT slug FROM algorithm ORDER BY slug LIMIT 1), 'Retired core', 'pass', 'catalog',
                            '{"sourceType":"core-catalog"}'::jsonb,
                            md5('catalog:' || $1::varchar) || md5('catalog-v2:' || $1::varchar))
                    """,
                    slug,
                )
            # A recall question built from the kept problem, answered once.
            question_id = await conn.fetchval(
                "INSERT INTO recall_question (problem_slug, target, content_hash) VALUES ($1, 'pass', $2) RETURNING id",
                kept_slug,
                kept_slug.ljust(64, "0"),
            )
            submission_id = await conn.fetchval(
                "INSERT INTO submission (answer, recall_question_id) VALUES ('fx-retired', $1) RETURNING id",
                question_id,
            )
        await database._seed_taxonomy(pool)
        async with pool.acquire() as conn:
            remaining = {row["slug"] for row in await conn.fetch(
                "SELECT problem_slug AS slug FROM recall_question WHERE target_kind = 'catalog' AND problem_slug = ANY($1::text[])", [kept_slug, free_slug]
            )}
        return kept_slug in remaining, free_slug in remaining
    finally:
        async with pool.acquire() as conn:
            if submission_id is not None:
                await conn.execute("DELETE FROM submission WHERE id = $1", submission_id)
            if question_id is not None:
                await conn.execute("DELETE FROM recall_question WHERE id = $1", question_id)
            await conn.execute("DELETE FROM recall_question WHERE target_kind = 'catalog' AND problem_slug = ANY($1::text[])", [kept_slug, free_slug])
        await database.disconnect()


@pytest.mark.integration
def test_retired_core_problem_with_submissions_is_kept_instead_of_aborting_boot() -> None:
    kept, free = _run_integration(_retire_core_problems)

    assert kept is True
    assert free is False


# ---------------------------------------------------------------------------
# Integration: throwaway databases (fresh, and shaped like a pre-Alembic one)
# ---------------------------------------------------------------------------


def _database_url(name: str) -> str:
    return settings.database_url.rsplit("/", 1)[0] + "/" + name


async def _with_scratch_database(body: Callable[[str], Awaitable[object]]) -> object:
    name = f"fx_migrations_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(settings.database_url)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
        try:
            return await body(_database_url(name))
        finally:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await admin.close()


async def _upgrade_in_subprocess(url: str) -> asyncio.subprocess.Process:
    # Alembic keeps per-process global state, so concurrent upgrades are separate processes (like real boots).
    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import asyncio, sys; from app.migrations.runner import upgrade_to_head; asyncio.run(upgrade_to_head(sys.argv[1]))",
        url,
        cwd=str(Path(__file__).parents[1]),
    )


async def _fresh_database_upgrades(url: str) -> tuple[str, list[str], list[tuple[int, int]], list[str], bool]:
    # Two concurrent upgrades (the advisory lock serialises them), then a third.
    processes = [await _upgrade_in_subprocess(url) for _ in range(2)]
    assert [await process.wait() for process in processes] == [0, 0]
    await runner.upgrade_to_head(url)
    conn = await asyncpg.connect(url)
    try:
        version = await conn.fetchval("SELECT version_num FROM alembic_version")
        tables = [row["table_name"] for row in await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name"
        )]
        section_counts = [
            (row["section_order"], row["count"])
            for row in await conn.fetch(
                "SELECT section_order, COUNT(*) AS count FROM signal_static GROUP BY section_order ORDER BY section_order"
            )
        ]
        endpoints = [
            row["signal_text"]
            for row in await conn.fetch(
                "SELECT signal_text FROM signal_static WHERE signal_key IN ('sliding-window-01-01', 'sliding-window-13-10') ORDER BY signal_key"
            )
        ]
        section_intro_exists = bool(await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_name = 'signal_static' AND column_name = 'section_intro')"
        ))
    finally:
        await conn.close()
    return version, tables, section_counts, endpoints, section_intro_exists


@pytest.mark.integration
def test_migrations_run_twice_cleanly_on_a_fresh_database() -> None:
    version, tables, section_counts, endpoints, section_intro_exists = _run_integration(
        lambda: _with_scratch_database(_fresh_database_upgrades)
    )

    script = ScriptDirectory.from_config(runner.alembic_config(settings.database_url))
    assert version == script.get_current_head()
    for table in ("alembic_version", "seed_state", "submission", "recall_question", "signal_definition", "signal_static", "playlist"):
        assert table in tables
    assert "problem" not in tables
    assert [count for _section, count in section_counts] == [13, 12, 13, 7, 9, 17, 9, 14, 15, 9, 13, 18, 10]
    assert sum(count for _section, count in section_counts) == 159
    assert endpoints == [
        "A sliding-window candidate answer is a contiguous subarray, substring, or time interval.",
        "A sliding-window explanation identifies an alternative algorithm for inputs that break the window assumption.",
    ]
    assert section_intro_exists is False
    assert not {"problem_skill", "problem_technique", "skill", "technique"} & set(tables)


LEGACY_SHAPE = """
ALTER TABLE algorithm DROP COLUMN signal_spec;
ALTER TABLE submission ADD COLUMN migration_key VARCHAR(120);
CREATE INDEX idx_submission_migration_key ON submission(migration_key);
ALTER TABLE signal_definition DROP COLUMN description;
INSERT INTO algorithm (slug, name) VALUES ('fx-algo', 'Fx');
INSERT INTO problem (slug, algorithm_slug, title, difficulty, code) VALUES ('fx-problem', 'fx-algo', 'Fx', 'Easy', 'pass');
"""


async def _legacy_database_upgrades(url: str) -> dict[str, object]:
    default = DEFAULT_MCQ_DEFINITIONS[0]
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(BASELINE_SQL.read_text(encoding="utf-8"))
        await conn.execute(LEGACY_SHAPE)
        await conn.execute(
            """
            INSERT INTO signal_definition (key, modality, label, source, primitive, role)
            VALUES ($1, 'mcq', $2, 'jev', 'noul', 'dimension')
            """,
            default["key"],
            default["label"],
        )
        unstamped_id = await conn.fetchval(
            """INSERT INTO submission (answer, signals) VALUES ('a', '{"elapsed_ms": 1, "evaluation": {"score": 1}}')
            RETURNING id"""
        )
        unlinked_id = await conn.fetchval(
            "INSERT INTO submission (answer, generated_card_id) VALUES ('b', 'core-algorithm-fx-problem') RETURNING id"
        )
    finally:
        await conn.close()

    await runner.upgrade_to_head(url)
    await runner.upgrade_to_head(url)

    conn = await asyncpg.connect(url)
    try:
        columns = {
            (row["table_name"], row["column_name"])
            for row in await conn.fetch("SELECT table_name, column_name FROM information_schema.columns")
        }
        return {
            "version": await conn.fetchval("SELECT version_num FROM alembic_version"),
            "old_table": await conn.fetchval("SELECT to_regclass('public.problem')::text"),
            "copied_catalog_rows": await conn.fetchval("SELECT count(*) FROM recall_question WHERE target_kind = 'catalog'"),
            "signal_spec": ("algorithm", "signal_spec") in columns,
            "migration_key": ("submission", "migration_key") in columns,
            "legacy_taxonomy": {table for table, _column in columns} & {"problem_skill", "problem_technique", "skill", "technique"},
            "stamped": (await fetch_evaluations(conn, [unstamped_id]))[unstamped_id]["signalSpec"],
            "linked": await conn.fetchval(
                "SELECT q.problem_slug FROM submission s JOIN recall_question q ON q.id = s.recall_question_id WHERE s.id = $1",
                unlinked_id,
            ),
            "description": await conn.fetchval(
                "SELECT description FROM signal_definition WHERE key = $1", default["key"]
            ),
            "fk": await conn.fetchval(
                "SELECT COUNT(*) FROM pg_constraint WHERE conname = 'recall_question_problem_slug_fkey'"
            ),
        }
    finally:
        await conn.close()


@pytest.mark.integration
def test_migrations_upgrade_a_pre_alembic_database_and_rerun_cleanly() -> None:
    result = _run_integration(lambda: _with_scratch_database(_legacy_database_upgrades))

    script = ScriptDirectory.from_config(runner.alembic_config(settings.database_url))
    assert result["version"] == script.get_current_head()
    assert result["old_table"] is None
    assert result["copied_catalog_rows"] == 0
    assert result["signal_spec"] is False  # recall specs are signal_definition rows now (0013)
    assert result["migration_key"] is False
    assert result["legacy_taxonomy"] == set()
    assert result["stamped"] == {"algorithm": "default", "version": 0}
    assert result["linked"] == "fx-problem"
    assert result["description"] == DEFAULT_MCQ_DEFINITIONS[0]["description"]
    assert result["fk"] == 0  # the retired problem table has no remaining FK
