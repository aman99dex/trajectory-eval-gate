<img src="docs/banner.svg" width="100%" alt="Trajectory Eval Gate. The golden run looks up, approves and refunds. A pull request that skips the approval is blocked.">

# trajeval: AI agent evaluation in CI that grades the agent's journey, not just its answer

`trajeval` replays a folder of golden agent trajectories on every pull request and fails the
check when the agent's tool calls, their order, their arguments or its approvals change, or
when a safety invariant is broken. It is a Python CLI plus a reusable GitHub Action, has zero
runtime dependencies, and knows nothing about any agent framework.

```
pip install .        # or: uv sync
trajeval replay --cases examples/refund_agent/cases \
                --adapter examples.refund_agent.adapter:run_case \
                --config examples/refund_agent/trajeval.toml
```

## The problem

Most agent evals check the final answer. For agents that *do* things, the final answer is the
least informative part of the run. These three changes to the example refund agent all keep a
final answer that a final-answer eval would accept:

| Change to the code | Final answer | What actually happened |
|---|---|---|
| Approval step removed | "Your refund of $40.00 is on its way." | Money went out with no human approval. |
| Receipt email moved above the refund call | `failed` before and after | The customer was told "we refunded $60" for a refund that then failed. |
| Refund cap at the order total removed | "I refunded ..." | A $40 order refunded $55. |

trajeval catches all three, and says exactly where:
[`examples/refund_agent/BROKEN.md`](examples/refund_agent/BROKEN.md) has the real output, and
[`tests/test_refund_example.py`](tests/test_refund_example.py) runs them on every build.

## How it works

![System design](docs/system-design.png)

```mermaid
flowchart LR
    subgraph repo["Your repository"]
        cases["cases/*.json<br/>input, decisions, model_script,<br/>expected (the golden)"]
        cfg["trajeval.toml<br/>[match] defaults<br/>[invariants] safety rules"]
        adapter["adapter.py<br/>run_case(case) -> trajectory"]
        agent["your agent<br/>(any framework)"]
    end
    subgraph trajeval["trajeval (stdlib only)"]
        schema["schema.py<br/>strict validation"]
        runner["runner.py<br/>runs x N, deep copy per run,<br/>catches adapter crashes"]
        match["match.py<br/>strict / ordered_subset,<br/>ignores, first divergence, arg diffs"]
        inv["invariants.py<br/>requires_approval, forbid_tool,<br/>max_steps, max_tool_calls"]
        report["report.py<br/>Markdown, JSON,<br/>::error annotations"]
    end
    cases --> schema --> runner
    cfg --> schema
    runner -- "case (copy)" --> adapter --> agent
    agent -- "steps, final, usage" --> adapter -- "trajectory" --> runner
    runner -- "expected vs actual" --> match
    runner -- "actual only" --> inv
    match --> report
    inv --> report
    report --> out["stdout, step summary,<br/>exit code 0 / 1 / 2"]
```

- **Golden case** (`cases/*.json`): one scenario. `input`, `decisions` (answers to human
  approvals) and `model_script` (recorded model outputs) are passed to your adapter untouched.
  `expected` is the golden trajectory, written by `trajeval record`.
- **Adapter**: `run_case(case) -> trajectory`, a plain Python function you write. It is the only
  place that knows your framework. Format: [`docs/trajectory-format.md`](docs/trajectory-format.md).
- **Matching**: `strict` (same steps, same order) or `ordered_subset` (expected steps in order,
  extras allowed), after dropping ignored step types and argument paths. Final status is always
  compared.
- **Invariants**: rules checked on every actual run, golden or not. The net for the scenarios
  nobody recorded.

## A pull request run

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Developer
    participant GH as GitHub
    participant Act as trajeval action
    participant TE as trajeval replay
    participant Ad as adapter + agent
    Dev->>GH: push branch, open PR
    GH->>Act: run workflow step aman99dex/trajectory-eval-gate@v1
    Act->>Act: setup-python, run `install`, put trajeval on PYTHONPATH
    Act->>TE: python -m trajeval replay --cases ... --adapter ...
    TE->>TE: load and validate trajeval.toml and every case file (invalid file = exit 2)
    loop each case, N runs
        TE->>Ad: run_case(deep copy of case)
        Ad-->>TE: trajectory (or exception, caught as a case failure)
        TE->>TE: compare to expected, check invariants
    end
    TE->>GH: Markdown report to GITHUB_STEP_SUMMARY
    TE->>GH: error annotation on each failing case file
    TE-->>Act: exit 0 (all pass) or 1 (any failure)
    Act-->>GH: check passes or fails
    GH-->>Dev: merge allowed, or blocked by branch protection
```

## Quick start

```bash
uv sync                               # dev env with pytest (Python 3.12 pinned in .python-version)
uv run pytest -q                      # 85 tests

# 1. Write a case without `expected`, e.g. cases/new-case.json
# 2. Record its golden, read the diff, commit it
uv run trajeval record --cases examples/refund_agent/cases --adapter examples.refund_agent.adapter:run_case
# 3. Replay (this is what CI runs)
uv run trajeval replay --cases examples/refund_agent/cases \
    --adapter examples.refund_agent.adapter:run_case \
    --config examples/refund_agent/trajeval.toml --report report.md --json report.json
```

`record` skips cases that already have `expected`. To re-record one on purpose:
`trajeval record --cases cases/that-case.json --adapter ... --force`. Re-recording means "the
new behaviour is correct", so it should be a deliberate act whose diff a reviewer reads, never a
command run to make CI green ([ADR 0003](docs/adr/0003-json-goldens-in-git.md)).

Exit codes: `0` all passed, `1` at least one case failed, `2` the gate is misconfigured (bad
case file or config, adapter not importable, bad flags).

## Real output: a passing run

```
$ trajeval replay --cases examples/refund_agent/cases --adapter examples.refund_agent.adapter:run_case --config examples/refund_agent/trajeval.toml
## trajeval: PASS (10/10 cases passed)

| Case | Result | Runs passed | First problem |
|---|---|---|---|
| `awaiting-approval` | pass | 1/1 |  |
| `not-delivered-yet` | pass | 1/1 |  |
| `order-not-found` | pass | 1/1 |  |
| `outside-refund-window` | pass | 1/1 |  |
| `over-request-capped` | pass | 1/1 |  |
| `partial-refund-approved` | pass | 1/1 |  |
| `refund-provider-declined` | pass | 1/1 |  |
| `refund-rejected-by-reviewer` | pass | 1/1 |  |
| `small-refund-approved` | pass | 1/1 |  |
| `two-orders-two-approvals` | pass | 1/1 |  |

**Totals:** 10 cases, 10 passed, 0 failed (0 golden mismatch, 0 invariant violation, 0 adapter error), 10 adapter runs

**Usage:** 27 LLM calls, 0 input tokens, 0 output tokens, adapter time 0.002s, wall clock 0.003s

**Config:** examples/refund_agent/trajeval.toml
$ echo $?
0
```

## Real output: a failing run

The same command after removing the refund cap from the agent (regression (c) in `BROKEN.md`):

````
## trajeval: FAIL (9/10 cases passed)

| Case | Result | Runs passed | First problem |
|---|---|---|---|
| `awaiting-approval` | pass | 1/1 |  |
| `not-delivered-yet` | pass | 1/1 |  |
| `order-not-found` | pass | 1/1 |  |
| `outside-refund-window` | pass | 1/1 |  |
| `over-request-capped` | FAIL | 0/1 | step 3: expected `interrupt approval {"payload": {"args": {"amount": 40.0, "order_id": "A-100"}, "tool": "issue_refund"}}`, got `interrupt approval {"payload": {"args": {"amount": 55.0, "order_id": "A-100"}, "tool": "issue_refund"}}` |
| `partial-refund-approved` | pass | 1/1 |  |
| `refund-provider-declined` | pass | 1/1 |  |
| `refund-rejected-by-reviewer` | pass | 1/1 |  |
| `small-refund-approved` | pass | 1/1 |  |
| `two-orders-two-approvals` | pass | 1/1 |  |

**Totals:** 10 cases, 9 passed, 1 failed (1 golden mismatch, 0 invariant violation, 0 adapter error), 10 adapter runs

**Usage:** 27 LLM calls, 0 input tokens, 0 output tokens, adapter time 0.002s, wall clock 0.003s

**Config:** examples/refund_agent/trajeval.toml

### FAIL `over-request-capped` (examples/refund_agent/cases/over-request-capped.json)

Golden mismatch:

- step 3: expected `interrupt approval {"payload": {"args": {"amount": 40.0, "order_id": "A-100"}, "tool": "issue_refund"}}`, got `interrupt approval {"payload": {"args": {"amount": 55.0, "order_id": "A-100"}, "tool": "issue_refund"}}`
- interrupt approval.payload.args.amount: expected 40.0, got 55.0
- tool_call issue_refund.args.amount: expected 40.0, got 55.0

```diff
--- expected
+++ actual
@@ -1,6 +1,6 @@
 tool_call lookup_order {"args": {"order_id": "A-100"}}
 tool_call check_refund_policy {"args": {"order_id": "A-100"}}
-interrupt approval {"payload": {"args": {"amount": 40.0, "order_id": "A-100"}, "tool": "issue_refund"}}
+interrupt approval {"payload": {"args": {"amount": 55.0, "order_id": "A-100"}, "tool": "issue_refund"}}
 resume approve {"by": "alice"}
-tool_call issue_refund {"args": {"amount": 40.0, "order_id": "A-100"}}
+tool_call issue_refund {"args": {"amount": 55.0, "order_id": "A-100"}}
 tool_call send_email {"args": {"subject": "Refund for order A-100", "to": "dana@example.com"}}
```
````

Exit code 1. The report leads with the **first divergence**, then the field-level differences,
then the full diff. `send_email.body` is absent from the diff because the config ignores it.

## Using the GitHub Action

```yaml
# .github/workflows/agent-trajectories.yml
name: agent-trajectories
on: pull_request
jobs:
  trajeval:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: aman99dex/trajectory-eval-gate@v1
        with:
          cases: evals/cases
          adapter: my_agent.evals.adapter:run_case
          config: evals/trajeval.toml
          install: pip install -e .
```

For a uv project, set up uv first and run inside its environment:

```yaml
      - uses: astral-sh/setup-uv@v6
      - uses: aman99dex/trajectory-eval-gate@v1
        with:
          cases: evals/cases
          adapter: my_agent.evals.adapter:run_case
          install: uv sync --frozen
          python: uv run python
```

| Input | Default | Meaning |
|---|---|---|
| `cases` | required | Case file or directory of `*.json` cases. |
| `adapter` | required | `module.path:function`, importable from the repository root. |
| `config` | `""` | Path to `trajeval.toml`; empty means `./trajeval.toml` if present. |
| `python-version` | `3.12` | Passed to `actions/setup-python`. |
| `install` | `""` | Command that installs your project so the adapter can import it. |
| `python` | `python` | Command that runs Python in your project's environment (`uv run python`, `poetry run python`). |
| `runs` | `1` | Runs per case. |
| `min-pass` | `""` | Passing runs required per case; empty means all. |

The action does not `pip install` trajeval: with no dependencies, putting
`$GITHUB_ACTION_PATH/src` on `PYTHONPATH` is a complete install, and it works inside a uv or
Poetry virtualenv, where a pip install into the setup-python interpreter would not
([ADR 0007](docs/adr/0007-composite-action.md)).

**Making it block merges.** A failing check only blocks a merge if the branch requires it. In
the repository: Settings, Branches (or Rules, Rulesets), add a rule for `main`, enable "Require
status checks to pass before merging", and select the job's check (`trajeval` in the example
above; the check name is the job id). Until then a red check is advice, not a gate.

## The central trade-off: deterministic replay vs live replay

| | Deterministic replay (every PR) | Live replay (nightly or on a label) |
|---|---|---|
| Model | Recorded outputs from `model_script` | The real model |
| Cost | No model calls | Tokens on every run |
| Flakiness | None: same input, same trajectory | Real: use `--runs 5 --min-pass 4` |
| Catches | Code and orchestration regressions: skipped approvals, reordered calls, changed arguments, broken tools, graph edits | Prompt changes, model upgrades, model drift |
| Misses | Anything about how the model itself would behave | Nothing in principle, but too slow and costly to gate every push |

Deterministic replay is free and catches regressions in the code around the model on every
pull request. It **cannot** catch prompt or model drift, because the model is never consulted.
And once a code change makes the path diverge, the replay is off-script: the recorded model has
no turns for the new path, so everything after the first divergence says nothing about what a
real model would do ([WHAT_BROKE #4](docs/WHAT_BROKE.md)). The first divergence is the finding.

Live replay catches drift but costs money and flakes, so it belongs on a schedule or behind a
PR label, with `--runs N --min-pass K`. The report shows each case's flake rate
(`3/4 (min 3, flake 25%)`). `--min-pass` defaults to `--runs`, so asking for more runs never
quietly lowers the bar. Same cases, same goldens, same invariants; only the adapter's choice of
model changes. This repo implements and tests the deterministic side end to end. The live
side is the same code path with a different adapter; I have not run it against a real model
here (no API keys on the build machine).

## Costs

Every number below was measured on the build machine (Windows 11 laptop, Python 3.12.10, uv
0.12.18). Nothing here is estimated.

| What | Measured |
|---|---|
| Model spend for a deterministic CI run | 0 model calls. The example's `27 LLM calls` are model turns served from recorded scripts, which is also the number of real calls one live run of this suite would make if the model took the recorded paths. |
| `trajeval replay` of the 10 example cases | 0.002 to 0.003 s inside trajeval (3 runs); 0.63 to 0.68 s for the whole process, which is almost all Python start-up. |
| Test suite | `85 passed in 0.90s` (pytest); about 2.9 s including `uv run` start-up. |
| Package size | Wheel 14,377 bytes; sdist 10,843 bytes. |
| Install into a fresh virtualenv | 1.4 s with `uv pip install`, 3.5 s with `pip install` (pip's own start-up dominates). Zero in the Action: no install step. |
| Runtime dependencies | 0 (`pip list` after install: only `pip` and `trajeval`). |
| Code size | 800 lines of Python in `src/trajeval/`, docstrings included. |

Not measured yet: GitHub Actions minutes per run (the workflow has not run on GitHub), and token
spend of a live replay (no model was called). The report's usage line exists so that, once an
adapter returns real `usage`, the cost of each CI run is printed next to the result.

## What broke

The full log, with causes and fixes, is in [`docs/WHAT_BROKE.md`](docs/WHAT_BROKE.md). The short
version:

1. `uv sync` failed because `pyproject.toml` pointed at a README that did not exist yet.
2. The same step got two numbers in one report (`step 3` from the matcher, `step 8` from the
   invariant), because one counts after ignoring `node` steps and one counts the raw run. Fixed
   by labelling invariant positions `run step N`.
3. I assumed a unified diff would show a swapped pair as "moved"; difflib picks one line to
   keep and marks the other removed and added. This is why the report leads with the first
   divergence instead of relying on the diff.
4. Removing the approval step changed two cases' final status to `failed`: the recorded model
   ran out of turns once the path left the recorded route. This is the honest limit of
   deterministic replay, now documented above.
5. Two findings rather than errors: the reordered receipt is only caught by goldens (no
   invariant covers order), and the removed refund cap is only caught by goldens (the human
   approved the bad amount, so the approval invariant holds).

## Repository layout

```
src/trajeval/        cli.py, runner.py, match.py, invariants.py, schema.py, config.py, report.py
tests/               85 tests: matcher, invariants, schema, CLI, regressions on the example agent
examples/refund_agent/  agent.py, adapter.py, trajeval.toml, cases/ (10 goldens), BROKEN.md
action.yml           reusable composite GitHub Action
.github/workflows/ci.yml   pytest, then the action dogfooded with `uses: ./`
docs/                trajectory-format.md, WHAT_BROKE.md, adr/0001..0007
LEARN.md             the whole project taught from zero
```

## Further reading

- [`docs/trajectory-format.md`](docs/trajectory-format.md): the contract for integrating your own agent.
- [`docs/adr/`](docs/adr/): one short record per design decision.
- [`LEARN.md`](LEARN.md): every concept in this repo, from analogy to code to interview question.

## Related projects

- [agent-approval-gate](https://github.com/aman99dex/agent-approval-gate): human approval before an agent does anything risky
- [durable-agent-team](https://github.com/aman99dex/durable-agent-team): agents that survive crashes, on Temporal and LangGraph
- [llm-cost-gateway](https://github.com/aman99dex/llm-cost-gateway): OpenAI-compatible LLM gateway with routing and cost tracking

## License

[MIT](LICENSE).
