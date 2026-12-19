from __future__ import annotations

from app.core.generator import prompts
from app.core.generator.code_style import apply_specimen_tuning_to_target
from app.core.generator.inline_notes import normalize_inline_template_target
from app.core.generator.text import clean_concise_prompt


def test_clean_concise_prompt_truncates_on_word_boundary() -> None:
    text = "This is a very long prompt that should be shortened for concise output behavior"
    compact = clean_concise_prompt(text, max_chars=40)
    assert compact.endswith("...")
    assert len(compact) <= 43


def test_clean_concise_prompt_normalizes_whitespace() -> None:
    assert clean_concise_prompt(" Recall   the\tpattern ", max_chars=80) == "Recall the pattern"


def test_specimen_tuning_normalizes_python_skeletons_to_pep8() -> None:
    target = (
        "from collections import deque\n"
        "def bfs(start, graph):\n"
        "   if start not in graph:\n"
        "       return []\n"
        "   q = deque([start])\n"
        "   visited = {start}\n"
        "   out = []\n"
        "   while q:\n"
        "       node = q.popleft()\n"
        "       out.append(node)\n"
        "       for ngbr in graph[node]:\n"
        "           if ngbr not in visited:\n"
        "               visited.add(ngbr)\n"
        "               q.append(ngbr)\n"
        "   return out"
    )

    styled = apply_specimen_tuning_to_target(
        target,
        {"typeHints": "omit", "comments": "omit", "variableNames": "readable"},
    )

    assert styled == (
        "from collections import deque\n"
        "\n"
        "def bfs(start, graph):\n"
        "    if start not in graph:\n"
        "        return []\n"
        "    queue = deque([start])\n"
        "    visited = {start}\n"
        "    output = []\n"
        "    while queue:\n"
        "        node = queue.popleft()\n"
        "        output.append(node)\n"
        "        for neighbor in graph[node]:\n"
        "            if neighbor not in visited:\n"
        "                visited.add(neighbor)\n"
        "                queue.append(neighbor)\n"
        "    return output"
    )


def test_inline_template_normalization_does_not_duplicate_existing_notes() -> None:
    target = (
        "def lower_bound(nums, target):\n"
        "    left, right = 0, len(nums)                  update state for next decision\n"
        "    while left < right:                         restore rule before continuing\n"
        "        mid = left + (right - left) // 2        update state for next decision\n"
        "                                                answer stays inside bounds\n"
        "        if nums[mid] < target:\n"
        "            left = mid + 1                      update state for next decision\n"
        "        else:\n"
        "            right = mid\n"
        "    return left                                 return final answer"
    )

    normalized = normalize_inline_template_target("binary-search", target)

    assert "update state for next decision  update state for next decision" not in normalized
    assert "restore rule before continuing  restore rule before continuing" not in normalized
    assert "return final answer  return final answer" not in normalized


def test_inline_template_normalization_refines_dynamic_programming_notes() -> None:
    target = (
        "def max_non_adjacent_sum(nums):\n"
        "    if not nums:\n"
        "        return 0                                return final answer\n"
        "    take = 0                                    update state for next decision\n"
        "    skip = 0                                    update state for next decision\n"
        "    for x in nums:\n"
        "        take, skip = skip + x, max(skip, take)  update state for next decision  update state for next decision\n"
        "                                                state depends on solved states\n"
        "    return max(take, skip)                      return final answer"
    )

    normalized = normalize_inline_template_target("dynamic-programming", target)

    assert "best if previous was taken" in normalized
    assert "best if previous was skipped" in normalized
    assert "take x or skip x" in normalized
    assert "take skip summarize processed prefix" in normalized
    assert "best of final choices" in normalized
    assert "update state for next decision" not in normalized
    assert "state depends on solved states" not in normalized


def test_inline_template_normalization_keeps_sliding_window_notes_sparse() -> None:
    target = (
        "def slide_counts(s, k):\n"
        "    if k <= 0 or k > len(s):\n"
        "        return []                                        return final answer\n"
        "    freq = {}                                            update state for next decision\n"
        "    for i in range(k):\n"
        "        ch = s[i]                                       update state for next decision\n"
        "                                                             window valid before scoring\n"
        "        freq[ch] = freq.get(ch, 0) + 1    update state for next decision\n"
        "    out = [dict(freq)]                            update state for next decision\n"
        "    for right in range(k, len(s)):\n"
        "        left = right - k                             update state for next decision\n"
        "        add = s[right]                             update state for next decision\n"
        "        rem = s[left]                               update state for next decision\n"
        "        freq[add] = freq.get(add, 0) + 1        update state for next decision\n"
        "        freq[rem] -= 1                            update state for next decision\n"
        "        if freq[rem] == 0:\n"
        "            del freq[rem]\n"
        "        out.append(dict(freq))              move through core step\n"
        "    return out                                       return final answer"
    )

    normalized = normalize_inline_template_target("sliding-window", target)

    assert "window valid before scoring" in normalized
    assert "include entering value" in normalized
    assert "remove leaving value" in normalized
    assert "record current window" in normalized
    assert "drop zero count" in normalized
    assert "update state for next decision" not in normalized
    assert "move through core step" not in normalized
    assert "return final answer" not in normalized
    assert "ch = s[i]" in normalized
    assert "ch = s[i]" not in normalized.split("include entering value", 1)[0].splitlines()[-1]


def test_specimen_tuning_omits_hints_comments_and_renames_x_loop_value() -> None:
    target = (
        "from collections import defaultdict\n\n"
        "def longest_at_most_k_distinct(nums: list[int], k: int) -> int:\n"
        "    cnt: dict[int, int] = defaultdict(int)\n"
        "    l = 0\n"
        "    best = 0\n"
        "    for r, x in enumerate(nums):  # expand right\n"
        "        cnt[x] += 1\n"
        "        best = max(best, r - l + 1)\n"
        "    return best"
    )

    styled = apply_specimen_tuning_to_target(
        target,
        {"typeHints": "omit", "comments": "omit", "variableNames": "readable"},
    )

    assert "def longest_at_most_k_distinct(nums, k):" in styled
    assert "cnt = defaultdict(int)" in styled
    assert "# expand right" not in styled
    assert "for r, val in enumerate(nums):" in styled
    assert "cnt[val] += 1" in styled


def test_sample_inputs_come_from_the_function_signature() -> None:
    assert prompts._extract_function_signature("not code") == ("solve", "", "solve()")
    example = prompts._input_example_from_signature("def window(nums: list[int], k: int, s, graph, target=0, n=1, *rest):\n    pass")
    for line in ("nums = [1, 2, 3]", "k = 2", 's = "abc"', "graph = {", "target = 5", "n = 3", "rest = ..."):
        assert line in example
    assert prompts._input_example_from_signature("def f():\n    pass") == "f()"


def test_a_prompt_that_says_nothing_is_replaced_by_the_patterns() -> None:
    for empty in ("", "Recall the code template"):
        assert prompts.recall_prompt("Two Pointers", empty, "def f(nums):\n    pass", 80) == (
            "Two Pointers: use order to eliminate the losing side; code the inward pointer scan."
        )
    assert prompts.recall_prompt("Two Pointers", "Use sorted order; move the losing side.", "", 80) == "Use sorted order; move the losing side."
