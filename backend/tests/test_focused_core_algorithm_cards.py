"""The curated prompt detail for every skill-map method."""

from __future__ import annotations

import re

from app.core.focused_core_algorithm_cards import focused_profile


def test_focused_core_algorithm_catalog_covers_skill_map_methods() -> None:
    skill_map_methods = [
        ("Sliding Window", ["fixed vs variable window", "expand / shrink rhythm", "frequency maps", "valid window rule", "window score updates"]),
        ("Two Pointers", ["same-direction scan", "opposing pointers", "sorted-array leverage", "dedupe rules", "pointer move rule"]),
        ("Binary Search", ["left / right bounds", "mid calculation", "search on answer", "first / last occurrence", "boundary rule handling"]),
        ("DFS / BFS", ["base-case guards", "visited tracking", "pre / post-order thinking", "queue frontier management", "level-by-level expansion"]),
        ("Backtracking", ["choice / explore / undo", "path state", "pruning conditions", "start index control", "result collection"]),
        ("Heap / Priority Queue", ["top-k maintenance", "min vs max heap choice", "push / pop discipline", "stream processing", "lazy deletion patterns"]),
        ("Union Find", ["parent initialization", "find with compression", "union by rank / size", "component counting", "cycle detection"]),
        ("Dynamic Programming", ["overlapping subproblem recognition", "optimal substructure recognition", "state definition", "transition equation", "base cases", "top-down memoization", "bottom-up tabulation", "iteration order", "state dimensions and boundaries", "solution reconstruction", "time and space optimization", "correctness reasoning", "complexity analysis"]),
        ("Graph Traversal", ["adjacency representation", "start state selection", "topological ordering", "indegree bookkeeping", "shortest-path framing"]),
        ("Intervals", ["sort by start / end", "merge overlap logic", "sweep decisions", "room / resource counting", "boundary comparisons"]),
        ("Prefix Sums", ["running total setup", "sum-to-index map", "subarray difference trick", "mod remainder buckets", "constant-time range queries"]),
        ("Monotonic Stack", ["increasing vs decreasing stack", "next greater / smaller", "pop trigger rule", "index storage", "span / area computation"]),
    ]

    for pattern, methods in skill_map_methods:
        prompts: list[str] = []
        skeletons: list[str] = []
        for method in methods:
            profile = focused_profile(pattern, method)
            title, prompt, hint, skeleton = (profile[key] for key in ("title", "prompt", "hint", "skeleton"))
            difficulty, target_terms = profile["difficulty"], profile["targetTerms"]

            assert title
            assert prompt
            assert hint
            assert difficulty in {"Easy", "Med.", "Hard"}
            assert skeleton
            assert target_terms
            compile(skeleton, f"<{pattern}:{method}>", "exec")
            assert any(term.lower() in skeleton.lower() for term in target_terms)
            assert ";" not in skeleton
            assert not re.search(r"^\s*(if|elif|else|for|while)[^\n]*:[^\n]*\S", skeleton, re.MULTILINE)
            prompts.append(prompt)
            skeletons.append(skeleton)

        assert len(set(prompts)) == len(prompts)
        assert len(set(skeletons)) == len(skeletons)

    assert focused_profile("Sliding Window", "fixed vs variable window")["difficulty"] == "Easy"
    assert focused_profile("Sliding Window", "frequency maps")["difficulty"] == "Med."
    assert focused_profile("Heap / Priority Queue", "push / pop discipline")["difficulty"] == "Hard"
    assert focused_profile("Intervals", "sweep decisions")["difficulty"] == "Hard"
    assert focused_profile("Prefix Sums", "constant-time range queries")["difficulty"] == "Easy"
    assert focused_profile("Monotonic Stack", "pop trigger rule")["difficulty"] == "Hard"
