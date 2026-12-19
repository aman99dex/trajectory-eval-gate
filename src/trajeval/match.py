"""Compare an actual trajectory against its golden ("expected") trajectory.

Two modes:
  strict          the compared steps must be identical, in the same order.
  ordered_subset  every expected step must appear in the actual run, in order;
                  extra actual steps are allowed.

Before comparing, both step lists are normalised the same way: ignored step types
are dropped and ignored argument paths are removed. Final status is always compared.
"""

import difflib
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class MatchOptions:
    mode: str = "strict"
    ignore_args: tuple = ()
    ignore_step_types: tuple = ()
    compare_final_output: bool = False


def options(project_defaults, case_overrides):
    """Per-case keys replace project defaults key by key (lists are replaced, not merged)."""
    merged = {**project_defaults, **case_overrides}
    return MatchOptions(
        mode=merged.get("mode", "strict"),
        ignore_args=tuple(merged.get("ignore_args", ())),
        ignore_step_types=tuple(merged.get("ignore_step_types", ())),
        compare_final_output=merged.get("compare_final_output", False),
    )


def _without(obj, path):
    """Return obj with the nested key path (e.g. ["email", "body"]) removed. Never mutates."""
    if not isinstance(obj, dict) or path[0] not in obj:
        return obj
    if len(path) == 1:
        return {k: v for k, v in obj.items() if k != path[0]}
    return {**obj, path[0]: _without(obj[path[0]], path[1:])}


def normalize(steps, opts):
    out = []
    for step in steps:
        if step["type"] in opts.ignore_step_types:
            continue
        for ignored in opts.ignore_args:
            tool, _, arg = ignored.partition(".")
            keys = arg.split(".")
            if step["type"] == "tool_call" and step["name"] == tool:
                step = {**step, "args": _without(step["args"], keys)}
            # An approval interrupt usually carries the same args as the call it guards,
            # so an arg ignored on the call is ignored inside the approval payload too.
            elif step["type"] == "interrupt" and step["payload"].get("tool") == tool:
                step = {**step, "payload": _without(step["payload"], ["args", *keys])}
        out.append(step)
    return out


def render(step):
    """One line per step, used in diffs: `tool_call lookup_order {"order_id": "A-100"}`."""
    label = step.get("name") or step.get("decision")
    rest = {k: v for k, v in step.items() if k not in ("type", "name", "decision")}
    return f"{step['type']} {label}" + (f" {json.dumps(rest, sort_keys=True)}" if rest else "")


def _identity(step):
    return step["type"], step.get("name") or step.get("decision")


def _value_diffs(expected, actual, path):
    """Field-level differences between two JSON values, as readable lines."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        out = []
        for key in sorted(expected.keys() | actual.keys()):
            sub = f"{path}.{key}"
            if key not in actual:
                out.append(f"{sub}: missing (expected {json.dumps(expected[key])})")
            elif key not in expected:
                out.append(f"{sub}: unexpected {json.dumps(actual[key])}")
            else:
                out += _value_diffs(expected[key], actual[key], sub)
        return out
    if expected == actual:
        return []
    return [f"{path}: expected {json.dumps(expected)}, got {json.dumps(actual)}"]


def _field_diffs(exp, act):
    """Align steps by (type, name) and report argument/payload differences between aligned pairs.

    This is what turns "step 4 differs" into "issue_refund args.amount: expected 40.0, got 55.0".
    """
    out = []
    matcher = difflib.SequenceMatcher(None, [_identity(s) for s in exp], [_identity(s) for s in act], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            continue
        for e, a in zip(exp[i1:i2], act[j1:j2]):
            if e != a:
                out += _value_diffs(e, a, f"{e['type']} {_identity(e)[1]}")
    return out


def _first_divergence(exp, act, mode):
    """Return a one-line description of where the step lists first diverge, or None."""
    if mode == "strict":
        for i in range(max(len(exp), len(act))):
            e = exp[i] if i < len(exp) else None
            a = act[i] if i < len(act) else None
            if e != a:
                return (f"step {i + 1}: expected `{render(e) if e is not None else '(end of run)'}`, "
                        f"got `{render(a) if a is not None else '(end of run)'}`")
        return None
    # ordered_subset: greedy scan. Greedy is optimal for "is exp a subsequence of act".
    j = 0
    for i, e in enumerate(exp):
        while j < len(act) and act[j] != e:
            j += 1
        if j == len(act):
            return f"expected step {i + 1} `{render(e)}` not found in order in the actual run"
        j += 1
    return None


def compare(expected, actual, opts):
    """Return (problems, diff). No problems means the case matches its golden.

    problems[0] is the headline (first divergence); later lines are details.
    """
    exp = normalize(expected["steps"], opts)
    act = normalize(actual["steps"], opts)
    problems, diff = [], ""
    divergence = _first_divergence(exp, act, opts.mode)
    if divergence:
        problems.append(divergence)
        problems += _field_diffs(exp, act)
        diff = "\n".join(difflib.unified_diff(
            [render(s) for s in exp], [render(s) for s in act],
            "expected", "actual", lineterm="",
        ))
    e_final, a_final = expected["final"], actual["final"]
    if e_final["status"] != a_final["status"]:
        problems.append(f"final.status: expected {e_final['status']!r}, got {a_final['status']!r}")
    if opts.compare_final_output and e_final.get("output") != a_final.get("output"):
        problems.append(f"final.output: expected {json.dumps(e_final.get('output'))}, "
                        f"got {json.dumps(a_final.get('output'))}")
    return problems, diff
