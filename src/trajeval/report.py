"""Turn replay results into a Markdown report, a JSON report and GitHub annotations.

Output is plain ASCII on purpose: a Windows console with a legacy code page crashes on emoji.
"""

from dataclasses import asdict

from trajeval.runner import USAGE_KEYS


def _headline(outcome):
    if outcome.error:
        return "adapter error: " + outcome.error.strip().splitlines()[-1]
    return (outcome.mismatch or outcome.violations)[0]


def _cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def totals(results, wall_seconds):
    failed = [r for r in results if not r.passed]
    usage = {k: sum(r.usage[k] for r in results) for k in USAGE_KEYS}
    return {
        "cases": len(results),
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "golden_mismatches": sum(1 for r in failed if r.failure.mismatch),
        "invariant_violations": sum(1 for r in failed if r.failure.violations),
        "adapter_errors": sum(1 for r in failed if r.failure.error),
        "adapter_runs": sum(r.runs for r in results),
        "adapter_seconds": round(sum(r.seconds for r in results), 3),
        "wall_seconds": round(wall_seconds, 3),
        **usage,
    }


def markdown(results, wall_seconds, config_path):
    t = totals(results, wall_seconds)
    verdict = "PASS" if t["failed"] == 0 else "FAIL"
    lines = [
        f"## trajeval: {verdict} ({t['passed']}/{t['cases']} cases passed)",
        "",
        "| Case | Result | Runs passed | First problem |",
        "|---|---|---|---|",
    ]
    for r in results:
        runs = f"{r.passes}/{r.runs}"
        if r.runs > 1:
            runs += f" (min {r.min_pass}, flake {r.flake_rate:.0%})"
        problem = _cell(_headline(r.failure)) if r.failure and not r.passed else ""
        lines.append(f"| `{r.case_id}` | {'pass' if r.passed else 'FAIL'} | {runs} | {problem} |")
    lines += [
        "",
        f"**Totals:** {t['cases']} cases, {t['passed']} passed, {t['failed']} failed "
        f"({t['golden_mismatches']} golden mismatch, {t['invariant_violations']} invariant violation, "
        f"{t['adapter_errors']} adapter error), {t['adapter_runs']} adapter runs",
        "",
        f"**Usage:** {t['llm_calls']} LLM calls, {t['input_tokens']} input tokens, "
        f"{t['output_tokens']} output tokens, adapter time {t['adapter_seconds']:.3f}s, "
        f"wall clock {t['wall_seconds']:.3f}s",
        "",
        f"**Config:** {config_path or 'none (strict matching, no invariants)'}",
    ]
    for r in results:
        if r.passed:
            continue
        f = r.failure
        lines += ["", f"### FAIL `{r.case_id}` ({r.path})"]
        if f.error:
            lines += ["", "Adapter error:", "", "```", f.error.rstrip(), "```"]
        if f.mismatch:
            lines += ["", "Golden mismatch:", ""] + [f"- {p}" for p in f.mismatch]
        if f.diff:
            lines += ["", "```diff", f.diff, "```"]
        if f.violations:
            lines += ["", "Invariant violations:", ""] + [f"- {v}" for v in f.violations]
    return "\n".join(lines) + "\n"


def to_json(results, wall_seconds, config_path):
    return {
        "passed": all(r.passed for r in results),
        "config": config_path,
        "totals": totals(results, wall_seconds),
        "cases": [
            {
                "case_id": r.case_id,
                "path": r.path,
                "passed": r.passed,
                "runs": r.runs,
                "passes": r.passes,
                "min_pass": r.min_pass,
                "flake_rate": r.flake_rate,
                "seconds": round(r.seconds, 3),
                "usage": r.usage,
                "failure": asdict(r.failure) if r.failure else None,
            }
            for r in results
        ],
    }


def _escape(text, prop=False):
    """Escape text for a GitHub workflow command (`::error ...::message`)."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if prop:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


def annotation(path, title, message):
    return f"::error file={_escape(path, True)},title={_escape(title, True)}::{_escape(message)}"


def annotations(results):
    """One ::error line per failed case, pointing at the case file so it shows on the PR diff."""
    return [
        annotation(r.path, f"trajeval {r.case_id}", _headline(r.failure))
        for r in results
        if not r.passed
    ]
