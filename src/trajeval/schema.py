"""Strict validation of golden case files and adapter trajectories.

Every error names the file and the exact field, e.g.
    cases/refund.json: expected.steps[3].args: must be an object
Unknown fields are errors too: a typo such as "ignore_arg" must not be silently ignored.
"""

SCHEMA_VERSION = 1
STEP_TYPES = ("node", "tool_call", "interrupt", "resume")
FINAL_STATUSES = ("completed", "rejected", "failed", "paused")
MATCH_MODES = ("strict", "ordered_subset")

# Per step type: (required fields, optional fields).
STEP_FIELDS = {
    "node": (("type", "name"), ()),
    "tool_call": (("type", "name", "args"), ()),
    "interrupt": (("type", "name", "payload"), ()),
    "resume": (("type", "decision"), ("by",)),
}


class SchemaError(Exception):
    """A case file, trajectory or config does not match the contract."""


def _fail(where, msg):
    raise SchemaError(f"{where}: {msg}")


def _fields(obj, where, required, optional=()):
    if not isinstance(obj, dict):
        _fail(where, "must be an object")
    missing = [k for k in required if k not in obj]
    if missing:
        _fail(where, f"missing field(s): {', '.join(missing)}")
    unknown = sorted(set(obj) - set(required) - set(optional))
    if unknown:
        _fail(where, f"unknown field(s): {', '.join(unknown)}")


def _string(value, where):
    if not isinstance(value, str) or not value:
        _fail(where, "must be a non-empty string")


def _object(value, where):
    if not isinstance(value, dict):
        _fail(where, "must be an object")


def _list(value, where):
    if not isinstance(value, list):
        _fail(where, "must be a list")


def _version(value, where):
    if value != SCHEMA_VERSION:
        _fail(where, f"unsupported schema_version {value!r} (expected {SCHEMA_VERSION})")


def validate_steps(steps, where):
    _list(steps, where)
    for i, step in enumerate(steps):
        at = f"{where}[{i}]"
        _object(step, at)
        kind = step.get("type")
        if kind not in STEP_FIELDS:
            _fail(f"{at}.type", f"must be one of {', '.join(STEP_TYPES)}, got {kind!r}")
        _fields(step, at, *STEP_FIELDS[kind])
        if kind == "resume":
            _string(step["decision"], f"{at}.decision")
            if "by" in step:
                _string(step["by"], f"{at}.by")
        else:
            _string(step["name"], f"{at}.name")
        if kind == "tool_call":
            _object(step["args"], f"{at}.args")
        if kind == "interrupt":
            _object(step["payload"], f"{at}.payload")


def validate_final(final, where):
    _fields(final, where, ("status",), ("output",))
    if final["status"] not in FINAL_STATUSES:
        _fail(f"{where}.status", f"must be one of {', '.join(FINAL_STATUSES)}, got {final['status']!r}")


def validate_match(match, where):
    """Validate a [match] table (config) or a case's "match" overrides."""
    _fields(match, where, (), ("mode", "ignore_args", "ignore_step_types", "compare_final_output"))
    if "mode" in match and match["mode"] not in MATCH_MODES:
        _fail(f"{where}.mode", f"must be one of {', '.join(MATCH_MODES)}, got {match['mode']!r}")
    _list(match.get("ignore_args", []), f"{where}.ignore_args")
    for i, path in enumerate(match.get("ignore_args", [])):
        tool, _, arg = path.partition(".") if isinstance(path, str) else ("", "", "")
        if not tool or not arg or "" in arg.split("."):
            _fail(f"{where}.ignore_args[{i}]", f"must look like 'tool.arg' or 'tool.arg.nested', got {path!r}")
    _list(match.get("ignore_step_types", []), f"{where}.ignore_step_types")
    for i, kind in enumerate(match.get("ignore_step_types", [])):
        if kind not in STEP_TYPES:
            _fail(f"{where}.ignore_step_types[{i}]", f"must be one of {', '.join(STEP_TYPES)}, got {kind!r}")
    if not isinstance(match.get("compare_final_output", False), bool):
        _fail(f"{where}.compare_final_output", "must be true or false")


def validate_case(case, where):
    _fields(
        case, where,
        ("schema_version", "case_id", "input"),
        ("description", "decisions", "model_script", "expected", "match"),
    )
    _version(case["schema_version"], f"{where}: schema_version")
    _string(case["case_id"], f"{where}: case_id")
    if "description" in case and not isinstance(case["description"], str):
        _fail(f"{where}: description", "must be a string")
    _object(case["input"], f"{where}: input")
    _list(case.get("decisions", []), f"{where}: decisions")
    _list(case.get("model_script", []), f"{where}: model_script")
    if "expected" in case:
        _fields(case["expected"], f"{where}: expected", ("steps", "final"))
        validate_steps(case["expected"]["steps"], f"{where}: expected.steps")
        validate_final(case["expected"]["final"], f"{where}: expected.final")
    if "match" in case:
        validate_match(case["match"], f"{where}: match")


def validate_trajectory(traj, where):
    _fields(traj, where, ("schema_version", "case_id", "steps", "final"), ("usage",))
    _version(traj["schema_version"], f"{where}: schema_version")
    _string(traj["case_id"], f"{where}: case_id")
    validate_steps(traj["steps"], f"{where}: steps")
    validate_final(traj["final"], f"{where}: final")
    if "usage" in traj:
        _fields(traj["usage"], f"{where}: usage", (), ("input_tokens", "output_tokens", "llm_calls"))
        for key, value in traj["usage"].items():
            # bool is a subclass of int in Python, so check the exact type.
            if type(value) is not int or value < 0:
                _fail(f"{where}: usage.{key}", "must be a non-negative integer")
