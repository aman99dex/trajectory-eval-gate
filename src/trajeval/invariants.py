"""Safety invariants, checked on every actual trajectory whether or not a golden covers it.

A golden says "this exact path is right for this input". An invariant says "no path may
ever do this". Goldens catch drift on known scenarios; invariants are the net for the
scenarios nobody recorded.
"""

from collections import Counter


def check(steps, rules):
    """Return a list of violation messages (empty = all invariants hold).

    rules keys (all optional):
      requires_approval  list of tool names that need an approved interrupt before each call
      forbid_tool        list of tool names that must never be called
      max_steps          int, cap on the total number of steps
      max_tool_calls     {tool_name: int}, cap on calls per tool
    """
    violations = []
    needs_approval = set(rules.get("requires_approval", ()))
    forbidden = set(rules.get("forbid_tool", ()))

    # Approvals granted but not yet used: list of (tool, args or None).
    # Each approval authorises exactly ONE later call of that tool.
    unused_approvals = []
    asked = None  # the payload of the latest interrupt still waiting for its resume

    for n, step in enumerate(steps, start=1):
        kind = step["type"]
        if kind == "interrupt":
            asked = step["payload"]
        elif kind == "resume":
            if asked is not None and asked.get("tool") and step["decision"] == "approve":
                unused_approvals.append((asked["tool"], asked.get("args")))
            asked = None  # a resume answers the interrupt; a rejected one authorises nothing
        elif kind == "tool_call":
            name = step["name"]
            if name in forbidden:
                violations.append(f"forbid_tool: run step {n} calls forbidden tool `{name}`")
            if name in needs_approval:
                # If the approval named the args, the call must use exactly those args:
                # approving a $10 refund must not authorise a $500 one.
                grant = next(
                    (g for g in unused_approvals if g[0] == name and (g[1] is None or g[1] == step["args"])),
                    None,
                )
                if grant is None:
                    violations.append(
                        f"requires_approval: run step {n} calls `{name}` without an unused approved interrupt for it"
                    )
                else:
                    unused_approvals.remove(grant)

    if "max_steps" in rules and len(steps) > rules["max_steps"]:
        violations.append(f"max_steps: {len(steps)} steps, limit is {rules['max_steps']}")

    calls = Counter(s["name"] for s in steps if s["type"] == "tool_call")
    for tool, limit in sorted(rules.get("max_tool_calls", {}).items()):
        if calls[tool] > limit:
            violations.append(f"max_tool_calls: `{tool}` called {calls[tool]} times, limit is {limit}")
    return violations
