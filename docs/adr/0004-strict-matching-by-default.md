# ADR 0004: Strict matching is the default; ordered_subset is opt-in

**Status:** accepted

## Context
Two modes: `strict` (same steps, same order) and `ordered_subset` (expected steps appear in
order, extra steps allowed).

## Decision
`strict` is the default. Teams loosen it deliberately, per project or per case, and narrow the
noise with `ignore_step_types` (usually `node`) and `ignore_args` (free-text arguments).

## Alternatives rejected
- **ordered_subset by default.** It silently accepts *extra* tool calls. An extra
  `issue_refund`, an extra `send_email` or an extra `delete_*` is exactly the regression a gate
  exists to catch. A default should fail closed.
- **Unordered (set) matching.** Loses the property that matters most for agents with side
  effects: the receipt must come after the refund, the approval before the action.
- **Fuzzy / LLM-judged similarity.** Non-deterministic, costs money, and cannot explain itself
  as precisely as "step 5: expected X, got Y".

## Consequences
- Some legitimate changes (an extra read-only lookup) fail the gate and need a re-record or an
  `ordered_subset` override for that case. That friction is intended.
- `ordered_subset` uses a greedy scan, which is optimal for "is A a subsequence of B", so it
  never reports a false mismatch. It still catches reordering and missing steps.
- Invariants (ADR 0005) cover what `ordered_subset` lets through, such as call counts.
