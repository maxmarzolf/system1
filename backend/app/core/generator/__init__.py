"""Question generation: one :class:`~app.core.generator.base.QuestionGenerator` per question type.

``base`` runs a generator, ``prompt`` and ``inputs`` are what each is given, and ``recall``, ``mcq``,
``microdrill`` and ``ladder`` are the generators. See docs/backend-architecture.md, "Generating questions".
"""
