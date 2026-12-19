"""Tier 2 LLM viability gate and idiom adaptation for structurally divergent learner code.

Only invoked when Tier 1 AST analysis sees that the learner's partial/complete attempt uses a
structurally different approach from the reference (e.g. a nested ``dfs`` helper vs. direct
recursion, or an iterative stack vs. recursion). The LLM strictly gates viability so dead-end
misconceptions (e.g. a bare ``while root:`` loop without a stack on binary tree path sum) are
rejected rather than cemented.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core import code_checks
from app.core.generator import common
from app.core.generator.prompt_pieces import Pieces, render
from app.core.llm import CallJson, LlmCall, call_llm_json_with, complete_json_with_fallback
from app.core.target_adaptation import normalize_code

PIECES: Pieces = {
    **common.PIECES,
    "role": (
        "You evaluate whether a learner's partial or complete Python implementation uses a sound, "
        "algorithmically viable alternative idiom for the target algorithm, and if so, complete a "
        "clean reference solution in the learner's idiom and naming style."
    ),
    "guardrail": (
        "VIABILITY GATE (STRICT): Set viable=true ONLY if the learner's already-written code is a "
        "genuinely valid, bug-free prefix (or complete solution) of a correct algorithm that preserves "
        "the core problem requirements and time/space complexity (for example: using a nested dfs helper "
        "with an accumulator instead of subtracting target, or an iterative stack instead of recursion). "
        "Set viable=false if the learner's written code contains a logic bug, broken loop invariant, "
        "wrong condition, wrong parameter arity, or dead-end approach (for example: a bare `while root:` "
        "loop without a stack to traverse a binary tree, or `while stack or out:`). Never silently "
        "patch or rewrite broken learner logic just to set viable=true."
    ),
    "adapt": (
        "When viable=true, return adaptedTarget as raw Python code (no markdown fences, no comments, "
        "4-space indentation, concise PEP 8) that preserves the learner's exact verified prefix lines, "
        "function name, parameter names, variable names, and idiom verbatim, and cleanly completes "
        "only the remaining lines needed for a full, correct solution. When viable=false, return an "
        "empty string for adaptedTarget."
    ),
    "shape": (
        'Return strict JSON: {"viable": true|false, "adaptedTarget": "...", "reason": "one short sentence"}.'
    ),
}
PROMPT_KEYS = ("role", "common.data-guard", "guardrail", "adapt", "common.pep8", "shape")

CALL = LlmCall(max_tokens=1400, timeout_seconds=30, temperature=0.1)
RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.3,)


@dataclass(frozen=True)
class IdiomAdaptationResult:
    viable: bool
    adapted_target: str
    reason: str


def system_prompt() -> str:
    return render(PIECES, PROMPT_KEYS)


def payload(*, card_title: str, prompt: str, reference_target: str, learner_code: str) -> dict[str, Any]:
    return {
        "cardTitle": card_title,
        "task": prompt,
        "referenceTarget": reference_target,
        "learnerCode": learner_code,
    }


def parse(reply: Any, *, reference_target: str) -> IdiomAdaptationResult | None:
    if not isinstance(reply, dict):
        return None
    viable = reply.get("viable")
    if not isinstance(viable, bool):
        return None
    reason = str(reply.get("reason") or "").strip()[:300]
    if not viable:
        return IdiomAdaptationResult(viable=False, adapted_target="", reason=reason)

    raw_adapted = reply.get("adaptedTarget")
    if not isinstance(raw_adapted, str) or not raw_adapted.strip() or "```" in raw_adapted:
        return None
    adapted = normalize_code(raw_adapted)
    if code_checks.is_blank(adapted) or not code_checks.parses(adapted):
        return None
    if code_checks.missing_return(reference_target, adapted):
        return None
    ref_line_count = len(normalize_code(reference_target).splitlines())
    if len(adapted.splitlines()) > max(ref_line_count * 2 + 6, 30):
        return None
    return IdiomAdaptationResult(viable=True, adapted_target=adapted, reason=reason)


async def evaluate_idiom_adaptation(
    *,
    card_title: str,
    prompt: str,
    reference_target: str,
    learner_code: str,
    provider: str = "",
    call_json: CallJson = call_llm_json_with,
) -> IdiomAdaptationResult | None:
    """Ask the LLM whether ``learner_code`` is a viable alternative idiom and complete it if so."""
    data = payload(
        card_title=card_title,
        prompt=prompt,
        reference_target=reference_target,
        learner_code=learner_code,
    )
    try:
        result, _used = await complete_json_with_fallback(
            system_prompt(),
            data,
            provider,
            lambda reply: parse(reply, reference_target=reference_target),
            call=CALL,
            retry_delays=RETRY_DELAYS_SECONDS,
            call_json=call_json,
        )
        return result
    except Exception:
        return None
