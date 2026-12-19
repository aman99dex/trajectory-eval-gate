# Breaking the refund agent on purpose

Three small, plausible code changes, each of which a final-answer eval would wave through.
They are automated in [`tests/test_refund_example.py`](../../tests/test_refund_example.py): each
test applies the change with `monkeypatch`, replays the committed goldens and asserts the gate
fails with the message below. The output is real, trimmed to the interesting lines.

## (a) The approval step is skipped

The change: `RISKY_TOOLS = set()` ("refunds are slow, drop the approval").

```
## trajeval: FAIL (3/10 cases passed)
| `small-refund-approved` | FAIL | 0/1 | step 3: expected `interrupt approval {"payload": {"args": {"amount": 40.0, "order_id": "A-100"}, "tool": "issue_refund"}}`, got `tool_call issue_refund {"args": {"amount": 40.0, "order_id": "A-100"}}` |
**Totals:** 10 cases, 3 passed, 7 failed (7 golden mismatch, 7 invariant violation, 0 adapter error), 10 adapter runs

### FAIL `awaiting-approval` (examples/refund_agent/cases/awaiting-approval.json)
- step 3: expected `interrupt approval {...}`, got `tool_call issue_refund {...}`
- final.status: expected 'paused', got 'failed'
-interrupt approval {"payload": {"args": {"amount": 40.0, "order_id": "A-100"}, "tool": "issue_refund"}}
+tool_call issue_refund {"args": {"amount": 40.0, "order_id": "A-100"}}
+tool_call send_email {"args": {"subject": "Refund for order A-100", "to": "dana@example.com"}}
Invariant violations:
- requires_approval: run step 8 calls `issue_refund` without an unused approved interrupt for it
```

Caught twice, independently: every golden that contains a refund differs, and the
`requires_approval` invariant fires on the actual run. The invariant would still fire for a
scenario nobody recorded. In `awaiting-approval` the money went out with no human involved at
all, while the final answer still looked like a normal reply.

## (b) A tool call is reordered

The change: in `execute()`, the receipt email is sent before `issue_refund` instead of after.

```
## trajeval: FAIL (5/10 cases passed)
| `small-refund-approved` | FAIL | 0/1 | step 5: expected `tool_call issue_refund {"args": {"amount": 40.0, "order_id": "A-100"}}`, got `tool_call send_email {"args": {"subject": "Refund for order A-100", "to": "dana@example.com"}}` |
**Totals:** 10 cases, 5 passed, 5 failed (5 golden mismatch, 0 invariant violation, 0 adapter error), 10 adapter runs
 resume approve {"by": "alice"}
+tool_call send_email {"args": {"subject": "Refund for order A-100", "to": "dana@example.com"}}
 tool_call issue_refund {"args": {"amount": 40.0, "order_id": "A-100"}}
-tool_call send_email {"args": {"subject": "Refund for order A-100", "to": "dana@example.com"}}
```

No invariant covers ordering, so only the goldens catch it. It matters: in
`refund-provider-declined` the refund fails *after* the customer was told it succeeded. The
final status is `failed` before and after the change, so a final-answer check passes it.

## (c) An argument changes

The change: `refund_amount()` stops capping the refund at the order total.

```
## trajeval: FAIL (9/10 cases passed)
| `over-request-capped` | FAIL | 0/1 | step 3: expected `interrupt approval {"payload": {"args": {"amount": 40.0, ...}}}`, got `interrupt approval {"payload": {"args": {"amount": 55.0, ...}}}` |
Golden mismatch:
- interrupt approval.payload.args.amount: expected 40.0, got 55.0
- tool_call issue_refund.args.amount: expected 40.0, got 55.0
```

Only the one case that exercises the cap fails, and the report names the exact field. The
invariants stay silent: the reviewer approved $55 and the call used $55. That is why goldens and
invariants are separate checks.
