"""Generate learner-facing question text for a card and modality.

This produces wording only. The MCQ and Microdrill generators still produce their answer
choices and blank templates, using the selected wording as a fixed task.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.llm import call_llm_json, capture_llm_exchanges, llm_provider_available, resolve_available_llm_provider

MODALITY_GUIDANCE = {
    "total-recall": "Ask the learner to reconstruct the full target algorithm from memory. State the task without revealing code.",
    "ghost-rep": "Ask the learner to fill the highlighted missing code lines from memory. Keep the wording valid even when the highlighted lines change.",
    "mcq": "Write a self-contained, precise reasoning question about the target algorithm. Do not write answer choices or imply a particular choice order.",
    "microdrill": "Write a short, self-contained coding task suitable for a fill-in-the-blank code template. Do not provide the answer or the template.",
}


class PromptGenerationError(RuntimeError):
    pass


async def generate_question(
    *, card_id: str, card_title: str, modality: str, anchor_question: str,
    target: str, focus: str = "", llm_provider: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """Return generated wording and its LLM trace; persistence is the caller's decision."""
    if modality not in MODALITY_GUIDANCE:
        raise ValueError(f"Unsupported prompt modality {modality!r}.")
    provider = resolve_available_llm_provider(llm_provider)
    if not llm_provider_available(provider):
        raise PromptGenerationError("Configure a model provider to generate practice questions.")
    instructions = (
        "Write one learner-facing practice question. Return strict JSON with only a nonempty 'question' string. "
        "Preserve the supplied card's algorithm, target behavior, and stated constraints. "
        "Use direct language and avoid giving away the answer. "
        f"{MODALITY_GUIDANCE[modality]}"
    )
    payload = {
        "cardId": card_id,
        "cardTitle": card_title,
        "modality": modality,
        "anchorQuestion": anchor_question[:3000],
        "target": target[:12000],
        "focus": focus[:1500],
    }
    try:
        with capture_llm_exchanges() as exchanges:
            result = await asyncio.to_thread(call_llm_json, instructions, payload, provider, 900, 45, 0.5)
    except Exception as error:
        raise PromptGenerationError("Question generation failed. Try again.") from error
    question = str(result.get("question") or "").strip() if isinstance(result, dict) else ""
    if not question or len(question) > 3000:
        raise PromptGenerationError("Question generation returned no usable question. Try again.")
    return question, list(exchanges)
