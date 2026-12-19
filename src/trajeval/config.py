"""Load and validate trajeval.toml.

    [match]          project-wide matching defaults (a case's "match" block overrides them)
    [invariants]     safety rules checked on every actual trajectory

Unknown keys are errors: a misspelt invariant would otherwise switch a safety check off silently.
"""

import tomllib
from pathlib import Path

from trajeval.schema import SchemaError, validate_match

DEFAULT_PATH = "trajeval.toml"


def _names(value, where):
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise SchemaError(f"{where}: must be a list of tool names")


def _limit(value, where):
    if type(value) is not int or value < 0:
        raise SchemaError(f"{where}: must be a non-negative integer")


def validate(data, where):
    unknown = sorted(set(data) - {"match", "invariants"})
    if unknown:
        raise SchemaError(f"{where}: unknown table(s): {', '.join(unknown)}")
    validate_match(data.get("match", {}), f"{where} [match]")
    inv = data.get("invariants", {})
    unknown = sorted(set(inv) - {"requires_approval", "forbid_tool", "max_steps", "max_tool_calls"})
    if unknown:
        raise SchemaError(f"{where} [invariants]: unknown key(s): {', '.join(unknown)}")
    for key in ("requires_approval", "forbid_tool"):
        if key in inv:
            _names(inv[key], f"{where} [invariants].{key}")
    if "max_steps" in inv:
        _limit(inv["max_steps"], f"{where} [invariants].max_steps")
    if not isinstance(inv.get("max_tool_calls", {}), dict):
        raise SchemaError(f"{where} [invariants].max_tool_calls: must be a table of tool = limit")
    for tool, limit in inv.get("max_tool_calls", {}).items():
        _limit(limit, f"{where} [invariants].max_tool_calls.{tool}")


def load(path=None):
    """Return (config dict, path used or None).

    No --config and no ./trajeval.toml: empty config (strict matching, no invariants).
    An explicit --config that does not exist is an error, so a typo in CI cannot
    quietly drop every invariant.
    """
    if path is None:
        if not Path(DEFAULT_PATH).is_file():
            return {}, None
        path = DEFAULT_PATH
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise SchemaError(f"{path}: config file not found") from None
    except tomllib.TOMLDecodeError as e:
        raise SchemaError(f"{path}: invalid TOML: {e}") from None
    validate(data, str(path))
    return data, str(path)
