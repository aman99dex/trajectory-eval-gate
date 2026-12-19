# ADR 0007: A composite GitHub Action that puts the source on PYTHONPATH

**Status:** accepted

## Context
The gate ships as `uses: aman99dex/trajectory-eval-gate@v1`. The agent under test lives in the
consumer's repository and environment, and the adapter must import it.

## Decision
A composite action (`action.yml` at the repo root):
1. `actions/setup-python` with the requested version.
2. Runs the consumer's optional `install` command (`pip install -e .`, `uv sync --frozen`, ...).
3. Puts `$GITHUB_ACTION_PATH/src` (the action's own checkout) on `PYTHONPATH` and runs
   `<python> -m trajeval replay ...`, where `<python>` defaults to `python` and can be
   `uv run python` or `poetry run python`.

Inputs are passed to the script as environment variables, never interpolated into it, so an
input value cannot inject shell code.

## Alternatives rejected
- **Docker action.** Runs in its own container, which cannot see the consumer's installed
  project, so the adapter could not import the agent. It also pulls or builds an image on every
  run and only works on Linux runners.
- **JavaScript action.** Would need a Node wrapper around a Python tool.
- **`pip install $GITHUB_ACTION_PATH` into the setup-python interpreter.** Works for projects
  installed with pip into that same interpreter, but not for `uv sync` or Poetry, which create
  their own virtualenv: the adapter's dependencies and trajeval would be in different
  environments. With zero dependencies (ADR 0001), `PYTHONPATH` is a complete install that
  works inside any environment.

## Consequences
- Works with pip, uv and Poetry projects by changing one input (`python`).
- The dogfood job runs on `ubuntu-latest`. Other runner operating systems are untested.
- The repository's own CI dogfoods the action with `uses: ./`, so a broken `action.yml` fails
  this repo's CI before it reaches anyone else.
- Pinning `@v1` follows the usual major-version tag convention: move the `v1` tag on
  compatible releases.
