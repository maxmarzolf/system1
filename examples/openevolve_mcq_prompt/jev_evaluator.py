"""TypeSafe Jev judge for the soundness and purpose of generated MCQs."""

from __future__ import annotations

import json
import os
import re
from urllib.request import Request, urlopen


JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_MODEL = "jev-latest"
SCORE_WEIGHTS = {"distractors": 2, "state_consistency": 3, "probe_alignment": 2, "novelty": 4}


def proposed_probe(prompt: str) -> str:
    """Read a probe from a historical, fixed-probe prompt."""
    match = re.search(r"^NEXT_PROBE:\s*(.+?)\s*$", prompt, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def response_probe(raw: str) -> str:
    """Read the probe chosen by a reusable prompt for this answer history."""
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return ""
    value = payload.get("nextProbe") if isinstance(payload, dict) else None
    return value.strip() if isinstance(value, str) else ""


def judge_mcq(prompt: str, case: dict, raw: str, reviews: list[dict] | None = None,
              api_key: str | None = None, prior_questions: list[dict] | None = None) -> dict:
    key = api_key or os.getenv("TYPESAFE_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Set TYPESAFE_API_KEY before using Jev")

    related = [review for review in reviews or [] if review.get("pattern") == case["pattern"]]
    from evaluator import answer_history
    history = prior_questions if prior_questions is not None else answer_history(related)
    questions = {
        "grounded": {"type": "noul", "instructions":
            "Does the MCQ test a specific, useful Sliding Window reasoning decision under clearly stated assumptions?"},
        "one_correct": {"type": "noul", "instructions":
            "Does the MCQ have exactly one defensibly correct answer for the stated problem and assumptions?"},
        "distractors": {"type": "noul", "instructions":
            "Are all three incorrect choices plausible mistakes for this exact Sliding Window decision? "
            "Reset, restart, or switch-algorithm actions are filler unless genuinely plausible here. "
            "A choice that becomes correct under an unstated assumption is also weak."},
        "state_consistency": {"type": "noul", "instructions":
            "Are the stated example, window boundaries, updates, arithmetic, and validity checks "
            "internally consistent? Check any concrete numbers and trace against the stated assumptions."},
        "explanation": {"type": "noul", "instructions":
            "Does the explanation accurately justify the correct choice and teach the decision?"},
        "probe_choice": {"type": "noul", "instructions":
            "Does proposed_probe name a specific, useful Sliding Window decision for the next question? "
            "With history, judge whether it is a sensible next test given the actual prior questions. "
            "A correct or incorrect answer is only one observation. An informative revisit after a miss is allowed. "
            "If proposed_probe is empty, answer no."},
        "probe_alignment": {"type": "noul", "instructions":
            "Does solving the generated MCQ actually require the specific proposed_probe decision? "
            "Merely mentioning the probe does not count. If proposed_probe is empty, answer no."},
    }
    if history:
        questions["novelty"] = {"type": "noul", "instructions":
            "Compared with answer_history, is this MCQ more informative than a superficial repeat? "
            "A different reasoning decision qualifies. After a miss, a distinct diagnostic angle on the "
            "same concept can also qualify. Reasking the same decision with changed numbers, wording, "
            "or story does not qualify, even after an incorrect answer."}

    payload = {
        "model": JEV_MODEL,
        "state": {
            "generation_prompt": prompt,
            "proposed_probe": response_probe(raw),
            "requested_case": {"pattern": case["pattern"]},
            "generated_response": raw,
            "answer_history": history,
            "human_reviews": [item for item in related[-3:] if item.get("kind") != "answer"],
        },
        "questions": questions,
    }
    request = Request(
        JEV_URL, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)

    answers = result.get("answers") if isinstance(result, dict) else None
    if not isinstance(answers, dict):
        raise ValueError("Jev returned no answers")
    scores = {}
    for name in questions:
        answer = answers.get(name)
        probability = answer.get("noul") if isinstance(answer, dict) else None
        if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not 0 <= probability <= 1:
            raise ValueError(f"Jev returned an invalid answer for {name}")
        scores[name] = round(float(probability), 4)
    total_weight = sum(SCORE_WEIGHTS.get(name, 1) for name in scores)
    return {
        "model": result.get("model", JEV_MODEL),
        "score": round(sum(value * SCORE_WEIGHTS.get(name, 1) for name, value in scores.items())
                       / total_weight, 4),
        "scores": scores,
        "feedback": [],
    }
