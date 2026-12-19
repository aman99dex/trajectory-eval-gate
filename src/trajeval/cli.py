"""Command line: `trajeval record` and `trajeval replay`.

Exit codes (CI reads these):
  0  every case passed
  1  at least one case failed (golden mismatch, invariant violation, adapter error)
  2  the gate itself is misconfigured (bad case file, bad config, adapter not importable, bad flags)
"""

import argparse
import json
import os
import sys
import time

from trajeval import config, report, runner
from trajeval.schema import SchemaError


def _parser():
    parser = argparse.ArgumentParser(prog="trajeval", description="Replay golden agent trajectories as a CI gate.")
    sub = parser.add_subparsers(dest="command", required=True)

    rec = sub.add_parser("record", help="run cases and write each trajectory into the case file as `expected`")
    rec.add_argument("--cases", required=True, help="case file or directory of *.json case files")
    rec.add_argument("--adapter", required=True, help="adapter as module.path:function")
    rec.add_argument("--force", action="store_true", help="overwrite an existing `expected`")

    rep = sub.add_parser("replay", help="run cases, compare to goldens, check invariants; exit 1 on any failure")
    rep.add_argument("--cases", required=True, help="case file or directory of *.json case files")
    rep.add_argument("--adapter", required=True, help="adapter as module.path:function")
    rep.add_argument("--config", help=f"config file (default: ./{config.DEFAULT_PATH} if it exists)")
    rep.add_argument("--report", help="also write the Markdown report to this file")
    rep.add_argument("--json", help="also write a JSON report to this file")
    rep.add_argument("--runs", type=int, default=1, help="runs per case (default 1)")
    rep.add_argument("--min-pass", type=int, help="passing runs required per case (default: all runs)")
    return parser


def _record(args):
    cases = runner.load_cases(args.cases)
    adapter = runner.load_adapter(args.adapter)
    results = runner.record(cases, adapter, force=args.force)
    for path, status, message in results:
        print(f"{status:<9} {path}  {message}")
    count = {s: sum(1 for _, st, _ in results if st == s) for s in ("recorded", "skipped", "error")}
    print(f"trajeval record: {count['recorded']} recorded, {count['skipped']} skipped, {count['error']} errors")
    return 1 if count["error"] else 0


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _replay(args, parser):
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    min_pass = args.runs if args.min_pass is None else args.min_pass
    if not 1 <= min_pass <= args.runs:
        parser.error(f"--min-pass must be between 1 and --runs ({args.runs})")

    cfg, config_path = config.load(args.config)
    cases = runner.load_cases(args.cases)
    adapter = runner.load_adapter(args.adapter)

    start = time.perf_counter()
    results = runner.replay(cases, adapter, cfg, runs=args.runs, min_pass=min_pass)
    wall = time.perf_counter() - start

    md = report.markdown(results, wall, config_path)
    print(md, end="")
    if args.report:
        _write(args.report, md)
    if args.json:
        _write(args.json, json.dumps(report.to_json(results, wall, config_path), indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for line in report.annotations(results):
            print(line)
    return 0 if all(r.passed for r in results) else 1


def main(argv=None):
    # Never crash on a console that cannot encode a character from a case file.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return _record(args) if args.command == "record" else _replay(args, parser)
    except SchemaError as e:
        print(f"trajeval: error: {e}", file=sys.stderr)
        return 2
