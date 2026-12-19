"""Small text helpers: prompt trimming, labels and word limits."""

from __future__ import annotations

import re

from app.core.taxonomy import slugify


def question_slug(title: str) -> str:
    return slugify(title)[:72] or "question"


def clean_concise_prompt(value: str, max_chars: int = 80) -> str:
    prompt = re.sub(r"\s+", " ", str(value or "").strip())
    if len(prompt) <= max_chars:
        return prompt
    shortened = prompt[:max_chars].rsplit(" ", 1)[0].strip()
    return f"{shortened}..."


def display_label(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(value or "").replace("-", " ").replace("_", " ")).strip()
    return cleaned[:1].upper() + cleaned[1:] if cleaned else ""


def limit_words(value: str, max_words: int) -> str:
    words = re.findall(r"[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)?", str(value or ""))
    if len(words) <= max_words:
        return re.sub(r"\s+", " ", str(value or "").strip())
    return " ".join(words[:max_words])
