# ADR 0003: Golden trajectories are JSON files checked into git

**Status:** accepted

## Context
Goldens define correct behaviour. Changing one changes what the gate accepts, so it must be as
visible and reviewable as a code change.

## Decision
One JSON file per case, in the repository, next to the code it tests. `trajeval record` writes
the golden into the file (`expected`), with `indent=2`, UTF-8 and `\n` line endings so a
re-record on Windows and on Linux produces the same bytes.

`record` refuses to overwrite an existing `expected` unless `--force` is passed. Re-recording
turns "the agent now behaves differently" into "the new behaviour is correct". That must be a
deliberate act whose diff a reviewer reads in the pull request, never a side effect of running
a command to make CI green.

## Alternatives rejected
- **A database or eval platform.** Goldens would change outside code review, could drift from
  the commit they describe, and CI would need credentials and network.
- **One big file of all cases.** Every change conflicts with every other; annotations cannot
  point at the failing case.
- **YAML.** Nicer to hand-edit, but needs a dependency (ADR 0001) and has surprising typing.

## Consequences
- A behaviour change shows up as a reviewable diff of steps in the pull request.
- `git blame` on a golden says who accepted which behaviour and when.
- Large suites mean many files; that is fine for git and keeps conflicts local.
- `--cases` also accepts a single file, so one case can be re-recorded with `--force` without
  touching the others.
