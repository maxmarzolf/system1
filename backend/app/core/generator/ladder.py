"""Sliding Window Ladder generation: one write-the-function question for a rung."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.contracts.coaching import SlidingWindowLadderRequest
from app.core.generator.base import QuestionGenerator
from app.core.generator.inputs import CardSubject, GenerationInput, LearnerAttempt, UserContext
from app.core.generator.prompt import GeneratorPrompt
from app.core.llm import LlmCall

# The curriculum: each technique's rungs, as (title, contract). Sent to the model in `task`.
RUNGS = {
    "fixed": (
        ("Add window state", "Write a complete tiny function that adds one entering value to a rolling sum or frequency map. Handle a previously unseen key when using counts."),
        ("Remove window state", "Write a complete tiny function that removes one outgoing value from a rolling sum or frequency map. Delete a frequency key when its count reaches zero."),
        ("Advance one window", "Given a state for items[left:left + k], write a complete function that updates it for items[left + 1:left + k + 1]. The learner must identify outgoing index left and incoming index left + k."),
        ("Scan fixed windows", "Write a complete function that scans all width-k windows with incremental state. Score or test only windows of exactly k items."),
        ("Combine fixed window", "Write a complete fixed-width solution that uses entering and leaving updates plus answer timing. Vary the task among matching counts, counting matches, first matching index, or best fixed-window score."),
    ),
    "variable": (
        ("Maintain window state", "Write a complete tiny function that adds or removes one value from a variable window's sum or frequency state."),
        ("Code the validity rule", "Write a complete small function that determines whether a window is valid using its maintained state, such as distinct <= k or replacements needed <= k."),
        ("Repair longest window", "Write a complete variable-window loop that expands right, shrinks while invalid, and records a longest valid answer after repair."),
        ("Minimize valid window", "Write a complete variable-window loop that expands right, records a shortest valid answer, then shrinks while still valid. Use positive numbers or a coverage predicate with a valid monotonic window rule."),
        ("Combine variable window", "Write a complete variable-window solution. Choose the longest-valid or shortest-valid rhythm to fit the current card's objective. State the assumption that makes shrinking safe."),
    ),
}

PROMPT = GeneratorPrompt(
    question=(
        "Write one Python coding question for a rung of the Sliding Window Ladder. `task.technique` is the kind of window, "
        "`task.rungTitle` the rung, and `task.contract` exactly what the learner must write. "
        "Each rep needs a fresh concrete scenario, function name, and parameters or output requirement, practising the same rung skill. "
        "Use readable names. Don't mention a timer or time pressure."
    ),
    context=(
        "The card in `subject` anchors the algorithm and technique, but the question is a transferable exercise, not a copy of the card's solution. "
        "`learner.recentAttempts` show what the learner knows (`strength`) and misses (`weakness`): reinforce a missed decision, keep what they already do well, "
        "and don't switch rungs or repeat a recent question."
    ),
    output=(
        "`question` explains the function's contract, its assumptions and one input/output example, without giving code or the solution. "
        "`starterCode` is only a function signature, an optional docstring and `pass`: no logic, no blanks and no partial solution lines. "
        "`solution` is the complete correct implementation with the same signature, 3 to 35 lines. No Markdown fences."
    ),
)


class LadderReply(BaseModel):
    question: str = Field(min_length=1)
    starterCode: str = Field(min_length=1)
    solution: str = Field(min_length=1)


@dataclass(frozen=True)
class LadderQuestion:
    rung_title: str
    question: str
    starter_code: str
    solution: str


def _first_function(source: str) -> ast.FunctionDef | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    return next((node for node in tree.body if isinstance(node, ast.FunctionDef)), None)


def _is_docstring(node: ast.stmt) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _usable_code(starter: str, solution: str) -> bool:
    """The starter is an empty function, and the solution implements that same function."""
    if len(starter.splitlines()) > 12 or len(solution.splitlines()) > 35:
        return False
    starter_function, solution_function = _first_function(starter), _first_function(solution)
    if starter_function is None or solution_function is None:
        return False
    if starter_function.name != solution_function.name or ast.dump(starter_function.args) != ast.dump(solution_function.args):
        return False
    body = starter_function.body
    if not all(isinstance(node, ast.Pass) or _is_docstring(node) for node in body) or not any(isinstance(node, ast.Pass) for node in body):
        return False
    return any(not isinstance(node, (ast.Expr, ast.Pass)) for node in solution_function.body)


def _repeats_recent(question: str, user: UserContext) -> bool:
    return any(
        previous.question.strip() and question.casefold().startswith(previous.question.strip().casefold())
        for previous in user.recentAttempts
    )


class LadderGenerator(QuestionGenerator[CardSubject, LadderReply, LadderQuestion]):
    label = "Ladder question"
    prompt = PROMPT
    reply_model = LadderReply
    call = LlmCall(max_tokens=2400, timeout_seconds=45, temperature=0.5)

    def build(self, reply: LadderReply, source: GenerationInput[CardSubject]) -> LadderQuestion | None:
        question, starter, solution = reply.question.strip(), reply.starterCode.strip(), reply.solution.strip()
        if not question or any(mark in text for mark in ("```", "___", "{{missing}}") for text in (question, starter, solution)):
            return None
        if not _usable_code(starter, solution) or _repeats_recent(question, source.user):
            return None
        return LadderQuestion(source.task["rungTitle"], question, starter, solution)


def ladder_input(request: SlidingWindowLadderRequest) -> GenerationInput[CardSubject]:
    title, contract = RUNGS[request.technique][request.rungIndex]
    return GenerationInput(
        subject=CardSubject(title=request.cardTitle, prompt=request.cardPrompt, target=request.cardTarget, algorithm="Sliding Window"),
        task={"technique": request.technique, "rungTitle": title, "contract": contract, "rep": request.rep},
        user=UserContext(recentAttempts=[
            LearnerAttempt(modality="ladder", **attempt.model_dump(exclude={"rungIndex"})) for attempt in request.recentAttempts
        ]),
    )
