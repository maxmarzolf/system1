"""What the app measures while a learner answers, for signals Jev can't read from the answer.

A code-computed signal that needs one of these declares it (``DeterministicSignal.requires``).
When the app didn't send it (an older client, or a feature not built yet), the signal is
recorded as unavailable instead of being scored from a made-up value. To add a signal that needs
a new measurement, register the measurement here first, then build the implementation that
reads it, then have the practice screen send it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ELAPSED_MS = "elapsedMs"

MEASUREMENTS: dict[str, str] = {
    ELAPSED_MS: "Time from showing the question to submitting the answer, in ms, measured by the practice screen.",
}


def measured(*, elapsed_ms: int | None) -> dict[str, float]:
    """The measurements an answer arrived with. A value of 0 or less was never measured."""
    return {ELAPSED_MS: float(elapsed_ms)} if elapsed_ms and elapsed_ms > 0 else {}


def missing(requires: tuple[str, ...], measurements: Mapping[str, Any]) -> list[str]:
    """The required measurements absent from ``measurements``, in declared order."""
    return [key for key in requires if measurements.get(key) is None]
