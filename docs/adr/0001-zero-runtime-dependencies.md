# ADR 0001: Zero runtime dependencies

**Status:** accepted

## Context
trajeval runs on every pull request, inside someone else's CI, next to someone else's
dependency tree. A gate that fails because of its own install (a yanked transitive package, a
version conflict with the project under test, a slow resolver) blocks merges for reasons that
have nothing to do with the agent.

## Decision
Standard library only at runtime: `json`, `tomllib` (3.11+), `argparse`, `importlib`,
`difflib`, `dataclasses`, `traceback`. pytest is a dev dependency.

## Alternatives rejected
- **Pydantic for schemas.** Nicer errors for less code, but it is a compiled dependency that
  the project under test may pin to a different major version. The hand-written validator is
  about 140 lines and produces exactly the messages we want (`file: expected.steps[3].args`).
- **DeepDiff for argument diffs.** A short recursive function (`_value_diffs` in `match.py`) covers JSON values.
- **Rich for terminal output.** The report is Markdown, which GitHub renders in the step summary.

## Consequences
- The built wheel is 14 KB. In the GitHub Action it is not installed at all: the source
  directory goes on `PYTHONPATH` (ADR 0007), which only works because nothing needs resolving.
- Nothing can break trajeval from below, and it cannot conflict with the project under test.
- We own the validation code and its tests.
- Requires Python 3.11+ for `tomllib`.
