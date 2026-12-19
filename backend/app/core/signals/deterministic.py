"""Deterministic signal implementations: computed locally, no Jev question.

A deterministic ``signal_definition`` row names one of these by ``implementation``; the row
sets the key, label, role, axis and weight. The same implementation means the same thing in
every modality. State keys read here:

- every modality: the timing signals read the ``elapsedMs`` measurement (``context.measurements``),
  which only the app can supply; without it they are unavailable (``requires``);
- code modalities: ``submittedAnswer`` and ``referenceSolution``;
- microdrill: ``template`` and ``expectedBlanks`` as well.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core import code_checks
from app.core.signals.base import DeterministicSignal, SignalContext
from app.core.signals.measurements import ELAPSED_MS
from app.core.signals.registry import register_implementation


def _linear_speed(elapsed_ms: int, fast_ms: int, slow_ms: int) -> float:
    fraction = (max(elapsed_ms, 0) - fast_ms) / max(slow_ms - fast_ms, 1)
    return 100.0 * (1 - min(max(fraction, 0.0), 1.0))


def _elapsed_ms(context: SignalContext) -> int:
    return max(int(context.measurements[ELAPSED_MS]), 0)


def _completion_time(context: SignalContext, successful: bool) -> tuple[int, float, str]:
    del successful
    elapsed = _elapsed_ms(context)
    return elapsed, _linear_speed(elapsed, 10_000, 90_000), ""


def code_speed_window(reference: str) -> tuple[int, int]:
    """(fast, slow) in ms for typing ``reference`` from memory: 20s + 4s a line, slow at 5×."""
    lines = len([line for line in reference.splitlines() if line.strip()])
    fast = 20_000 + 4_000 * lines
    return fast, fast * 5


def _code_completion_time(context: SignalContext, successful: bool) -> tuple[int, float, str]:
    del successful
    fast, slow = code_speed_window(str(context.state.get("referenceSolution") or ""))
    elapsed = _elapsed_ms(context)
    return elapsed, _linear_speed(elapsed, fast, slow), f"fast ≤ {fast // 1000}s, slow ≥ {slow // 1000}s"


def _syntax_valid(context: SignalContext, successful: bool) -> tuple[bool, float, str]:
    del successful
    valid = code_checks.parses(str(context.state.get("submittedAnswer") or ""))
    return valid, 100.0 if valid else 0.0, "" if valid else "The answer is not valid Python."


def _structural_match(context: SignalContext, successful: bool) -> tuple[bool, float, str]:
    del successful
    reference = str(context.state.get("referenceSolution") or "")
    submitted = str(context.state.get("submittedAnswer") or "")
    if code_checks.structural_match(reference, submitted):
        return True, 100.0, "Same program as the reference, up to names and formatting."
    similarity = code_checks.structural_similarity(reference, submitted)
    return False, similarity * 100, f"{round(similarity * 100)}% similar to the reference."


def missed_line_count(reference: str, submitted: str) -> int:
    """Lines that differ from the reference's line at the same position, trailing whitespace
    ignored, over the longer of the two. The practice screen's line review counts the same way
    (``computeLineReview`` in ``src/features/practice/lib/lineReview.ts``)."""
    expected = [line.rstrip() for line in reference.replace("\r\n", "\n").split("\n")]
    actual = [line.rstrip() for line in submitted.replace("\r\n", "\n").split("\n")]
    total = max(len(expected), len(actual), 1)
    return sum(
        (expected[index] if index < len(expected) else "") != (actual[index] if index < len(actual) else "")
        for index in range(total)
    )


def _missed_lines(context: SignalContext, successful: bool) -> tuple[int, None, str]:
    del successful
    missed = missed_line_count(
        str(context.state.get("referenceSolution") or ""), str(context.state.get("submittedAnswer") or "")
    )
    return missed, None, f"{missed} line{'s' if missed != 1 else ''} differ from the reference."


def _blank_accuracy(context: SignalContext, successful: bool) -> tuple[Sequence[bool] | None, float | None, str]:
    del successful
    template = str(context.state.get("template") or "")
    expected = [str(value) for value in context.state.get("expectedBlanks") or []]
    if not template or not expected:
        return None, None, "No template stored for this drill."
    filled = code_checks.filled_blanks(template, str(context.state.get("submittedAnswer") or ""))
    if filled is None or len(filled) != len(expected):
        return None, 0.0, "The code around the blanks was changed."
    matches = [value == answer.strip() for value, answer in zip(filled, expected, strict=True)]
    return matches, 100.0 * sum(matches) / len(matches), f"{sum(matches)} of {len(matches)} blanks match."


COMPLETION_TIME = register_implementation(DeterministicSignal(
    key="completionTime",
    label="Speed and fluency",
    description="Answer time: 100 at 10s or faster, falling linearly to 0 at 90s.",
    compute=_completion_time,
    role="modifier",
    axis="fluency",
    requires=(ELAPSED_MS,),
))
CODE_COMPLETION_TIME = register_implementation(DeterministicSignal(
    key="codeCompletionTime",
    label="Speed and fluency",
    description="Typing time against the reference's length: 100 within 20s + 4s per line, 0 at five times that.",
    compute=_code_completion_time,
    role="modifier",
    axis="fluency",
    requires=(ELAPSED_MS,),
))
SYNTAX_VALID = register_implementation(DeterministicSignal(
    key="syntaxValid",
    label="Valid Python",
    description="100 when the answer parses as Python, otherwise 0. The code is never run.",
    compute=_syntax_valid,
    role="modifier",
    axis="executable",
))
STRUCTURAL_MATCH = register_implementation(DeterministicSignal(
    key="structuralMatch",
    label="Matches the reference",
    description="100 when the answer is the reference program up to names and formatting; otherwise how similar it is.",
    compute=_structural_match,
    role="dimension",
    axis="fidelity",
))
MISSED_LINES = register_implementation(DeterministicSignal(
    key="missedLines",
    label="Missed lines",
    description="How many lines differ from the reference, line by line (trailing whitespace ignored). Never scored.",
    compute=_missed_lines,
    role="diagnostic",
))
BLANK_ACCURACY = register_implementation(DeterministicSignal(
    key="blankAccuracy",
    label="Blanks filled correctly",
    description="The share of a drill's blanks typed exactly as the stored answers (whitespace ignored).",
    compute=_blank_accuracy,
    role="dimension",
    axis="fidelity",
))
