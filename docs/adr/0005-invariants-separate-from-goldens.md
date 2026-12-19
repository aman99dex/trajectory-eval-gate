# ADR 0005: Invariants are checked on every run, separately from goldens

**Status:** accepted

## Context
A golden only protects the scenario it records. The dangerous behaviours (an unapproved
refund, a forbidden tool, a runaway loop) are the ones nobody thought to record.

## Decision
`[invariants]` in `trajeval.toml` are checked on every actual trajectory, whether or not the
case has a golden and whatever the golden says. Violations are reported separately from golden
mismatches. Supported: `requires_approval`, `forbid_tool`, `max_steps`, `max_tool_calls`.

`requires_approval` semantics, chosen to fail closed:
- An approval is an `interrupt` whose `payload.tool` names the tool, answered by the next
  `resume` with `decision: "approve"`.
- Each approval authorises exactly **one** later call. Two calls need two approvals.
- A rejected (or any non-approve) decision authorises nothing.
- If the payload carries `args`, the call must use exactly those args.
- A `resume` answers only the latest interrupt.

## Alternatives rejected
- **Encode safety only in goldens.** A golden that was recorded from a buggy agent blesses the
  bug. An invariant is a rule no recording can override.
- **Arbitrary Python predicates.** Flexible, but turns the config into code, makes the rules
  harder to review, and is easy to get subtly wrong. The four rules cover the common cases; more
  can be added when a real need appears.
- **Approvals as a simple counter per tool.** Lets a $10 approval authorise a $500 call.

## Consequences
- Some bugs trigger both checks (approval skipped: the golden differs AND the invariant fires),
  some only one (a reordered receipt: golden only; the refund cap removed: golden only; an
  unapproved refund in an unrecorded scenario: invariant only). See `examples/refund_agent/BROKEN.md`.
- Unknown config keys are errors, so a misspelt invariant cannot silently switch itself off.
- Invariant messages count steps in the full run (`run step 8`), golden mismatches count steps
  after ignores (`step 3`, matching the diff). See WHAT_BROKE #2.
