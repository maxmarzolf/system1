"""What every question-generating service does around a generator: choose the providers to try.

The generators (:mod:`app.core.generator`) ask the model; the services check availability, store
the question and build the response.
"""

from __future__ import annotations

from app.contracts.errors import GenerationError
from app.core.llm import llm_provider_available, preferred_provider_chain


def available_providers(requested: str) -> list[str]:
    """Providers with a key, in the order to try them: the requested one, the configured one, then the rest."""
    providers = [provider for provider in preferred_provider_chain(requested) if llm_provider_available(provider)]
    if not providers:
        raise GenerationError("Configure a model provider to generate questions.")
    return providers
