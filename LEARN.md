# LEARN: trajeval from zero

This file teaches the whole project to someone who has never built an eval or a CI check. Each
section is one concept and climbs the same ladder:

1. **Analogy**: an everyday picture.
2. **Plain words**: what it is, no jargon.
3. **In this repo**: a concrete example you can open.
4. **Deeper**: the technical detail.
5. **Code**: the real code, with the file path, and what the important lines do.
6. **Why this way**: what else was possible and why it lost.
7. **Interview**: a question you are likely to get, and a good answer.

Read the code in this order, it is about 800 lines in total:
`schema.py` (what valid data looks like) -> `match.py` (golden comparison) ->
`invariants.py` (safety rules) -> `runner.py` (calling the adapter) -> `report.py` -> `cli.py`.
Then the example agent in `examples/refund_agent/`.

---

## 1. What a trajectory is

**Analogy.** A flight recorder. After a flight you do not only ask "did the plane land?"; you
can read every control input, in order, with its values.

**Plain words.** A trajectory is the ordered list of everything an agent did during one run:
which parts of its program ran, which tools it called with which arguments, where it stopped to
ask a human, what the human said, and how the run ended.

**In this repo.** The refund agent handling "my lamp arrived broken":

```
node load_order
tool_call lookup_order        {"order_id": "A-100"}
node agent
node tools
tool_call check_refund_policy {"order_id": "A-100"}
node agent
interrupt approval            {"tool": "issue_refund", "args": {"order_id": "A-100", "amount": 40.0}}
resume approve                by alice
node tools
tool_call issue_refund        {"order_id": "A-100", "amount": 40.0}
tool_call send_email          {"to": "dana@example.com", "subject": "Refund for order A-100", ...}
node agent
final: completed, "Your refund of $40.00 is on its way."
```

**Deeper.** trajeval uses exactly four step types, which is the smallest set that describes a
tool-using agent with human approvals:

| type | means | fields |
|---|---|---|
| `node` | a part of the agent's program ran (a graph node, a phase) | `name` |
| `tool_call` | a tool was called | `name`, `args` |
| `interrupt` | the run paused for a human | `name`, `payload` |
| `resume` | the human answered | `decision`, optional `by` |

Plus `final` (`status` is `completed`, `rejected`, `failed` or `paused`; optional `output`) and
optional `usage` (tokens and model calls). Any framework can be mapped onto this: a LangGraph
node becomes `node`, a tool message becomes `tool_call`, a graph interrupt becomes `interrupt`,
a resume command becomes `resume`.

**Code.** `examples/refund_agent/agent.py` builds the list as it runs:

```python
class Run:
    def __init__(self, decisions):
        self.steps = []
        self.decisions = list(decisions)

    def call(self, name, args):
        self.steps.append({"type": "tool_call", "name": name, "args": args})
        return TOOLS[name](**args)
```

- `self.steps.append(...)` happens *before* the tool runs, so a tool that raises still leaves its
  call in the trajectory. A failed call is still something the agent did.
- `args` is recorded after the agent's own code has touched it (for example the refund cap), so
  the trajectory shows what was really sent, not what the model asked for.

**Why this way.** Four generic step types instead of framework events keep trajeval
framework-free. Free-form logs would be impossible to compare reliably.

**Interview.** *"Why not just log the agent's messages and compare those?"* Messages mix what
the model said with what the system did. The trajectory records actions: tools, arguments,
approvals and outcome. Those are what cause side effects in the world, so those are what a gate
must protect. The model's wording is usually allowed to vary.

---

## 2. Why final-answer evals are not enough

**Analogy.** Grading a maths exam only on the final number. A student who copied the answer, or
made two mistakes that cancelled out, gets full marks.

**Plain words.** Checking only the agent's final reply misses everything it did on the way. For
an agent that moves money or sends email, the way *is* the risk.

**In this repo.** `examples/refund_agent/BROKEN.md` shows three code changes that a final-answer
eval passes:

- approval removed: the reply still says "Your refund of $40.00 is on its way", but no human
  approved it;
- receipt email moved above the refund call: in `refund-provider-declined` the final status is
  `failed` before and after the change, but now the customer was told "we refunded $60" first;
- refund cap removed: a $40 order is refunded $55.

**Deeper.** Final-answer evals measure *outcome quality*. Trajectory evals measure *process
correctness*: the right tools, in the right order, with the right arguments, through the right
approvals. You want both; they answer different questions. trajeval does compare the final
`status` always, and the final `output` only if you opt in (`compare_final_output`), because
the text is the part a model is allowed to phrase differently.

**Code.** `tests/test_refund_example.py` turns each of the three changes into a test:

```python
def test_skipping_the_approval_step_is_caught(monkeypatch, capsys):
    monkeypatch.setattr(agent, "RISKY_TOOLS", set())
    assert main(ARGS) == 1
```

- `monkeypatch.setattr` swaps a module attribute for the duration of one test, which simulates
  a code change without editing files.
- `main(ARGS) == 1` asserts the gate's exit code, which is the thing CI uses to block a merge.

**Why this way.** Real regressions as automated tests prove the gate works, and keep proving it
on every build. A demo screenshot proves it once.

**Interview.** *"Your agent's answers score 95% on your eval set. Is it safe to ship?"* Not on
that evidence alone. A final-answer score cannot see a skipped approval or a wrong tool order.
I would also replay recorded trajectories against goldens and check invariants such as "every
refund has its own approval", because those failures have the highest cost and leave the
final answer looking fine.

---

## 3. Golden files

**Analogy.** The answer key a teacher writes once and then uses to mark every exam, kept in a
folder anyone can read, with changes signed and dated.

**Plain words.** A golden file is one test scenario plus the trajectory we agreed is correct for
it. trajeval reruns the scenario and compares.

**In this repo.** `examples/refund_agent/cases/over-request-capped.json`, field by field (the
real file, shortened only where marked):

```json
{
  "schema_version": 1,
```
The format version. If the format ever changes, old files fail loudly instead of being misread.

```json
  "case_id": "over-request-capped",
  "description": "Customer asks for more than the order total; code caps the refund at the total.",
```
A unique name shown in reports, and a sentence for humans.

```json
  "input": { "order_id": "A-100", "message": "Refund me $55, the lamp was useless." },
```
What the agent receives. trajeval never reads inside it; it passes it to the adapter.

```json
  "decisions": [ { "decision": "approve", "by": "alice" } ],
```
Answers to the human-approval pauses, in order. In a test nobody clicks a button, so the
answers are part of the scenario.

```json
  "model_script": [
    { "tool": "check_refund_policy", "args": { "order_id": "A-100" } },
    { "tool": "issue_refund", "args": { "order_id": "A-100", "amount": 55 } },
    { "final": "I refunded the full order total of $40.00." }
  ],
```
What the model said at each turn, recorded once. Replaying these instead of calling a model
makes the run deterministic and free (section 8). Note the model asked for **55**.

```json
  "expected": {
    "steps": [
      { "type": "node", "name": "load_order" },
      { "type": "tool_call", "name": "lookup_order", "args": { "order_id": "A-100" } },
      ...
      { "type": "interrupt", "name": "approval",
        "payload": { "tool": "issue_refund", "args": { "order_id": "A-100", "amount": 40.0 } } },
      { "type": "resume", "decision": "approve", "by": "alice" },
      { "type": "node", "name": "tools" },
      { "type": "tool_call", "name": "issue_refund", "args": { "order_id": "A-100", "amount": 40.0 } },
      { "type": "tool_call", "name": "send_email", "args": { "to": "dana@example.com", ... } },
      { "type": "node", "name": "agent" }
    ],
    "final": { "status": "completed", "output": "I refunded the full order total of $40.00." }
  }
}
```
The golden, written by `trajeval record`. The agent's code capped 55 to **40.0**, and the golden
pins that: if anyone removes the cap, this file fails the build.

**Deeper.** Two commands manage goldens:

- `trajeval record` runs each case and writes the trajectory into `expected`. It **refuses to
  overwrite** an existing `expected` unless you pass `--force`. Re-recording means "the new
  behaviour is correct". That must be a deliberate act whose diff a reviewer reads in the pull
  request, not a command you run to make CI green.
- `trajeval replay` runs each case and compares to `expected`. This is what CI runs.

Goldens are written with `indent=2`, UTF-8 and `\n` line endings, so recording on Windows and
on Linux produces identical bytes and the git diff shows only real changes.

**Code.** `src/trajeval/runner.py`, `record()`:

```python
if "expected" in case and not force:
    out.append((where, "skipped", "already has `expected` (use --force to re-record)"))
    continue
traj, error = run_adapter(adapter, case, where)
if error:
    out.append((where, "error", error))
    continue
case["expected"] = {"steps": traj["steps"], "final": traj["final"]}
Path(where).write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
```

- The `skipped` branch is the overwrite guard.
- A crashing adapter never writes a file: a broken run must not become a golden.
- `usage` is not stored in the golden: token counts are not behaviour.
- `newline="\n"` stops Windows from writing `\r\n`.

**Why this way.** Files in git (not a database) make every golden change visible in code review,
tied to the commit it describes, and blame-able. One file per case keeps merge conflicts local
and lets an annotation point at the exact failing case. See ADR 0003.

**Interview.** *"Your golden test fails after a legitimate change. What do you do?"* Read the
diff to confirm the new path is what we want, re-record only that case with
`trajeval record --cases cases/that-case.json --force`, and commit the golden change in the same
PR as the code change, so the reviewer approves the behaviour change explicitly. Never re-record
everything to make CI pass.

---

## 4. The adapter boundary

**Analogy.** A travel plug adapter. The socket (trajeval) has one shape; every country's plug
(agent framework) is different; a small adapter in between means neither side changes.

**Plain words.** trajeval does not know how your agent works. You write one small Python
function that takes a case and returns a trajectory. That function is the only place that
knows both sides.

**In this repo.** `examples/refund_agent/adapter.py`, the whole file:

```python
from . import agent


def run_case(case):
    result = agent.run_agent(
        case["input"]["order_id"],
        case.get("model_script", []),
        case.get("decisions", []),
    )
    return {"schema_version": 1, "case_id": case["case_id"], **result}
```

You point trajeval at it with `--adapter examples.refund_agent.adapter:run_case`.

**Deeper.** trajeval imports the adapter with `importlib`, calls it once per case per run, and
then validates what comes back. Three protections sit around the call:

1. **Deep copy**: the adapter gets `copy.deepcopy(case)`. A real agent may pop items off
   `decisions` as it consumes them; without the copy, run 2 of `--runs 3` would see an empty
   list, and `record` would write the mutated case back to disk.
2. **Crash isolation**: any exception is caught and becomes that case's failure, with the
   traceback in the report. The other cases still run.
3. **Output validation**: the returned dict is checked against the schema, and its `case_id`
   must match.

**Code.** `src/trajeval/runner.py`:

```python
def load_adapter(spec):
    module_name, _, func_name = spec.partition(":")
    ...
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    try:
        module = importlib.import_module(module_name)
    except Exception:
        raise SchemaError(f"--adapter: cannot import {module_name!r}:\n{traceback.format_exc()}") from None
```

- `spec.partition(":")` splits `pkg.module:function` into its two halves.
- `sys.path.insert(0, os.getcwd())`: when you run the `trajeval` console script, Python puts the
  script's own `bin/` folder on `sys.path`, not your project folder, so your adapter would not be
  importable without this line.
- Any import failure (missing module, a syntax error in the agent) becomes a `SchemaError`, which
  the CLI turns into exit code 2: the gate is misconfigured, not the agent wrong.

```python
def run_adapter(adapter, case, where):
    try:
        traj = adapter(copy.deepcopy(case))
        validate_trajectory(traj, f"{where} (adapter output)")
    except SchemaError as e:
        return None, str(e)
    except Exception:
        return None, traceback.format_exc()
```

- Returns `(trajectory, None)` or `(None, error text)`; it never raises, so one bad case cannot
  stop the run.
- `except Exception` and not `BaseException`: Ctrl+C (`KeyboardInterrupt`) should still stop
  everything.

**Why this way.** An HTTP endpoint would need a server, a port and readiness checks in CI. A
subprocess protocol would cost a process per case and break on any stray `print`. A framework
plugin would tie trajeval to one framework. A plain function is the smallest seam that works for
any Python agent. See ADR 0002.

**Interview.** *"How would you test a non-Python agent with this?"* Write a ten-line Python
adapter that runs the agent as a subprocess or calls its HTTP endpoint, and converts its output
into the trajectory format. The core stays the same; only the adapter knows about the other
language.

---

## 5. Strict validation of every input

**Analogy.** A bouncer with a list. Not "looks roughly right"; your name is on the list, spelled
correctly, or you do not get in.

**Plain words.** Before comparing anything, trajeval checks every case file, every config file
and every adapter output against the exact expected shape, and rejects unknown fields.

**In this repo.** Misspell `ignore_args` as `ignore_arg` in a case and you get:
`cases/x.json: match: unknown field(s): ignore_arg`. Misspell `requires_approval` in the config
and you get `trajeval.toml [invariants]: unknown key(s): require_approval`.

**Deeper.** Rejecting unknown fields is the important part. A silently ignored typo in a safety
config means a safety check is off while CI is green. Errors name the file and the exact path
(`expected.steps[3].args`), so the fix takes seconds. Case-file and config errors exit with
code 2 ("the gate is misconfigured"); errors in an adapter's output fail just that case.

**Code.** `src/trajeval/schema.py`:

```python
def _fields(obj, where, required, optional=()):
    if not isinstance(obj, dict):
        _fail(where, "must be an object")
    missing = [k for k in required if k not in obj]
    if missing:
        _fail(where, f"missing field(s): {', '.join(missing)}")
    unknown = sorted(set(obj) - set(required) - set(optional))
    if unknown:
        _fail(where, f"unknown field(s): {', '.join(unknown)}")
```

- One helper does presence and strictness for every object in the format.
- `STEP_FIELDS` maps each step type to its required and optional fields, so step validation is a
  table lookup plus a few type checks.

```python
if type(value) is not int or value < 0:
```

- In Python `True` is an `int` (`isinstance(True, int)` is `True`). `type(value) is not int`
  rejects `"llm_calls": true`, which `isinstance` would let through.

**Why this way.** A schema library (Pydantic) would be less code but adds a dependency the
project under test may pin differently (ADR 0001). The hand-written validator is about 140 lines
and produces exactly the messages wanted.

**Interview.** *"Why fail on unknown fields? Isn't being lenient friendlier?"* For data that
configures a gate, leniency turns typos into silently disabled checks. Strictness costs a
one-line fix when you add a field; leniency costs an unnoticed hole in the safety net.

---

## 6. The matching algorithm

**Analogy.** Comparing two recipes. "Strict" means same steps, same order. "Ordered subset" means
every step from the original appears in the same order, but you may have added a pinch of salt
in between. Either way you first ignore things that do not matter, like which bowl you used.

**Plain words.** trajeval cleans both step lists the same way (drops ignored step types and
ignored arguments), then checks them in one of two modes, then reports *where* they first
differ and *which fields* differ.

**In this repo.** `examples/refund_agent/trajeval.toml`:

```toml
[match]
mode = "strict"
ignore_step_types = ["node"]       # graph bookkeeping
ignore_args = ["send_email.body"]  # free text the model may phrase differently
compare_final_output = false
```

**Deeper.** Four stages, all in `src/trajeval/match.py`:

1. **Options.** Project defaults from `[match]`, overridden key by key by a case's `match`
   block. A list in the case *replaces* the default list; it is not merged, so you can read a
   case and know its exact rules.
2. **Normalise.** Drop steps whose type is in `ignore_step_types`. For each `tool.arg.path` in
   `ignore_args`, remove that path from the tool's `args`, and from `payload.args` of an approval
   interrupt for the same tool (the approval usually carries the same args as the call it
   guards; ignoring one but not the other would make the ignore useless).
3. **First divergence.**
   - `strict`: walk both lists together; the first index where they differ (or one list ends) is
     the divergence.
   - `ordered_subset`: greedy scan. For each expected step, move forward through the actual
     steps until you find an equal one. If you run out, that expected step is "not found in
     order". Greedy is optimal for "is A a subsequence of B": taking the earliest match never
     prevents a later match.
4. **Explain.** Align both lists by step identity (type and name) with `difflib.SequenceMatcher`
   and, for aligned pairs that differ, list field-level differences such as
   `tool_call issue_refund.args.amount: expected 40.0, got 55.0`. Then a unified diff of
   one-line renderings. Final `status` is always compared; `output` only when enabled.

**Code.** The two modes, `src/trajeval/match.py`, `_first_divergence()`:

```python
if mode == "strict":
    for i in range(max(len(exp), len(act))):
        e = exp[i] if i < len(exp) else None
        a = act[i] if i < len(act) else None
        if e != a:
            return (f"step {i + 1}: expected `{render(e) if e is not None else '(end of run)'}`, "
                    f"got `{render(a) if a is not None else '(end of run)'}`")
    return None
j = 0
for i, e in enumerate(exp):
    while j < len(act) and act[j] != e:
        j += 1
    if j == len(act):
        return f"expected step {i + 1} `{render(e)}` not found in order in the actual run"
    j += 1
return None
```

- `range(max(...))` with `None` for the shorter list turns "the run stopped early" and "the run
  has extra steps" into the same comparison, reported as `(end of run)`.
- `e != a` compares whole dicts: type, name, args, payload, everything left after normalising.
- In the subset loop, `j` only moves forward, so order is enforced and the scan is O(n + m).

Removing a nested argument without mutating the input:

```python
def _without(obj, path):
    if not isinstance(obj, dict) or path[0] not in obj:
        return obj
    if len(path) == 1:
        return {k: v for k, v in obj.items() if k != path[0]}
    return {**obj, path[0]: _without(obj[path[0]], path[1:])}
```

- Builds new dicts on the way down instead of deleting keys, so the golden loaded in memory and
  the adapter's trajectory are never changed by the comparison.

**Why this way.** `strict` is the default because `ordered_subset` silently accepts *extra*
calls, and an extra `issue_refund` is exactly what a gate must catch (ADR 0004). The report leads
with the first divergence rather than the diff because a unified diff cannot show "moved": when
two steps swap, difflib keeps one and marks the other removed and added, and which one it keeps
is arbitrary (WHAT_BROKE #3).

**Interview.** *"Why not use an LLM to judge whether two trajectories are equivalent?"* It costs
money on every PR, is non-deterministic, and cannot explain itself as precisely as "step 5:
expected `issue_refund`, got `send_email`". Exact matching after explicit normalisation is free,
repeatable and explainable; the normalisation rules (ignored types and args) are where you
encode "these differences do not matter", and they are reviewed in code.

---

## 7. Invariants

**Analogy.** House rules versus a recorded video of a good evening. The video shows one correct
evening. The rules ("nobody leaves the front door open") apply to every evening, including the
ones nobody filmed.

**Plain words.** Invariants are safety rules in `trajeval.toml` that every actual run must obey,
whatever its golden says, and even if it has no golden.

**In this repo.**

```toml
[invariants]
requires_approval = ["issue_refund"]                  # every refund needs its own approved interrupt
forbid_tool = ["delete_order"]                        # must never be called
max_steps = 40                                        # runaway-loop guard
max_tool_calls = { issue_refund = 2, send_email = 3 }
```

**Deeper.** `requires_approval` is the interesting one. Its rules, chosen to fail closed:

- An approval is an `interrupt` whose `payload.tool` names the tool, answered by a `resume` with
  `decision: "approve"`.
- **One approval authorises exactly one call.** Two refunds need two approvals.
- A rejected approval authorises nothing.
- If the approval's payload has `args`, the call must use exactly those args. Approving a $10
  refund must not authorise a $500 one.
- A `resume` answers only the latest interrupt.

Goldens and invariants catch different bugs, which is why they are reported separately:

| Regression | Golden | Invariant |
|---|---|---|
| Approval skipped | fails | fails |
| Receipt sent before refund | fails | silent (no ordering rule) |
| Refund cap removed | fails | silent (the human approved $55, the call used $55) |
| Unapproved refund in a scenario nobody recorded | no golden to compare | fails |

**Code.** `src/trajeval/invariants.py`:

```python
unused_approvals = []
asked = None

for n, step in enumerate(steps, start=1):
    kind = step["type"]
    if kind == "interrupt":
        asked = step["payload"]
    elif kind == "resume":
        if asked is not None and asked.get("tool") and step["decision"] == "approve":
            unused_approvals.append((asked["tool"], asked.get("args")))
        asked = None
    elif kind == "tool_call":
        ...
        if name in needs_approval:
            grant = next(
                (g for g in unused_approvals if g[0] == name and (g[1] is None or g[1] == step["args"])),
                None,
            )
            if grant is None:
                violations.append(f"requires_approval: run step {n} calls `{name}` without ...")
            else:
                unused_approvals.remove(grant)
```

- `asked` remembers the latest interrupt until a `resume` answers it; `asked = None` after every
  resume means one answer cannot be reused.
- `unused_approvals` is a list of `(tool, args)` grants. Appended on approve, removed when a call
  uses it: that removal is what makes one approval worth exactly one call.
- `g[1] is None or g[1] == step["args"]`: a payload without args authorises any args; a payload
  with args must match exactly.
- Numbers are `run step N`, counted over the full trajectory including `node` steps, unlike the
  matcher's `step N`, which counts after ignores (WHAT_BROKE #2).

**Why this way.** Encoding safety only in goldens fails when a golden is recorded from a buggy
agent: the golden blesses the bug. An invariant is a rule no recording can override. Four
declarative rules instead of arbitrary Python predicates keep the config reviewable (ADR 0005).

**Interview.** *"An agent gets one approval and then calls the risky tool twice. How do you catch
that?"* Treat approvals as single-use grants: each approved interrupt adds one grant for that
tool (and those args), each call consumes one, and a call with no grant left is a violation. A
boolean "was approved at some point" flag would miss it; trajeval has a test for exactly this
(`test_one_approval_does_not_authorise_two_calls`).

---

## 8. Determinism, live replay and flake handling

**Analogy.** Rehearsing a play with a recording of the lead actor's lines versus with the actor
in the room. The recording is free and identical every night, so you can test the lighting and
the set changes. Only the live actor tells you whether the performance changed, and they are
never exactly the same twice.

**Plain words.** In deterministic replay, the model is replaced by its recorded outputs, so the
same case always gives the same trajectory, at no cost. In live replay, the real model runs, so
you see prompt and model changes, but it costs money and varies between runs, so you run each
case several times and require most runs to pass.

**In this repo.** The example agent is deterministic: its "model" reads `model_script`. Every
PR replays the 10 cases with zero model calls. For a live adapter you would run:

```
trajeval replay --cases cases --adapter my_agent.live_adapter:run_case --runs 5 --min-pass 4
```

and the report shows, per case, `4/5 (min 4, flake 20%)`.

**Deeper.** What each mode catches:

- Deterministic: changes in the code *around* the model: graph edges, approval gates, argument
  handling, tool wiring. It **cannot** see prompt or model drift, because the model is never
  consulted.
- Live: prompt and model drift, but non-deterministically.

A subtle limit of deterministic replay (found while building, WHAT_BROKE #4): once a code change
makes the path diverge, the recorded model is off-script. It has no turns for the new path, so
later steps, and sometimes the final status, say nothing about what a real model would do. The
first divergence is the finding.

`--min-pass` defaults to `--runs`: asking for more runs never quietly lowers the bar. trajeval
always runs all N runs, even when the result is already decided, so the flake rate is exact
(the code marks this with a `ponytail:` comment as the place to stop early if cost matters more).

**Code.** `src/trajeval/runner.py`, `replay()`:

```python
for _ in range(runs):
    start = time.perf_counter()
    traj, error = run_adapter(adapter, case, where)
    result.seconds += time.perf_counter() - start
    outcome = RunOutcome(error=error) if error else grade(case, traj, config)
    ...
    if outcome.passed:
        result.passes += 1
    elif result.failure is None:
        result.failure = outcome
```

and on the result:

```python
@property
def passed(self):
    return self.passes >= self.min_pass

@property
def flake_rate(self):
    return (self.runs - self.passes) / self.runs
```

- A case passes when at least K of its N runs passed.
- Only the *first* failing run is kept for the report, so a 5-run case does not print five
  copies of the same diff.

**Why this way.** Live replay on every PR would cost money on every push and flake; a flaky
required check teaches a team to press "re-run" until green, which destroys the gate. So:
deterministic on every PR, live on a schedule or a PR label (ADR 0006).

**Interview.** *"Your live eval passes 4 of 5 runs. Ship or not?"* It depends on the threshold
agreed before looking: if the case is `--min-pass 4`, it passes, and the 20% flake rate is
tracked. If a case's flake rate rises over time, that is a signal in itself (model drift or an
ambiguous prompt), even while it still passes. Never lower the threshold after seeing the
result.

---

## 9. Exit codes and how a CI check blocks a merge

**Analogy.** A turnstile. It does not argue; it is either green or red. But it only stops people
if it is actually installed across the entrance.

**Plain words.** A program tells CI whether it succeeded through its exit code. Zero means
success; anything else means failure. GitHub turns that into a green or red check on the pull
request, and branch protection decides whether red blocks the merge.

**In this repo.** `src/trajeval/cli.py`:

| Code | Meaning |
|---|---|
| 0 | every case passed |
| 1 | at least one case failed (golden mismatch, invariant violation, adapter error, no golden) |
| 2 | the gate itself is misconfigured (bad case file or config, adapter not importable, bad flags) |

**Deeper.** Separating 1 from 2 tells you whether the *agent* is wrong or the *gate setup* is
wrong. argparse already exits with 2 for bad flags, so trajeval uses 2 for every "you set it up
wrong" error, consistently.

Making the check block merges is a repository setting, not code: Settings, Branches (or Rules),
a rule for `main`, "Require status checks to pass before merging", select the job's check.
Without that rule a red check is advice.

Two more outputs make failures readable on GitHub:

- `GITHUB_STEP_SUMMARY`: a file path GitHub sets for each step; Markdown appended to it is shown
  on the run's summary page. trajeval appends its report there.
- Workflow commands: a line printed as `::error file=path,title=...::message` becomes an
  annotation attached to that file in the PR. trajeval prints one per failing case, pointing at
  the case JSON. Values are escaped (`%` -> `%25`, newline -> `%0A`, and `:` / `,` inside
  properties) because those characters are part of the command syntax.

**Code.** `src/trajeval/cli.py`, end of `_replay()` and `main()`:

```python
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write(md)
if os.environ.get("GITHUB_ACTIONS") == "true":
    for line in report.annotations(results):
        print(line)
return 0 if all(r.passed for r in results) else 1
```

```python
try:
    return _record(args) if args.command == "record" else _replay(args, parser)
except SchemaError as e:
    print(f"trajeval: error: {e}", file=sys.stderr)
    return 2
```

- Mode `"a"` appends: other steps in the same job may already have written to the summary.
- Annotations are printed only when `GITHUB_ACTIONS` is `"true"`, so local runs are not cluttered
  with `::error` lines.
- Every configuration problem is raised as `SchemaError` and mapped to exit code 2 in one place.

**Why this way.** Exit codes are the universal CI contract; every CI system understands them.
The report and annotations make the failure readable without opening logs.

**Interview.** *"Your eval job fails but the PR still merged. Why?"* The check was not marked as
required in branch protection (or an admin bypassed it). A failing job only blocks merging when
the branch rule requires that check. Also check the job really exits non-zero: a script that
prints "FAIL" and exits 0 is green.

---

## 10. How a composite GitHub Action works

**Analogy.** A recipe card you can hand to another kitchen. They do not need your kitchen; they
follow the steps with their own ingredients.

**Plain words.** A composite action is a reusable list of workflow steps in an `action.yml`
file. Another repository runs it with one `uses:` line and some inputs. The steps run on the
caller's runner, in the caller's checkout.

**In this repo.** `action.yml` at the repo root has three steps: set up Python, run your optional
`install` command, run `trajeval replay`. A consumer writes:

```yaml
- uses: aman99dex/trajectory-eval-gate@v1
  with:
    cases: evals/cases
    adapter: my_agent.evals.adapter:run_case
    install: pip install -e .
```

This repo's own CI (`.github/workflows/ci.yml`) runs the action on itself with `uses: ./`, so a
broken `action.yml` fails here first.

**Deeper.** Key facts:

- `$GITHUB_ACTION_PATH` is where GitHub checked out the action's own repository. Its `src/` is
  trajeval.
- Because trajeval has no dependencies, adding that `src/` to `PYTHONPATH` is a complete
  install. That matters for uv and Poetry projects: they install the agent into their own
  virtualenv, and a `pip install` of trajeval into the setup-python interpreter would land in a
  different environment from the agent. With `PYTHONPATH`, `uv run python -m trajeval` runs
  inside the project's environment and still finds trajeval.
- Inputs are passed to the script as environment variables, never pasted into the script with
  `${{ }}`. Pasting would let an input containing `"; rm -rf ~` run as shell code.
- `@v1` is a git tag in the action's repository; it is moved forward on compatible releases.

**Code.** `action.yml`, the replay step:

```yaml
env:
  TRAJEVAL_CASES: ${{ inputs.cases }}
  TRAJEVAL_PYTHON: ${{ inputs.python }}
  ...
run: |
  export PYTHONPATH="$GITHUB_ACTION_PATH/src${PYTHONPATH:+:$PYTHONPATH}"
  args=(replay --cases "$TRAJEVAL_CASES" --adapter "$TRAJEVAL_ADAPTER" --runs "$TRAJEVAL_RUNS")
  if [ -n "$TRAJEVAL_CONFIG" ]; then args+=(--config "$TRAJEVAL_CONFIG"); fi
  if [ -n "$TRAJEVAL_MIN_PASS" ]; then args+=(--min-pass "$TRAJEVAL_MIN_PASS"); fi
  $TRAJEVAL_PYTHON -m trajeval "${args[@]}"
```

- `${PYTHONPATH:+:$PYTHONPATH}` appends the existing `PYTHONPATH` only if it was set, so an
  unset variable does not leave a dangling `:` and an empty entry.
- `args=(...)` is a bash array; `"${args[@]}"` expands each element as one argument, so paths
  with spaces survive.
- Optional flags are added only when their input is non-empty.
- `$TRAJEVAL_PYTHON` is deliberately unquoted so `uv run python` splits into three words.

**Why this way.** A Docker action runs in its own container and cannot import the consumer's
installed agent; it also only runs on Linux runners. A JavaScript action would wrap a Python
tool in Node for no gain (ADR 0007).

**Interview.** *"Composite, Docker or JavaScript action: how do you choose?"* JavaScript for
fast, cross-platform logic in Node. Docker when you need a fixed toolchain and do not need the
caller's environment. Composite when you want to reuse shell steps and other actions inside the
caller's own environment, which is what an eval gate needs, because it must import the caller's
code.

---

## 11. Cost accounting

**Analogy.** A taxi meter. You might not mind the fare, but you want to see it, every ride.

**Plain words.** Every adapter can report how many tokens and model calls a run used. trajeval
adds them up across all cases and runs and prints the total with the timing, so the cost of a CI
run is visible next to its result.

**In this repo.** The passing run prints:

```
**Usage:** 27 LLM calls, 0 input tokens, 0 output tokens, adapter time 0.002s, wall clock 0.003s
```

The 27 are model turns served from recorded scripts (zero tokens, because no model ran). They
are also how many real calls one live run of this suite would make if the model took the
recorded paths, a useful number before turning live replay on.

**Deeper.** `usage` is optional in the trajectory and has three integer fields:
`input_tokens`, `output_tokens`, `llm_calls`. trajeval sums all runs, not just passing ones,
because every run costs money. It reports two times: adapter time (sum over all adapter calls)
and wall clock (the whole replay). Money is deliberately not computed: prices change and differ
per model, while token counts are facts.

**Code.** `src/trajeval/runner.py` and `src/trajeval/report.py`:

```python
if traj is not None:
    for key in USAGE_KEYS:
        result.usage[key] += traj.get("usage", {}).get(key, 0)
```

```python
usage = {k: sum(r.usage[k] for r in results) for k in USAGE_KEYS}
```

- Per run, per case, then summed across cases; missing keys count as 0.
- A crashed run has no trajectory, so it contributes no usage (`traj is not None`).

**Why this way.** Tokens and calls are what providers bill; converting to currency inside a CI
tool would hard-code prices that go stale. The JSON report (`--json`) carries the same totals so
a dashboard can apply current prices.

**Interview.** *"How would you keep the cost of agent evals under control?"* Deterministic replay
on every PR (zero model calls), live replay on a schedule or a label, `--runs` only as high as
the flake rate needs, usage printed on every run so a cost jump is visible in the PR that caused
it, and if needed, stop early once a case's result is decided.

---

## Where to go next

- `docs/trajectory-format.md`: the contract, as a reference.
- `docs/adr/`: one page per decision, with the alternatives that lost.
- `docs/WHAT_BROKE.md`: what actually went wrong while building this, and what it taught.
- `examples/refund_agent/BROKEN.md`: the gate catching three regressions, with real output.
