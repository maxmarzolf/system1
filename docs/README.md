# Docs

Start with the [project README](../README.md) for setup, configuration, the API list and test commands. Then:

| Doc | Read it to |
|---|---|
| [grading.md](grading.md) | Understand how every answer is graded: the pipeline, who decides correctness, overrides, verdicts, signals, feedback, Admin settings and calibration |
| [data-flow.md](data-flow.md) | See how data moves: practice, grading with Jev, Journey, `/admin`. Mostly diagrams |
| [backend-architecture.md](backend-architecture.md) | Learn the layers and their enforced rules, where new code goes, the module map, and each request path |
| [frontend.md](frontend.md) | Learn the pages, URL parameters, source layout, stored settings, the practice flow engine, shortcuts and test helpers |
| [database-schema.md](database-schema.md) | See every table in an ER diagram, the content rules, and what a stored evaluation holds |
| [decisions/](decisions/README.md) | Understand why a design was chosen: one record per decision, with the alternatives and the costs |
| [history.md](history.md) | See the major changes before the decision records began, and what they replaced |

The diagrams are Mermaid and render on GitHub and in most Markdown viewers.

Keep these docs current: a change that moves a module, adds a table or changes a request path updates the matching doc in the same commit, and a design decision adds a [decision record](decisions/README.md).
