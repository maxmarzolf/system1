"""Prompt text kept as data: named pieces with placeholders, assembled by key.

Each question generator (:mod:`recall`, :mod:`mcq`, :mod:`microdrill`, :mod:`ladder`) holds its
prompt text in a ``PIECES`` mapping and builds its system prompt with :func:`render`. Its
``system_prompt`` function only chooses keys and supplies values; it writes no prose. Keeping the
text apart from that logic is what lets the pieces move into the database later: a store only has
to return a :data:`Pieces` mapping.

Placeholders are ``{name}`` with a lowercase name. Any other brace is literal text, so JSON shapes
(``{"drill": {...}}``) and ``{{missing}}`` are written as the model should see them, with no
escaping.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

Pieces = Mapping[str, str]

# ``{name}`` not inside a doubled brace: ``{{missing}}`` stays literal.
PLACEHOLDER = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")


def placeholders(text: str) -> set[str]:
    """The placeholder names a piece uses."""
    return set(PLACEHOLDER.findall(text))


def fill(text: str, values: Mapping[str, object]) -> str:
    """``text`` with its placeholders replaced. A placeholder without a value is an error."""

    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise KeyError(f"No value for prompt placeholder {{{name}}}.")
        return str(values[name])

    return PLACEHOLDER.sub(value, text)


def render(pieces: Pieces, keys: Iterable[str], values: Mapping[str, object] | None = None, *, sep: str = " ") -> str:
    """The pieces at ``keys``, in order, filled and joined with ``sep``. Empty pieces are skipped."""
    filled = (fill(pieces[key], values or {}) for key in keys)
    return sep.join(text for text in filled if text)
