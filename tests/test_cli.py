import json

import pytest

from tests import fakes
from tests.fakes import ask, call, done, resume, write_case
from trajeval.cli import main

FROM_INPUT = "tests.fakes:from_input"


@pytest.fixture(autouse=True)
def no_github_env(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    fakes.RUN_COUNTS.clear()


def replay(cases, adapter=FROM_INPUT, *extra):
    return main(["replay", "--cases", str(cases), "--adapter", adapter, *extra])


def test_passing_replay_exits_zero(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup", id=1)])
    write_case(tmp_path, "b", [ask("refund", amount=1), resume(), call("refund", amount=1)])
    assert replay(tmp_path) == 0
    out = capsys.readouterr().out
    assert "## trajeval: PASS (2/2 cases passed)" in out
    assert "| `a` | pass | 1/1 |  |" in out


def test_golden_mismatch_exits_one_with_diff(tmp_path, capsys):
    expected = {"steps": [call("lookup", id=1), call("refund", amount=40)], "final": done()}
    write_case(tmp_path, "a", [call("lookup", id=1), call("refund", amount=55)], expected=expected)
    assert replay(tmp_path) == 1
    out = capsys.readouterr().out
    assert "## trajeval: FAIL (0/1 cases passed)" in out
    assert "- tool_call refund.args.amount: expected 40, got 55" in out
    assert '-tool_call refund {"args": {"amount": 40}}' in out
    assert "1 golden mismatch, 0 invariant violation" in out


def test_invariant_violation_fails_even_when_golden_matches(tmp_path, capsys):
    (tmp_path / "cases").mkdir()
    write_case(tmp_path / "cases", "a", [call("refund", amount=1)])  # golden itself skips approval
    (tmp_path / "t.toml").write_text('[invariants]\nrequires_approval = ["refund"]\n')
    assert replay(tmp_path / "cases", FROM_INPUT, "--config", str(tmp_path / "t.toml")) == 1
    out = capsys.readouterr().out
    assert "0 golden mismatch, 1 invariant violation" in out
    assert "Invariant violations:" in out and "Golden mismatch:" not in out


def test_unrecorded_case_fails(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")], expected=None)
    assert replay(tmp_path) == 1
    assert "no golden recorded" in capsys.readouterr().out


def test_crashing_adapter_fails_the_case_with_traceback_and_keeps_going(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")])
    write_case(tmp_path, "b", [call("lookup")])
    assert replay(tmp_path, "tests.fakes:crash") == 1
    out = capsys.readouterr().out
    assert out.count("Traceback (most recent call last)") == 2  # both cases ran
    assert "RuntimeError: tool server unreachable" in out
    assert "| `a` | FAIL | 0/1 | adapter error: RuntimeError: tool server unreachable |" in out


def test_invalid_adapter_output_names_the_field(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")])
    assert replay(tmp_path, "tests.fakes:wrong_shape") == 1
    assert "a.json (adapter output): steps[0]: missing field(s): args" in capsys.readouterr().out


@pytest.mark.parametrize("adapter, message", [
    ("tests.fakes", "expected 'module.path:function'"),
    ("tests.nope:run", "cannot import 'tests.nope'"),
    ("tests.fakes:nope", "has no callable 'nope'"),
])
def test_bad_adapter_spec_exits_two(tmp_path, capsys, adapter, message):
    write_case(tmp_path, "a", [call("lookup")])
    assert replay(tmp_path, adapter) == 2
    assert message in capsys.readouterr().err


def test_invalid_case_file_exits_two(tmp_path, capsys):
    (tmp_path / "bad.json").write_text('{"schema_version": 1, "case_id": "x"}')
    assert replay(tmp_path) == 2
    assert "bad.json: missing field(s): input" in capsys.readouterr().err


def test_duplicate_case_ids_exit_two(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")])
    (tmp_path / "copy.json").write_text((tmp_path / "a.json").read_text())
    assert replay(tmp_path) == 2
    assert "case_id 'a' is already used" in capsys.readouterr().err


def test_missing_explicit_config_exits_two(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")])
    assert replay(tmp_path, FROM_INPUT, "--config", str(tmp_path / "nope.toml")) == 2


def test_runs_and_min_pass_with_flake_rate(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")], input_extra={"pattern": "PFPP"})
    assert replay(tmp_path, "tests.fakes:flaky", "--runs", "4", "--min-pass", "3") == 0
    assert "| `a` | pass | 3/4 (min 3, flake 25%) |" in capsys.readouterr().out
    fakes.RUN_COUNTS.clear()
    assert replay(tmp_path, "tests.fakes:flaky", "--runs", "4") == 1  # default min-pass = runs
    assert "| `a` | FAIL | 3/4 (min 4, flake 25%) | final.status" in capsys.readouterr().out


def test_min_pass_above_runs_is_a_usage_error(tmp_path):
    write_case(tmp_path, "a", [call("lookup")])
    with pytest.raises(SystemExit) as e:
        replay(tmp_path, FROM_INPUT, "--runs", "2", "--min-pass", "3")
    assert e.value.code == 2


def test_each_run_gets_a_fresh_copy_of_the_case(tmp_path):
    write_case(tmp_path, "a", [call("lookup")], decisions=[{"decision": "approve", "by": "x"}])
    assert replay(tmp_path, "tests.fakes:mutating", "--runs", "2") == 0
    assert json.loads((tmp_path / "a.json").read_text())["decisions"] == [{"decision": "approve", "by": "x"}]


def test_usage_is_summed_across_cases_and_runs(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")], input_extra={"pattern": "P"})
    write_case(tmp_path, "b", [call("lookup")], input_extra={"pattern": "P"})
    report = tmp_path / "out.json"
    assert replay(tmp_path, "tests.fakes:flaky", "--runs", "3", "--json", str(report)) == 0
    totals = json.loads(report.read_text())["totals"]
    assert (totals["input_tokens"], totals["output_tokens"], totals["llm_calls"]) == (600, 60, 6)
    assert totals["adapter_runs"] == 6
    assert "6 LLM calls, 600 input tokens, 60 output tokens" in capsys.readouterr().out


def test_report_files_and_github_step_summary(tmp_path, monkeypatch, capsys):
    cases = tmp_path / "cases"
    cases.mkdir()
    write_case(cases, "a", [call("lookup", id=2)], expected={"steps": [call("lookup", id=1)], "final": done()})
    summary = tmp_path / "summary.md"
    summary.write_text("earlier step output\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    md, js = tmp_path / "r.md", tmp_path / "r.json"
    assert replay(cases, FROM_INPUT, "--report", str(md), "--json", str(js)) == 1
    out = capsys.readouterr().out
    assert summary.read_text().startswith("earlier step output\n## trajeval: FAIL")  # appended, not replaced
    assert md.read_text().startswith("## trajeval: FAIL")
    data = json.loads(js.read_text())
    assert data["passed"] is False and data["cases"][0]["failure"]["mismatch"][0].startswith("step 1:")
    annotation = next(line for line in out.splitlines() if line.startswith("::error"))
    assert annotation.startswith(f"::error file={(cases / 'a.json').as_posix().replace(':', '%3A')},title=trajeval a::step 1:")


def test_no_annotations_outside_github_actions(tmp_path, capsys):
    write_case(tmp_path, "a", [call("lookup")], expected=None)
    replay(tmp_path)
    assert "::error" not in capsys.readouterr().out


# ---- record ----

def test_record_writes_expected_with_lf_newlines(tmp_path, capsys):
    path = write_case(tmp_path, "a", [call("lookup", id=1)], expected=None)
    assert main(["record", "--cases", str(tmp_path), "--adapter", FROM_INPUT]) == 0
    raw = path.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"}\n")
    assert json.loads(raw)["expected"] == {"steps": [call("lookup", id=1)], "final": done()}
    assert "1 recorded, 0 skipped, 0 errors" in capsys.readouterr().out
    assert replay(tmp_path) == 0


def test_record_refuses_to_overwrite_without_force(tmp_path, capsys):
    golden = {"steps": [call("lookup", id=1)], "final": done()}
    path = write_case(tmp_path, "a", [call("lookup", id=2)], expected=golden)
    before = path.read_bytes()
    assert main(["record", "--cases", str(tmp_path), "--adapter", FROM_INPUT]) == 0
    assert path.read_bytes() == before
    assert "already has `expected` (use --force to re-record)" in capsys.readouterr().out
    assert main(["record", "--cases", str(path), "--adapter", FROM_INPUT, "--force"]) == 0
    assert json.loads(path.read_text())["expected"]["steps"] == [call("lookup", id=2)]


def test_record_does_not_write_when_the_adapter_crashes(tmp_path, capsys):
    path = write_case(tmp_path, "a", [call("lookup")], expected=None)
    before = path.read_bytes()
    assert main(["record", "--cases", str(tmp_path), "--adapter", "tests.fakes:crash"]) == 1
    assert path.read_bytes() == before
    assert "0 recorded, 0 skipped, 1 errors" in capsys.readouterr().out
