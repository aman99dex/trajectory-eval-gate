"""Load cases, call the adapter, and grade each run against its golden and the invariants."""

import copy
import importlib
import json
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from trajeval import invariants, match
from trajeval.schema import SchemaError, validate_case, validate_trajectory

USAGE_KEYS = ("input_tokens", "output_tokens", "llm_calls")


def load_adapter(spec):
    """Import `package.module:function` from the current project."""
    module_name, _, func_name = spec.partition(":")
    if not module_name or not func_name:
        raise SchemaError(f"--adapter: expected 'module.path:function', got {spec!r}")
    # A console script puts its own bin/ directory on sys.path, not the working directory,
    # so the user's project would not be importable without this.
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    try:
        module = importlib.import_module(module_name)
    except Exception:
        raise SchemaError(f"--adapter: cannot import {module_name!r}:\n{traceback.format_exc()}") from None
    func = getattr(module, func_name, None)
    if not callable(func):
        raise SchemaError(f"--adapter: {module_name!r} has no callable {func_name!r}")
    return func


def load_cases(path):
    """Return [(file path, case dict)] for one case file or every *.json in a directory."""
    root = Path(path)
    if not root.exists():
        raise SchemaError(f"{path}: not found")
    files = [root] if root.is_file() else sorted(root.glob("*.json"))
    if not files:
        raise SchemaError(f"{path}: no *.json case files")
    cases, seen = [], {}
    for file in files:
        where = file.as_posix()
        try:
            case = json.loads(file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise SchemaError(f"{where}: invalid JSON: {e}") from None
        validate_case(case, where)
        if case["case_id"] in seen:
            raise SchemaError(f"{where}: case_id {case['case_id']!r} is already used by {seen[case['case_id']]}")
        seen[case["case_id"]] = where
        cases.append((where, case))
    return cases


def run_adapter(adapter, case, where):
    """Call the adapter once. Returns (trajectory, None) or (None, error text). Never raises."""
    try:
        # A deep copy per call: an adapter that pops from case["decisions"] must not
        # change what the next run (or the golden written by `record`) sees.
        traj = adapter(copy.deepcopy(case))
        validate_trajectory(traj, f"{where} (adapter output)")
    except SchemaError as e:
        return None, str(e)
    except Exception:
        return None, traceback.format_exc()
    if traj["case_id"] != case["case_id"]:
        return None, f"{where} (adapter output): case_id {traj['case_id']!r} does not match {case['case_id']!r}"
    return traj, None


@dataclass
class RunOutcome:
    error: str = ""                                   # adapter crash or invalid output
    mismatch: list = field(default_factory=list)      # golden mismatch, problems[0] = first divergence
    diff: str = ""
    violations: list = field(default_factory=list)    # invariant violations

    @property
    def passed(self):
        return not (self.error or self.mismatch or self.violations)


@dataclass
class CaseResult:
    case_id: str
    path: str
    runs: int
    min_pass: int
    passes: int = 0
    seconds: float = 0.0
    usage: dict = field(default_factory=lambda: dict.fromkeys(USAGE_KEYS, 0))
    failure: RunOutcome | None = None  # the first failing run, shown in the report

    @property
    def passed(self):
        return self.passes >= self.min_pass

    @property
    def flake_rate(self):
        return (self.runs - self.passes) / self.runs


def grade(case, traj, config):
    """Grade one actual trajectory: golden comparison plus invariants."""
    outcome = RunOutcome(violations=invariants.check(traj["steps"], config.get("invariants", {})))
    if "expected" not in case:
        outcome.mismatch = ["no golden recorded: run `trajeval record` and commit the result"]
    else:
        opts = match.options(config.get("match", {}), case.get("match", {}))
        outcome.mismatch, outcome.diff = match.compare(case["expected"], traj, opts)
    return outcome


def replay(cases, adapter, config, runs=1, min_pass=1):
    results = []
    for where, case in cases:
        result = CaseResult(case["case_id"], where, runs, min_pass)
        # ponytail: always runs all N, even once K passes are reached or out of reach;
        # stop early if live-model cost matters more than an exact flake rate.
        for _ in range(runs):
            start = time.perf_counter()
            traj, error = run_adapter(adapter, case, where)
            result.seconds += time.perf_counter() - start
            outcome = RunOutcome(error=error) if error else grade(case, traj, config)
            if traj is not None:
                for key in USAGE_KEYS:
                    result.usage[key] += traj.get("usage", {}).get(key, 0)
            if outcome.passed:
                result.passes += 1
            elif result.failure is None:
                result.failure = outcome
        results.append(result)
    return results


def record(cases, adapter, force=False):
    """Run each case and write its trajectory into the file as `expected`.

    Returns [(path, status, message)] with status in {"recorded", "skipped", "error"}.
    """
    out = []
    for where, case in cases:
        if "expected" in case and not force:
            out.append((where, "skipped", "already has `expected` (use --force to re-record)"))
            continue
        traj, error = run_adapter(adapter, case, where)
        if error:
            out.append((where, "error", error))
            continue
        case["expected"] = {"steps": traj["steps"], "final": traj["final"]}
        # newline="\n": goldens must be byte-identical whether recorded on Windows or Linux.
        Path(where).write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        out.append((where, "recorded", f"{len(traj['steps'])} steps, final {traj['final']['status']}"))
    return out
