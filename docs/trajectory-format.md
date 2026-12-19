# Trajectory format reference (schema_version 1)

This is the contract between trajeval and the agent under test. trajeval knows nothing about
your framework; it only reads case files, calls your adapter, and reads what the adapter returns.

```
case file (*.json) --> trajeval --> run_case(case) --> your agent --> trajectory dict --> trajeval
```

Validation is strict: a missing required field, a wrong type, or an **unknown field** is an
error that names the file and the field path, for example
`cases/refund.json: expected.steps[3].args: must be an object`. Schema errors in case files stop
the run with exit code 2; schema errors in an adapter's output fail that case.

## 1. The adapter

A Python callable referenced as `module.path:function`:

```python
def run_case(case: dict) -> dict: ...
```

- trajeval imports the module from the working directory (the repository root in CI), so
  `my_project.evals.adapter:run_case` works for code in your repo or for an installed package.
- It is called once per case per run, with a **deep copy** of the whole case dict. Mutating it
  is safe.
- If it raises, that case fails with the traceback in the report; other cases still run.
- It must return a trajectory (section 3) whose `case_id` equals the case's `case_id`.

A minimal adapter for a deterministic replay:

```python
def run_case(case):
    agent = build_agent(fake_model=ScriptedModel(case["model_script"]))
    result = agent.run(case["input"], approvals=case["decisions"])
    return {"schema_version": 1, "case_id": case["case_id"],
            "steps": result.steps, "final": result.final, "usage": result.usage}
```

## 2. Case file

One JSON file per scenario. Fields:

| Field | Required | Type | Meaning |
|---|---|---|---|
| `schema_version` | yes | `1` | Format version. |
| `case_id` | yes | non-empty string | Unique across the cases directory. Shown in reports. |
| `description` | no | string | Human text. |
| `input` | yes | object | Passed to the adapter untouched. Your agent's input. |
| `decisions` | no | list | Passed through untouched. Answers to human-approval interrupts, in order, e.g. `{"decision": "approve", "by": "alice"}`. |
| `model_script` | no | list | Passed through untouched. Recorded model outputs, so the agent can replay without calling a model. |
| `expected` | no | object | The golden: `{"steps": [...], "final": {...}}`, same shapes as the trajectory. Absent until `trajeval record` writes it. |
| `match` | no | object | Per-case overrides of the `[match]` defaults in `trajeval.toml` (section 5). |

```json
{
  "schema_version": 1,
  "case_id": "overdue-30d-first-reminder",
  "description": "optional human text",
  "input": { "invoice_id": "INV-1001" },
  "decisions": [ { "decision": "approve", "by": "alice" } ],
  "model_script": [ ],
  "expected": { "steps": [ ], "final": { "status": "completed", "output": "..." } },
  "match": { "mode": "strict", "ignore_args": ["send_dunning_email.body"], "ignore_step_types": ["node"], "compare_final_output": false }
}
```

## 3. Trajectory (adapter output)

| Field | Required | Type | Meaning |
|---|---|---|---|
| `schema_version` | yes | `1` | |
| `case_id` | yes | string | Must equal the case's `case_id`. |
| `steps` | yes | list of steps | What the agent did, in order (section 4). |
| `final` | yes | object | `{"status": ..., "output": ...}`. `status` is one of `completed`, `rejected`, `failed`, `paused`. `output` is optional and may be any JSON value. |
| `usage` | no | object | Any of `input_tokens`, `output_tokens`, `llm_calls`, each a non-negative integer. Summed across all cases and runs in the report. |

```json
{
  "schema_version": 1,
  "case_id": "overdue-30d-first-reminder",
  "steps": [
    { "type": "node", "name": "agent" },
    { "type": "tool_call", "name": "lookup_invoice", "args": { "invoice_id": "INV-1001" } },
    { "type": "interrupt", "name": "approval", "payload": { "tool": "send_dunning_email", "args": { } } },
    { "type": "resume", "decision": "approve", "by": "alice" },
    { "type": "tool_call", "name": "send_dunning_email", "args": { } }
  ],
  "final": { "status": "completed", "output": "..." },
  "usage": { "input_tokens": 0, "output_tokens": 0, "llm_calls": 0 }
}
```

## 4. Steps

Exactly four types. Fields beyond those listed are rejected.

| `type` | Required fields | Optional | Meaning |
|---|---|---|---|
| `node` | `name` (string) | | A graph node / phase ran. Usually ignored when matching. |
| `tool_call` | `name` (string), `args` (object) | | A tool was called with these arguments. Record the args **actually sent** to the tool, after any code-side changes. |
| `interrupt` | `name` (string), `payload` (object) | | The run paused for a human. |
| `resume` | `decision` (string) | `by` (string) | The human answered the latest interrupt. |

**Approval interrupts.** For the `requires_approval` invariant, an approval request is an
`interrupt` whose `payload.tool` names the tool. If the payload also has `args`, the later call
must use exactly those args (approving a $10 refund does not authorise a $500 one). A `resume`
with `decision: "approve"` grants one call; any other decision grants nothing. See
[ADR 0005](adr/0005-invariants-separate-from-goldens.md).

## 5. Matching options

Set project defaults in `trajeval.toml` under `[match]`; a case's `match` object replaces them
key by key (a list in the case replaces the default list; it is not merged).

| Key | Default | Meaning |
|---|---|---|
| `mode` | `"strict"` | `strict`: same steps, same order. `ordered_subset`: every expected step must appear in order; extra actual steps are allowed. |
| `ignore_step_types` | `[]` | Step types dropped from both sides before comparing, e.g. `["node"]`. |
| `ignore_args` | `[]` | `tool.arg` or `tool.arg.nested` paths removed from that tool's `args` on both sides, and from `payload.args` of an interrupt whose `payload.tool` is that tool. |
| `compare_final_output` | `false` | Also compare `final.output`. `final.status` is **always** compared. |

Steps are compared by full equality after these removals. JSON numbers compare by value
(`40` equals `40.0`).

## 6. trajeval.toml

```toml
[match]
mode = "strict"
ignore_step_types = ["node"]
ignore_args = ["send_email.body"]
compare_final_output = false

[invariants]
requires_approval = ["issue_refund"]          # each call needs its own approved interrupt first
forbid_tool = ["delete_order"]                # never allowed
max_steps = 40                                # total steps in a run, all types counted
max_tool_calls = { issue_refund = 2 }         # per tool
```

Unknown tables or keys are errors. Without `--config`, `./trajeval.toml` is used if it exists;
otherwise matching is strict and there are no invariants. An explicit `--config` path that does
not exist is an error.

## 7. Exit codes

| Code | Meaning |
|---|---|
| 0 | Every case passed. |
| 1 | At least one case failed: golden mismatch, invariant violation, adapter error, or no golden recorded. |
| 2 | The gate is misconfigured: invalid case file or config, duplicate `case_id`, adapter not importable, bad flags. |
