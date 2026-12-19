"""A recall card's prompt and its prompt detail (a plain-English question, an example, related problems)."""

from __future__ import annotations

import re
from typing import Any

from app.core.focused_core_algorithm_cards import focused_profile
from app.core.generator.text import clean_concise_prompt, display_label
from app.core.taxonomy import algorithm_slug, slugify

# Why each pattern helps, and what to code; used when a card has no usable prompt of its own.
PATTERN_PROMPTS = {
    "sliding-window": ("turn one pass into a valid-range search", "code the expand/shrink/update-best loop"),
    "two-pointers": ("use order to eliminate the losing side", "code the inward pointer scan"),
    "binary-search": ("exploit sorted data by discarding half", "code the midpoint discard loop"),
    "dynamic-programming": ("reuse solved state instead of recomputing", "code the state-transition loop"),
    "dp": ("reuse solved state instead of recomputing", "code the state-transition loop"),
    "graph-traversal": ("expand the frontier and visit each state once", "code the frontier plus visited loop"),
    "dfs-bfs": ("expand the frontier and visit each state once", "code the frontier plus visited loop"),
    "backtracking": ("explore choices cleanly and undo without drift", "code the choose/recurse/undo loop"),
    "heap": ("keep the best candidates at the top", "code the push/prune heap loop"),
    "union-find": ("treat components as roots and merge fast", "code the find/union component loop"),
    "intervals": ("sort boundaries so overlap becomes local", "code the sort-and-merge sweep"),
    "prefix-sums": ("turn range sums into constant-time lookups", "code the prefix query loop"),
    "monotonic-stack": ("keep only candidates that still matter", "code the pop-then-push stack loop"),
    "stack": ("keep only candidates that still matter", "code the pop-then-push stack loop"),
}
DEFAULT_PATTERN_PROMPT = ("lean on the reusable pattern instead of brute force", "code the reusable pattern loop")


def _extract_function_signature(target: str) -> tuple[str, str, str]:
    first_line = next((line.strip() for line in str(target or "").splitlines() if line.strip()), "")
    match = re.match(r"def\s+([A-Za-z_]\w*)\s*\(([^)]*)\):", first_line)
    if not match:
        return "solve", "", "solve()"
    name = match.group(1)
    params = match.group(2).strip()
    return name, params, f"{name}({params})"


def plain_english_prompt_detail(pattern: str, method: str) -> dict[str, Any]:
    """The handwritten plain-English question, example and related problems for a pattern's method."""
    profile = focused_profile(pattern, method)
    return {
        "plainEnglish": str(profile.get("plainEnglish", "")),
        "interviewQuestion": str(profile.get("interviewQuestion", "")),
        "inputExample": str(profile.get("inputExample", "")),
        "outputExample": str(profile.get("outputExample", "")),
        "explanation": str(profile.get("explanation", "")),
        "brassTacks": str(profile.get("brassTacks", "")),
        "leetcodeExamples": [str(example) for example in profile.get("leetcodeExamples", [])],
    }


def _prompt_mentions_pattern_or_move(prompt: str, pattern_slug: str, target: str) -> bool:
    normalized = re.sub(r"[^a-z0-9_+\-\s]", " ", prompt.lower())
    tokens = {token for token in normalized.split() if len(token) >= 3}
    pattern_tokens = {token for token in pattern_slug.replace("-", " ").split() if len(token) >= 3}
    entry_tokens = {
        token
        for token in re.sub(r"[^a-z0-9_+\-\s]", " ", _extract_function_signature(target)[2].lower()).split()
        if len(token) >= 3
    }
    move_tokens = {
        "window", "shrink", "expand", "pointer", "midpoint", "interval", "frontier", "visited",
        "recurse", "undo", "heap", "prefix", "stack", "merge", "union", "state", "transition",
    }
    return bool(tokens & (pattern_tokens | entry_tokens | move_tokens))


def _prompt_is_generic(raw_prompt: str, pattern_slug: str, target: str) -> bool:
    normalized = re.sub(r"\s+", " ", raw_prompt.lower()).strip()
    if not normalized:
        return True
    generic_phrases = (
        "fill ",
        "complete ",
        "write ",
        "type ",
        "recall ",
        "rebuild ",
        "remember ",
    )
    generic_nouns = ("template", "scaffold", "outline", "algorithm", "code", "prompt")
    if (
        len(normalized.split()) <= 7
        and any(normalized.startswith(phrase) for phrase in generic_phrases)
        and any(noun in normalized for noun in generic_nouns)
        and not _prompt_mentions_pattern_or_move(normalized, pattern_slug, target)
    ):
        return True
    return False


def recall_prompt(pattern: str, prompt: str, target: str, max_chars: int) -> str:
    """The card's prompt, shortened; one made from the pattern when it is missing or says nothing ("Recall the code")."""
    concise = clean_concise_prompt(prompt, max_chars)
    if not _prompt_is_generic(concise, slugify(pattern), target):
        return concise
    why, move = PATTERN_PROMPTS.get(algorithm_slug(pattern), DEFAULT_PATTERN_PROMPT)
    return f"{display_label(pattern) or 'Algorithm'}: {why}; {move}."
