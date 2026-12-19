# ADR 0006: Deterministic replay on every PR; live replay on a schedule, with --runs/--min-pass

**Status:** accepted

## Context
An agent's trajectory depends on two things: the code around the model (graph, tools, approval
gates, argument handling) and the model's outputs. They change at different rates and cost
different amounts to test.

## Decision
trajeval supports both and is honest about which one catches what.

- **Deterministic replay (default, every PR).** The case carries `model_script`, the model
  outputs recorded when the golden was made. The adapter feeds them back instead of calling a
  model. Same input, same trajectory, every time. Cost: no model calls. Catches: orchestration
  and code regressions (skipped approval, reordered calls, changed arguments, broken tools).
  Cannot catch: prompt changes or model drift, because the model is not consulted.
- **Live replay (nightly, or on a PR label).** The adapter ignores `model_script` and calls the
  real model. Catches prompt and model drift. Costs tokens and is non-deterministic, so it uses
  `--runs N --min-pass K` and the report shows the flake rate per case.

`--min-pass` defaults to `--runs`: asking for more runs never silently lowers the bar.

## Alternatives rejected
- **Live replay on every PR.** Costs money on every push and flakes; a flaky required check
  teaches a team to re-run until green, which destroys the gate.
- **Only deterministic replay.** Leaves prompt and model upgrades untested.
- **Stop early once K passes are reached.** Saves cost on live runs but makes the flake rate
  meaningless. Not done; noted in the code as the upgrade path if cost matters more.

## Consequences
- After the first divergence, a deterministic replay is off-script: the recorded model has no
  turns for the new path, so later steps (and sometimes the final status) say nothing about
  what a real model would do. The first divergence is the finding. See WHAT_BROKE #4.
- Usage (`input_tokens`, `output_tokens`, `llm_calls`) is summed across every run so the cost of
  a live CI run is visible in the report.
