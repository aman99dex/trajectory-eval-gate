"""Step builders, a case-file writer and fake adapters shared by the tests."""

import json


def node(name="agent"):
    return {"type": "node", "name": name}


def call(name, **args):
    return {"type": "tool_call", "name": name, "args": args}


def ask(tool, **args):
    return {"type": "interrupt", "name": "approval", "payload": {"tool": tool, "args": args}}


def resume(decision="approve", by="alice"):
    return {"type": "resume", "decision": decision, "by": by}


def done(output="ok"):
    return {"status": "completed", "output": output}


def write_case(folder, case_id, steps, final=None, expected="same", input_extra=None, **extra):
    """Write a case whose fake adapter (from_input) returns `steps`/`final`.

    expected="same" records the same trajectory as the golden; None leaves it unrecorded;
    a dict is used as-is.
    """
    final = final or done()
    case_input = {"steps": steps, "final": final, **(input_extra or {})}
    case = {"schema_version": 1, "case_id": case_id, "input": case_input, **extra}
    if expected == "same":
        case["expected"] = {"steps": steps, "final": final}
    elif expected is not None:
        case["expected"] = expected
    path = folder / f"{case_id}.json"
    path.write_text(json.dumps(case, indent=2), encoding="utf-8")
    return path


# ---- fake adapters (referenced as tests.fakes:<name>) ----

def from_input(case):
    """Return whatever trajectory the case's input describes."""
    return {"schema_version": 1, "case_id": case["case_id"], **case["input"]}


def crash(case):
    raise RuntimeError("tool server unreachable")


def wrong_shape(case):
    return {"schema_version": 1, "case_id": case["case_id"], "steps": [{"type": "tool_call", "name": "x"}],
            "final": done()}


def mutating(case):
    """Consumes the decisions list in place, like a real agent might."""
    while case.get("decisions"):
        case["decisions"].pop(0)
    return from_input(case)


RUN_COUNTS = {}


def flaky(case):
    """Fails on runs marked "F" in case input["pattern"] (e.g. "PFPP"), cycling per case."""
    n = RUN_COUNTS[case["case_id"]] = RUN_COUNTS.get(case["case_id"], 0) + 1
    pattern = case["input"]["pattern"]
    traj = {"schema_version": 1, "case_id": case["case_id"], "steps": case["input"]["steps"],
            "final": case["input"]["final"], "usage": {"input_tokens": 100, "output_tokens": 10, "llm_calls": 1}}
    if pattern[(n - 1) % len(pattern)] == "F":
        traj["final"] = {"status": "failed"}
    return traj
