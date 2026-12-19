from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.generator.target_adaptation import IdiomAdaptationResult, parse as parse_idiom_reply
from app.core.target_adaptation import (
    adapt_target_deterministic,
    apply_naming_map,
    extract_naming_map,
    is_structurally_divergent,
)
from app.main import create_app
from app.models import AdaptTargetRequest
from app.services import target_adaptation_service

PATH_SUM_REF = """def tree_has_path_sum(root, target):
    if not root:
        return False
    if not root.left and not root.right:
        return root.val == target
    return tree_has_path_sum(root.left, target - root.val) or tree_has_path_sum(root.right, target - root.val)"""

INORDER_REF = """def inorder_iterative(root):
    stack, out = [], []
    while stack or root:
        while root:
            stack.append(root)
            root = root.left
        root = stack.pop()
        out.append(root.val)
        root = root.right
    return out"""


# ─── Tier 1: Deterministic AST naming & guardrails ───


def test_tier1_renames_function_and_recursive_calls_on_incomplete_prefix() -> None:
    learner = """def root_path_sum(root, target):
    if not root:
        return False
    if not root.left and not root.right:
"""
    result = adapt_target_deterministic(PATH_SUM_REF, learner)
    assert result.naming_map == {"tree_has_path_sum": "root_path_sum"}
    assert result.divergent is False
    assert result.adapted_target.startswith("def root_path_sum(root, target):")
    assert "return root_path_sum(root.left, target - root.val) or root_path_sum(root.right, target - root.val)" in result.adapted_target
    # Attributes stay untouched.
    assert "root.val" in result.adapted_target
    assert "root.left" in result.adapted_target


def test_tier1_renames_params_and_locals_preserving_attributes() -> None:
    learner = """def walk(node):
    st, res = [], []
"""
    result = adapt_target_deterministic(INORDER_REF, learner)
    assert result.naming_map == {
        "inorder_iterative": "walk",
        "root": "node",
        "stack": "st",
        "out": "res",
    }
    assert result.divergent is False
    assert "def walk(node):" in result.adapted_target
    assert "st, res = [], []" in result.adapted_target
    assert "res.append(node.val)" in result.adapted_target
    assert "node = node.left" in result.adapted_target
    assert "return res" in result.adapted_target


def test_tier1_guardrail_rejects_wrong_parameter_arity() -> None:
    learner = """def root_path_sum(root):
    if not root:
        return False
"""
    assert extract_naming_map(PATH_SUM_REF, learner) == {}


def test_tier1_guardrail_never_remaps_buggy_expression_and_flags_divergence() -> None:
    learner = """def inorder_stack(root):
    stack, out = [], []
    while stack or out:
        while root:
            stack.append(root.left)
"""
    result = adapt_target_deterministic(INORDER_REF, learner)
    # Function name is valid, but `root` must NOT be remapped to `out`.
    assert result.naming_map == {"inorder_iterative": "inorder_stack"}
    assert result.divergent is True


def test_tier1_guardrail_blocks_keywords_builtins_and_collisions() -> None:
    assert extract_naming_map(PATH_SUM_REF, "def list(root, target):\n    pass") == {}
    # Renaming `root` to `target` when `target` is unmapped would collide; swap is allowed, collision is dropped.
    assert apply_naming_map(PATH_SUM_REF, {"root": "target"}) == PATH_SUM_REF
    swapped = apply_naming_map(PATH_SUM_REF, {"root": "node", "target": "rem"})
    assert "def tree_has_path_sum(node, rem):" in swapped
    assert "node.val == rem" in swapped


def test_tier1_tolerates_incomplete_trailing_fragment() -> None:
    learner = """def root_path_sum(root, target):
    if not root:
        return False
    if n"""
    result = adapt_target_deterministic(PATH_SUM_REF, learner)
    assert result.naming_map == {"tree_has_path_sum": "root_path_sum"}
    assert result.divergent is False


def test_tier1_respects_nested_scope_shadowing() -> None:
    ref = """def f(x):
    g = lambda x: x + 1
    return g(x)"""
    renamed = apply_naming_map(ref, {"f": "fn", "x": "val"})
    assert "def fn(val):" in renamed
    assert "g = lambda x: x + 1" in renamed
    assert "return g(val)" in renamed


def test_divergence_detects_nested_helper_idiom() -> None:
    learner = """def root_path_sum(root, target):
    def dfs(node, acc):
        if not node:
            return False
"""
    result = adapt_target_deterministic(PATH_SUM_REF, learner)
    assert result.naming_map == {"tree_has_path_sum": "root_path_sum"}
    assert result.divergent is True
    assert is_structurally_divergent(result.adapted_target, learner) is True


# ─── Tier 2: LLM viability parser & service orchestration ───


def test_tier2_parser_enforces_viability_and_python_guardrails() -> None:
    assert parse_idiom_reply({"viable": False, "adaptedTarget": "", "reason": "while loop cannot backtrack"}, reference_target=PATH_SUM_REF) == IdiomAdaptationResult(
        viable=False, adapted_target="", reason="while loop cannot backtrack"
    )
    # Rejects markdown fences, syntax errors, and missing returns.
    assert parse_idiom_reply({"viable": True, "adaptedTarget": "```python\ndef f(): return 1\n```"}, reference_target=PATH_SUM_REF) is None
    assert parse_idiom_reply({"viable": True, "adaptedTarget": "def f(:\n"}, reference_target=PATH_SUM_REF) is None
    assert parse_idiom_reply({"viable": True, "adaptedTarget": "def f(root, target):\n    x = 1"}, reference_target=PATH_SUM_REF) is None

    valid_idiom = """def root_path_sum(root, target):
    def dfs(node, acc):
        if not node:
            return False
        acc += node.val
        if not node.left and not node.right:
            return acc == target
        return dfs(node.left, acc) or dfs(node.right, acc)
    return dfs(root, 0)"""
    parsed = parse_idiom_reply({"viable": True, "adaptedTarget": valid_idiom, "reason": "Valid accumulator DFS"}, reference_target=PATH_SUM_REF)
    assert parsed is not None
    assert parsed.viable is True
    assert parsed.adapted_target == valid_idiom


@pytest.mark.asyncio
async def test_adapt_target_service_uses_tier1_without_llm_when_not_divergent(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    async def fake_llm(**_kwargs):
        nonlocal called
        called = True
        return None

    monkeypatch.setattr(target_adaptation_service, "evaluate_idiom_adaptation", fake_llm)
    res = await target_adaptation_service.adapt_target(
        AdaptTargetRequest(
            cardId="core-algorithm-tree_has_path_sum",
            cardTitle="Root-to-Leaf Path Sum",
            prompt="Carry remaining target down the recursive path.",
            referenceTarget=PATH_SUM_REF,
            learnerCode="def root_path_sum(root, target):\n    if not root:\n        return False\n    if not root.left and not root.right:\n",
        )
    )
    assert called is False
    assert res.adaptedBy == "naming"
    assert res.viable is True
    assert res.namingMap == {"tree_has_path_sum": "root_path_sum"}
    assert res.adaptedTarget.startswith("def root_path_sum(root, target):")


@pytest.mark.asyncio
async def test_adapt_target_service_accepts_viable_idiom_and_rejects_dead_end(monkeypatch: pytest.MonkeyPatch) -> None:
    valid_idiom = """def root_path_sum(root, target):
    def dfs(node, acc):
        if not node:
            return False
        acc += node.val
        if not node.left and not node.right:
            return acc == target
        return dfs(node.left, acc) or dfs(node.right, acc)
    return dfs(root, 0)"""

    async def fake_viable(**_kwargs):
        return IdiomAdaptationResult(viable=True, adapted_target=valid_idiom, reason="Valid nested DFS")

    monkeypatch.setattr(target_adaptation_service, "evaluate_idiom_adaptation", fake_viable)
    res = await target_adaptation_service.adapt_target(
        AdaptTargetRequest(
            cardId="core-algorithm-tree_has_path_sum",
            cardTitle="Root-to-Leaf Path Sum",
            prompt="Carry remaining target down the recursive path.",
            referenceTarget=PATH_SUM_REF,
            learnerCode="def root_path_sum(root, target):\n    def dfs(node, acc):\n        if not node:\n            return False\n",
        )
    )
    assert res.adaptedBy == "idiom"
    assert res.viable is True
    assert res.adaptedTarget == valid_idiom

    async def fake_dead_end(**_kwargs):
        return IdiomAdaptationResult(viable=False, adapted_target="", reason="A bare while loop cannot branch left and right.")

    monkeypatch.setattr(target_adaptation_service, "evaluate_idiom_adaptation", fake_dead_end)
    rejected = await target_adaptation_service.adapt_target(
        AdaptTargetRequest(
            cardId="core-algorithm-tree_has_path_sum",
            cardTitle="Root-to-Leaf Path Sum",
            prompt="Carry remaining target down the recursive path.",
            referenceTarget=PATH_SUM_REF,
            learnerCode="def root_path_sum(root, target):\n    if not root:\n        return False\n    while root:\n        pass",
        )
    )
    assert rejected.adaptedBy == "naming"
    assert rejected.viable is False
    # Still preserves the valid signature rename while rejecting the broken while loop.
    assert rejected.adaptedTarget.startswith("def root_path_sum(root, target):")
    assert "while root:" not in rejected.adaptedTarget


@pytest.mark.asyncio
async def test_variant_overlay_and_verified_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    store: dict[str, dict] = {}

    async def fake_fetch_many(card_ids: list[str]):
        return {cid: store[cid] for cid in card_ids if cid in store}

    async def fake_upsert(*, card_id: str, adapted_target: str, source: str, naming_map=None):
        row = {"card_id": card_id, "adapted_target": adapted_target, "source": source, "naming_map": naming_map or {}}
        store[card_id] = row
        return row

    async def fake_delete(card_id: str):
        return store.pop(card_id, None) is not None

    monkeypatch.setattr(target_adaptation_service.card_learner_variant_repository, "fetch_variants_for_cards", fake_fetch_many)
    monkeypatch.setattr(target_adaptation_service.card_learner_variant_repository, "upsert_variant", fake_upsert)
    monkeypatch.setattr(target_adaptation_service.card_learner_variant_repository, "delete_variant", fake_delete)

    renamed = apply_naming_map(PATH_SUM_REF, {"tree_has_path_sum": "root_path_sum"})
    await target_adaptation_service.persist_verified_variant(
        card_id="core-algorithm-tree_has_path_sum",
        canonical_reference=PATH_SUM_REF,
        verified_code=renamed,
        modality="ghost-rep",
    )
    assert store["core-algorithm-tree_has_path_sum"]["source"] == "naming"
    assert store["core-algorithm-tree_has_path_sum"]["naming_map"] == {"tree_has_path_sum": "root_path_sum"}

    drills = [{
        "id": "core-algorithm-tree_has_path_sum",
        "solution": PATH_SUM_REF,
        "templateTargets": {"algorithm": PATH_SUM_REF, "inline": PATH_SUM_REF, "coreShape": PATH_SUM_REF},
    }]
    overlaid = await target_adaptation_service.apply_learner_variants(drills)
    assert overlaid[0]["solution"] == renamed
    assert overlaid[0]["templateTargets"]["algorithm"] == renamed
    # Original dict untouched.
    assert drills[0]["solution"] == PATH_SUM_REF

    # Returning to canonical clears the stored variant.
    await target_adaptation_service.persist_verified_variant(
        card_id="core-algorithm-tree_has_path_sum",
        canonical_reference=PATH_SUM_REF,
        verified_code=PATH_SUM_REF,
        modality="total-recall",
    )
    assert "core-algorithm-tree_has_path_sum" not in store


def test_adapt_target_endpoint_returns_adapted_code() -> None:
    app = create_app()
    client = TestClient(app)
    resp = client.post(
        "/api/coach/adapt-target",
        json={
            "cardId": "core-algorithm-tree_has_path_sum",
            "cardTitle": "Root-to-Leaf Path Sum",
            "prompt": "Carry remaining target down the recursive path.",
            "referenceTarget": PATH_SUM_REF,
            "learnerCode": "def root_path_sum(root, target):\n    if not root:\n        return False\n",
            "allowLlm": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["adaptedBy"] == "naming"
    assert body["adaptedTarget"].startswith("def root_path_sum(root, target):")
    assert "root_path_sum(root.left" in body["adaptedTarget"]
