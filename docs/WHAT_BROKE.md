# What broke

A running log of real errors, wrong assumptions and fixes hit while building trajeval, in the
order they happened. Nothing here is hypothetical.

## 1. `uv sync` failed: README.md did not exist yet

**What happened.** The first `uv sync` died with
`failed to open file ...\README.md: The system cannot find the file specified`.

**Why.** `pyproject.toml` declares `readme = "README.md"`, and the build backend reads that file
when it builds the package (even an editable dev install). I wrote the code before the docs.

**Fix.** Created the README first. Lesson: every file `pyproject.toml` points at is part of the
build, not decoration.

## 2. Two different step numbers for the same step

**What happened.** The first time I broke the example agent on purpose (approval skipped), the
report said `step 3: expected interrupt approval ...` for the golden mismatch and
`requires_approval: step 8 calls issue_refund ...` for the invariant, about the same moment in
the same run. My own regression test asserted "step 7" and failed.

**Why.** The matcher numbers steps after normalisation (with `ignore_step_types = ["node"]`, the
`node` steps are gone), while invariants run on the raw trajectory, where every `node` step
counts. Both numbers were correct; the report did not say which list each one counted.

**Fix.** Invariant messages now say `run step N` (position in the full trajectory) and the
golden mismatch keeps `step N`, which is the line number in the diff printed right under it.
A small wording change, but without it a reader of a failing CI check looks at the wrong step.

## 3. Wrong assumption: a unified diff shows "moved" steps

**What happened.** A matcher test swapped two tool calls (`a, b` became `b, a`) and asserted the
diff would show `-tool_call a` and `+tool_call a`. It showed `-tool_call b` and `+tool_call b`.

**Why.** A unified diff has no notion of "moved". `difflib` keeps one longest common
subsequence (here, `a`) and marks the other line as removed and added. Which line it keeps is
an implementation detail.

**Fix.** The test now asserts on the line difflib actually moves. The real lesson is about the
report: the diff alone is ambiguous for reorders, which is why the report leads with the
**first divergence** line (`step 1: expected tool_call a, got tool_call b`). That line does not
depend on how the diff aligns.

## 4. Off-script replay: once the path diverges, the recorded model runs out

**What happened.** With the approval step removed from the agent, the cases
`awaiting-approval` and `refund-rejected-by-reviewer` did not just show a missing interrupt.
Their final status changed to `failed` with "model script ended without a final answer".

**Why.** The recorded model script only covers the path the agent took when the golden was
recorded. In those two cases the original run stopped at the approval (paused or rejected), so
the script has no turn after the refund. When the changed code carried on past that point, the
scripted model had nothing left to say.

**What it means.** This is the honest limit of deterministic replay: it can tell you *that* the
path changed and *where* (step 3, the missing interrupt), but everything after the first
divergence is off-script and not a prediction of what a real model would do. The gate reads
the first divergence as the finding, and so should a human. Documented in the README trade-off
section.

## 5. Not a crash, but a finding: reordering made a failed refund send a receipt

**What happened.** Regression (b) moves the receipt email above the refund call. In
`refund-provider-declined` the payment provider rejects the refund, yet the customer has
already been emailed "We refunded $60.00". A final-answer eval would see status `failed` in both
versions and pass the change. The trajectory diff shows the extra `send_email` before
`issue_refund`.

## 6. Not caught by invariants: the refund cap removal

**What happened.** Regression (c) removes the cap at the order total. I expected the approval
invariant to have nothing to say, and it did not: the human approved $55, the call used $55, so
"every refund has its own approval for these exact args" holds. Only the golden for
`over-request-capped` failed (`args.amount: expected 40.0, got 55.0`). This is the clearest
example in the repo of why goldens and invariants are separate checks: they catch different
bugs.

## 7. Checked on purpose: the adapter is not importable without the working directory on sys.path

**What I did.** `load_adapter` inserts the working directory into `sys.path` before importing
the adapter. To confirm the line is needed and not cargo cult, I disabled it and ran the
installed console script (`.venv/Scripts/trajeval.exe replay ...`) from the repo root. It
failed with `ModuleNotFoundError: No module named 'examples'`.

**Why.** A console script's `sys.path[0]` is the directory of the script itself (the
virtualenv's `bin/` or `Scripts/`), not the directory you run it from. `python -m trajeval`
would have worked without the line, which is why the bug would only show up for people using
the installed command.

**Fix.** The line stays, with a comment explaining it.
